"""Run an opted-in test command and check the latest attempt of every required command."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from bootgear_cli.clikit import caller_cwd, emit
from bootgear_cli.provider import caller_environment

from .session_ledger import (
    _check_open,
    _effective_run_id,
    _ledger_path,
    _read_text,
    _write_atomic,
)
from .state_leave_checks import LEAVE_CHECK_TIMEOUT_ENV, _leave_check_timeout
from .state_views import _current_node, _run_machine, _visit_count


def _digest(root: Path, ledger: Path, records: Path) -> str:
    """Hash file names and contents. Respect Git ignores in a working tree."""
    if any((parent / ".git").exists() for parent in (root, *root.parents)):
        names = subprocess.check_output(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "."], cwd=root)
        paths = (root / os.fsdecode(name) for name in names.split(b"\0") if name)
    else:
        paths = root.rglob("*")
    digest = hashlib.sha256()
    for path in sorted(paths):
        if path == ledger or path.is_relative_to(records) or not path.is_file():
            continue
        with path.open("rb") as handle:
            content = hashlib.file_digest(handle, "sha256").digest()
        digest.update(os.fsencode(path.relative_to(root)) + b"\0" + content)
    return digest.hexdigest()


def _attempt(args, cwd, folder, ledger, binding, required):
    argv = args.program
    if argv[:1] == ["--"]:
        argv = argv[1:]
    if not argv or not argv[0].strip():
        sys.exit("test run needs -- <program> [arguments]")
    if required and argv not in required:
        sys.exit("command does not match test_commands for this node")
    folder.mkdir(parents=True, exist_ok=True)
    attempt = folder / str(time.time_ns())
    attempt.mkdir()
    output = attempt / "output"
    record = attempt / "record.json"
    data = {**binding, "argv": argv, "cwd": str(cwd), "output": str(output), "exit_code": None}
    _write_atomic(record, json.dumps(data))
    data["start"] = _digest(cwd, ledger, folder.parent)
    timeout = _leave_check_timeout() if os.getenv(LEAVE_CHECK_TIMEOUT_ENV) else None
    with output.open("xb") as stream:
        try:
            process = subprocess.Popen(argv, cwd=cwd, env=caller_environment(), stdout=stream,
                                       stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            _write_atomic(record, json.dumps({**data, "not_started": True}))
            raise
        try:
            data["exit_code"] = process.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            sys.exit(f"test interrupted or timed out ({LEAVE_CHECK_TIMEOUT_ENV}={timeout}). Output: {output}")
    data["end"] = _digest(cwd, ledger, folder.parent)
    _write_atomic(record, json.dumps(data))
    emit(args.output_mode, data, f"TEST exit={data['exit_code']} output={output}",
         "Read the output and compare the target digests before leaving this node.")
    if data["exit_code"]:
        sys.exit(1)


def _gate(args, cwd, folder, ledger, binding, required):
    latest = {}
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        data = json.loads((path / "record.json").read_text())
        key = tuple(data["argv"])
        if not data.get("not_started") or key in latest:
            latest[key] = data
    if not latest or any(tuple(argv) not in latest for argv in required):
        sys.exit("missing test result for this visit")
    current = _digest(cwd, ledger, folder.parent)
    for argv, data in latest.items():
        if (any(data.get(key) != value for key, value in binding.items())
                or data.get("cwd") != str(cwd) or data.get("exit_code") != 0
                or current != data.get("start") or current != data.get("end")
                or not Path(data["output"]).is_file()):
            sys.exit(f"missing, failed or stale test result: {list(argv)!r}")
    emit(args.output_mode, {"passed": True}, "TEST passed", "Read the test output before transition.")


def _dispatch(args):
    args.run_id = _effective_run_id(args.test_run_id)
    ledger = _ledger_path(args.run_id, args.dir)
    text = _read_text(ledger)
    _check_open(text, ledger)
    version, machine = _run_machine(text, ledger)
    name = _current_node(text, ledger)
    node = machine["nodes"][name]
    if not node.get("test_record"):
        sys.exit("current node does not request a test record")
    visit = _visit_count(text, name)
    binding = {"run": args.run_id, "version": version, "node": name, "visit": visit}
    key = hashlib.sha256(json.dumps([machine.get("test_series"), binding]).encode()).hexdigest()
    folder = ledger.with_suffix(".tests") / key
    try:
        action = _attempt if args.cmd == "run" else _gate
        action(args, caller_cwd().resolve(), folder, ledger, binding, node.get("test_commands", []))
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError) as exc:
        sys.exit(f"test {args.cmd} failed: {exc}")


def add_subparsers(sub, dir_parent):
    for verb, help_text in (("run", "run a test program for this visit"),
                            ("gate", "check this visit's commands and target version")):
        parser = sub.add_parser(verb, parents=[dir_parent], help=help_text)
        parser.add_argument("--run-id", dest="test_run_id", help="run identity, defaults to the host session")
        if verb == "run":
            parser.add_argument("program", nargs=argparse.REMAINDER, help="-- PROGRAM [ARG ...] at a test_record node. Set ENGINE_LEAVE_CHECK_TIMEOUT in seconds for a time limit.")
        else:
            parser.add_argument("--expect", choices=["passed"], required=True, help="require all current results to pass")
        parser.set_defaults(func=_dispatch)
