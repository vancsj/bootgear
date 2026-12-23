"""Run a test's `gear` calls in forks of one pre-imported process.

A test process replaces `subprocess.run` with `ForkGear.run`. An eligible call goes to a
server process, started with this file, which forks once for the call. The child takes the
call's arguments, environment, working directory and standard streams, then runs the Gear
entrypoint. Any other call goes to the real `subprocess.run`."""
from __future__ import annotations

import atexit
import contextlib
import gc
import importlib
import json
import locale
import os
import select
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, Any

REPOSITORY = Path(__file__).resolve().parents[1]
CLI_ROOT = REPOSITORY / "plugins" / "cli"
GEAR = CLI_ROOT / "bin" / "gear"
MARKER = "real_gear"
VARIABLE = "BOOTGEAR_TEST_REAL_GEAR"
_OPTIONS = frozenset({"stdin", "stdout", "stderr", "env", "cwd",
                      "text", "universal_newlines", "encoding", "errors"})
_STANDARD = ("argparse", "ast", "contextlib", "dataclasses", "difflib", "fcntl", "hashlib", "inspect",
             "json", "runpy", "shlex", "subprocess", "tempfile", "textwrap", "threading", "tomllib",
             "urllib.parse")
_THIRD_PARTY = ("yaml", "tree_sitter")
# No environment read at import, no `-m` command module and no tkinter.
_BOOTGEAR = ("clikit", "coordination", "coordination_discovery", "coordination_poll",
             "coordination_report", "coordination_store", "coordination_workflow", "gear",
             "hook_loader", "host_context", "native_activity", "native_process",
             "participant_evidence", "pi_events", "pi_setup", "provider", "registrations", "runtime")
_real_run = subprocess.run


def allows_fork(item: Any) -> bool:
    """Whether the test `item` lacks the real-process marker."""
    return item.get_closest_marker(MARKER) is None


class ForkGear:
    """One server and the `subprocess.run` replacement that uses it."""

    def __init__(self, roots: tuple[Path, ...] = (REPOSITORY,),
                 environ: Mapping[str, str] = os.environ) -> None:
        self.roots = tuple(root.resolve() for root in roots)
        self.enabled = True
        self._real_only = environ.get(VARIABLE) == "1"
        self._socket: socket.socket | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._log: IO[bytes] | None = None

    def forkable(self, popenargs: tuple[Any, ...], options: Mapping[str, Any]) -> dict[str, Any] | None:
        """The server request for a `subprocess.run` call, or None for a real process."""
        if (not self.enabled or self._real_only or len(popenargs) > 1
                or threading.current_thread() is not threading.main_thread()):
            return None
        options = dict(options)
        arguments = popenargs[0] if popenargs else options.pop("args", None)
        captured = options.pop("capture_output", False)
        data = options.pop("input", None)
        for name in ("timeout", "check"):
            options.pop(name, None)
        if (not isinstance(arguments, (list, tuple)) or not arguments or set(options) - _OPTIONS
                or not all(isinstance(item, (str, os.PathLike)) for item in arguments)
                or captured and (options.get("stdout") is not None or options.get("stderr") is not None)
                or data is not None and options.get("stdin") is not None):
            return None
        argv = [os.fspath(item) for item in arguments]
        if not all(isinstance(item, str) for item in argv) or os.path.basename(argv[0]) != GEAR.name:
            return None
        cwd = os.path.abspath(os.fspath(options.get("cwd") or os.getcwd()))
        if (os.sep not in argv[0]
                or os.path.normpath(os.path.join(cwd, argv[0])) != str(GEAR)
                or not os.path.isdir(cwd)):
            return None
        env = dict(os.environ if options.get("env") is None else options["env"])
        if not all(isinstance(item, str) for pair in env.items() for item in pair):
            return None
        root = _selected_root(argv[1:])
        if root is None or not any(Path(cwd, root).resolve().is_relative_to(base) for base in self.roots):
            return None
        if _recorded_interpreter(env, cwd) != sys.executable:
            return None
        return {"args": argv[1:], "env": env, "cwd": cwd}

    def run(self, *popenargs: Any, **options: Any) -> subprocess.CompletedProcess[Any]:
        """`subprocess.run`, with eligible `gear` calls in a fork."""
        request = self.forkable(popenargs, options)
        if request is None:
            return _real_run(*popenargs, **options)
        arguments = popenargs[0] if popenargs else options["args"]
        encoding = None
        if any(options.get(name) for name in ("text", "universal_newlines", "encoding", "errors")):
            encoding = options.get("encoding") or locale.getpreferredencoding(False)
        errors = options.get("errors") or "strict"
        data = options.get("input")
        if data is not None and encoding:
            data = data.encode(encoding, errors)
        captured = options.get("capture_output", False)
        stdout = subprocess.PIPE if captured else options.get("stdout")
        stderr = subprocess.PIPE if captured else options.get("stderr")
        timeout = options.get("timeout")
        with contextlib.ExitStack() as files:
            def temporary() -> IO[bytes]:
                return files.enter_context(tempfile.TemporaryFile())

            def null() -> int:
                descriptor = os.open(os.devnull, os.O_RDWR)
                files.callback(os.close, descriptor)
                return descriptor

            def descriptor(value: Any, inherited: int, captured_in: IO[bytes] | None) -> int:
                if value is None:
                    return inherited
                if value == subprocess.PIPE:
                    assert captured_in is not None
                    return captured_in.fileno()
                if value == subprocess.DEVNULL:
                    return null()
                return value if isinstance(value, int) else value.fileno()

            source = temporary()
            if data is not None:
                source.write(data)
                source.seek(0)
            output = temporary() if stdout == subprocess.PIPE else None
            error = temporary() if stderr == subprocess.PIPE else None
            stdin = subprocess.PIPE if data is not None else options.get("stdin")
            child_stdin = descriptor(stdin, 0, source)
            child_stdout = descriptor(stdout, 1, output)
            child_stderr = (child_stdout if stderr == subprocess.STDOUT
                            else descriptor(stderr, 2, error))
            status = self._call(request, (child_stdin, child_stdout, child_stderr), timeout)
            out, err = (None if stream is None else _contents(stream) for stream in (output, error))
        if status is None:
            assert timeout is not None
            raise subprocess.TimeoutExpired(arguments, timeout, output=out, stderr=err)
        if encoding:
            out, err = (None if raw is None else
                        raw.decode(encoding, errors).replace("\r\n", "\n").replace("\r", "\n")
                        for raw in (out, err))
        if options.get("check") and status:
            raise subprocess.CalledProcessError(status, arguments, out, err)
        return subprocess.CompletedProcess(arguments, status, out, err)

    def _call(self, request: dict[str, Any], streams: Sequence[int], timeout: float | None) -> int | None:
        """The exit status of one forked call, or None after a timeout ends its process group."""
        server = self._server()
        payload = json.dumps(request).encode()
        child = None
        try:
            deadline = None if timeout is None else time.monotonic() + timeout
            socket.send_fds(server, [len(payload).to_bytes(4, "big")], list(streams))
            server.sendall(payload)
            child = int.from_bytes(_receive(server, 4), "big")
            remaining = None if deadline is None else max(0, deadline - time.monotonic())
            expired = not select.select([server], [], [], remaining)[0]
            if expired:
                _end(child)
            status = int.from_bytes(_receive(server, 4), "big", signed=True)
        except BaseException as error:
            if child is not None:
                _end(child)
            log = b""
            if self._log is not None:
                log = _contents(self._log)
            self.close()
            if isinstance(error, (EOFError, OSError)):
                raise RuntimeError(f"the gear fork server failed: {log.decode(errors='replace')}") from error
            raise
        return None if expired else status

    def _server(self) -> socket.socket:
        if self._socket is None:
            ours, theirs = socket.socketpair()
            self._log = tempfile.TemporaryFile()
            with theirs:
                self._process = subprocess.Popen(
                    [sys.executable, "-s", __file__, str(theirs.fileno())], cwd=REPOSITORY,
                    pass_fds=(theirs.fileno(),), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=self._log)
            self._socket = ours
            atexit.register(self.close)
        return self._socket

    def close(self) -> None:
        """End the server; the next forked call starts a new one."""
        if self._socket is None:
            return
        self._socket.close()
        self._socket = None
        if self._process is not None:
            self._process.wait()
        if self._log is not None:
            self._log.close()
        atexit.unregister(self.close)


def _selected_root(arguments: Sequence[str]) -> str | None:
    """The `--root` of a call; None for `cli setup` and for an option this reader does not know."""
    root = str(REPOSITORY)
    rest = list(arguments)
    while rest:
        option = rest.pop(0)
        name, equals, value = option.partition("=")
        if name in ("--host", "--root"):
            if not equals:
                if not rest:
                    return None
                value = rest.pop(0)
            if name == "--root":
                root = value
        elif option not in ("--json", "--prose"):
            if option.startswith("-") or [option, *rest[:1]] == ["cli", "setup"]:
                return None
            break
    return root


def _recorded_interpreter(env: Mapping[str, str], cwd: str) -> str | None:
    """The interpreter `bin/gear` would start for this environment."""
    if data := env.get("XDG_DATA_HOME"):
        record = Path(cwd, data, "bootgear", "python")
    else:
        record = Path(cwd, env.get("HOME", ""), ".bootgear", "python")
    try:
        with record.open() as stream:
            return stream.readline().removesuffix("\n")
    except (OSError, UnicodeDecodeError):
        return None


def _contents(stream: IO[bytes]) -> bytes:
    stream.seek(0)
    return stream.read()


def _receive(connection: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        part = connection.recv(size - len(data))
        if not part:
            raise EOFError
        data += part
    return data


def _end(group: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(group, signal.SIGKILL)


def preload() -> None:
    """Import what every `gear` call needs and no call's environment can change."""
    for name in (*_STANDARD, *_THIRD_PARTY, *(f"bootgear_cli.{module}" for module in _BOOTGEAR)):
        importlib.import_module(name)


def _serve(connection: socket.socket) -> tuple[dict[str, Any], list[int]] | None:
    """Answer calls until the client closes. Return the call in each forked child."""
    while True:
        header, streams, _, _ = socket.recv_fds(connection, 4, 3)
        if not header:
            return None
        header += _receive(connection, 4 - len(header))
        request = json.loads(_receive(connection, int.from_bytes(header, "big")))
        child = os.fork()
        if child == 0:
            # Only the child sets its group: macOS can fail it when both processes do.
            os.setpgid(0, 0)
            connection.sendall(os.getpid().to_bytes(4, "big"))  # the group now exists
            connection.close()
            return request, streams
        for descriptor in streams:
            os.close(descriptor)
        _, status = os.waitpid(child, 0)
        connection.sendall(os.waitstatus_to_exitcode(status).to_bytes(4, "big", signed=True))


def _become(request: dict[str, Any], streams: list[int]) -> None:
    """Give this forked child the process state of its call."""
    for target, descriptor in enumerate(streams):
        os.dup2(descriptor, target)
    for descriptor in streams:
        os.close(descriptor)
    signal.signal(signal.SIGINT, signal.default_int_handler)
    os.environ.clear()
    os.environ.update(request["env"])
    os.chdir(request["cwd"])
    tempfile.tempdir = None
    time.tzset()
    sys.argv = [str(CLI_ROOT / "bootstrap.py"), *request["args"]]


if __name__ == "__main__":
    sys.path.insert(0, str(CLI_ROOT / "src"))
    preload()
    gc.freeze()  # keeps the preloaded objects shared with each fork
    if call := _serve(socket.socket(fileno=int(sys.argv[1]))):
        _become(*call)
        # Falling off the end of this script finalizes the interpreter, as a real call does.
        importlib.import_module("bootgear_cli.gear").entrypoint()
