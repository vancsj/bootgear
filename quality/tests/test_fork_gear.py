"""The forked `gear` call of the test harness behaves as `subprocess.run` of a real one."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from quality import fork_gear

REPOSITORY = fork_gear.REPOSITORY
GEAR = str(fork_gear.GEAR)

PROBE = """\
import json, os, sys
from bootgear_cli import clikit

print(json.dumps({"ppid": os.getppid(), "home": os.environ.get("HOME"), "host": clikit.host(),
                  "session": clikit.session_id(), "caller": os.environ["GEAR_CALLER_CWD"],
                  "value": os.environ.get("PROBE_VALUE"),
                  "left": [os.environ.get("PROBE_LEFT"), hasattr(json, "probe_left")]}))
os.environ["PROBE_LEFT"] = "yes"
json.probe_left = True
"""

STREAMS = """\
import os, signal, sys

mode = sys.argv[1]
print("first", flush=False)
print("on stderr", file=sys.stderr)
sys.stdout.write(sys.stdin.read())
if mode == "signal":
    sys.stdout.flush()
    os.kill(os.getpid(), signal.SIGTERM)
if mode == "raise":
    raise ValueError("no")
raise SystemExit(int(mode))
"""

SLEEP = """\
import os, subprocess, sys, time

child = subprocess.Popen(["sleep", "600"])
print("started", flush=True)
with open(sys.argv[1], "w") as stream:
    stream.write(f"{os.getpid()} {child.pid}")
time.sleep(600)
"""


@pytest.fixture
def root(tmp_path: Path) -> Path:
    plugin = tmp_path / "root" / "plugins" / "demo"
    plugin.mkdir(parents=True)
    lines = ['[plugin]\nname = "demo"\n']
    for name, text in (("probe", PROBE), ("streams", STREAMS), ("sleep", SLEEP)):
        (plugin / f"{name}.py").write_text(text)
        lines.append(f'[commands.{name}]\nexec = ["python3", "{name}.py"]\n')
    (plugin / "gear.toml").write_text("\n".join(lines))
    return plugin.parents[1]


@pytest.fixture
def harness(tmp_path: Path) -> Iterator[fork_gear.ForkGear]:
    gear = fork_gear.ForkGear(roots=(REPOSITORY, tmp_path), environ={})
    yield gear
    gear.close()


def _command(root: Path, name: str, *args: str) -> list[str]:
    return [GEAR, "--root", str(root), "demo", name, *args]


def _report(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _probe(run: Any, root: Path, **options: Any) -> dict[str, Any]:
    return _report(run(_command(root, "probe"), capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, **options))


def test_forked_calls_share_no_state(harness: fork_gear.ForkGear, root: Path, tmp_path: Path,
                                     monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROBE_VALUE", "in the server")
    _probe(harness.run, root)  # starts the server with this value
    monkeypatch.delenv("PROBE_VALUE")
    reports = []
    for host, session in (("claude", "one"), ("codex", "two")):
        env = {**os.environ, "HOME": str(tmp_path / session), "BOOTGEAR_HOST": host,
               "BOOTGEAR_SESSION_ID": session}
        env.pop("PROBE_LEFT", None)
        reports.append(_probe(harness.run, root, env=env))

    first, second = reports
    assert [first["home"], first["host"], first["session"]] == [str(tmp_path / "one"), "claude", "one"]
    assert [second["home"], second["host"], second["session"]] == [str(tmp_path / "two"), "codex", "two"]
    assert first["value"] == second["value"] is None
    assert first["left"] == second["left"] == [None, False]
    assert first["ppid"] == second["ppid"] != os.getpid()


def test_a_call_without_env_or_cwd_sees_the_values_at_call_time(
        harness: fork_gear.ForkGear, root: Path, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEAR_CALLER_CWD", raising=False)
    for name in ("before", "after"):
        directory = tmp_path / name
        directory.mkdir()
        monkeypatch.chdir(directory)
        monkeypatch.setenv("PROBE_VALUE", name)

        report = _probe(harness.run, root)

        assert (report["value"], report["caller"]) == (name, str(directory))
        assert report["ppid"] != os.getpid()


@pytest.mark.real_gear  # so that `subprocess.run` here is the real one
@pytest.mark.parametrize(("mode", "options"), [
    ("0", {"capture_output": True, "text": True, "input": "a\r\nb\n"}),
    ("3", {"capture_output": True, "input": b"bytes\r\n"}),
    ("5", {"capture_output": True, "encoding": "utf-8", "stdin": subprocess.DEVNULL}),
    ("0", {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "text": True, "input": "x\n"}),
    ("2", {"stdout": subprocess.DEVNULL, "stderr": subprocess.PIPE, "stdin": subprocess.PIPE}),
    ("signal", {"capture_output": True, "text": True, "stdin": subprocess.DEVNULL}),
])
def test_a_forked_call_returns_what_subprocess_run_returns(
        mode: str, options: dict[str, Any], harness: fork_gear.ForkGear, root: Path) -> None:
    command = _command(root, "streams", mode)

    forked = harness.run(command, **options)
    real = subprocess.run(command, **options, check=False)

    assert harness.forkable((command,), options) is not None
    assert (forked.args, forked.returncode, forked.stdout, forked.stderr) == \
        (real.args, real.returncode, real.stdout, real.stderr)


def test_a_forked_call_shows_the_provider_traceback(harness: fork_gear.ForkGear,
                                                    root: Path) -> None:
    result = harness.run(_command(root, "streams", "raise"), capture_output=True, text=True,
                         stdin=subprocess.DEVNULL)

    assert (result.returncode, result.stdout) == (1, "first\n")
    assert result.stderr.startswith("on stderr\nTraceback (most recent call last):\n")
    assert result.stderr.endswith("ValueError: no\n")


def test_a_forked_call_writes_to_a_given_file_and_checks_the_status(
        harness: fork_gear.ForkGear, root: Path, tmp_path: Path) -> None:
    target = tmp_path / "out.txt"
    with target.open("w") as stream, pytest.raises(subprocess.CalledProcessError) as raised:
        harness.run(_command(root, "streams", "4"), stdout=stream, stderr=subprocess.PIPE,
                    stdin=subprocess.DEVNULL, check=True)

    assert target.read_text() == "first\n"
    assert (raised.value.returncode, raised.value.stderr) == (4, b"on stderr\n")


def _ended(pid: int) -> bool:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.01)
    return False


def test_a_timeout_raises_and_ends_the_process_group(harness: fork_gear.ForkGear, root: Path,
                                                     tmp_path: Path) -> None:
    pids = tmp_path / "pids"
    _probe(harness.run, root)  # the server is up before the first limit starts

    for limit in (1, 4, 16, 64):  # a slow machine needs a longer limit to start the provider
        with pytest.raises(subprocess.TimeoutExpired) as raised:
            harness.run(_command(root, "sleep", str(pids)), capture_output=True, text=True,
                        stdin=subprocess.DEVNULL, timeout=limit)
        if pids.exists() and pids.read_text():
            break

    assert raised.value.output == b"started\n"
    provider, child = map(int, pids.read_text().split())
    assert _ended(provider) and _ended(child)
    assert _probe(harness.run, root)["ppid"] != os.getpid()


@pytest.mark.parametrize("command", ["session-start", "coordination-hook", "pi-context"])
@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
def test_a_forked_module_command_prints_no_runpy_warning(command: str, host: str,
                                                         harness: fork_gear.ForkGear) -> None:
    call = [GEAR, "--host", host, "cli", command, "--help"]
    options: dict[str, Any] = {"capture_output": True, "text": True, "stdin": subprocess.DEVNULL}

    result = harness.run(call, **options)

    assert harness.forkable((call,), options) is not None
    assert result.returncode == 0, result.stderr
    assert "RuntimeWarning" not in result.stderr


@pytest.mark.parametrize(("command", "options", "forks"), [
    ([GEAR, "list"], {"capture_output": True, "text": True}, True),
    ([GEAR, "--host=codex", "--root", str(REPOSITORY), "list"], {}, True),
    ([GEAR, "--root", "OUTSIDE", "list"], {}, False),
    ([GEAR, "--root=OUTSIDE", "list"], {}, False),
    (["COPY", "list"], {}, False),
    (["gear", "list"], {}, False),
    ([GEAR, "list"], {"start_new_session": True}, False),
    ([GEAR, "list"], {"shell": False}, False),
    (f"{GEAR} list", {"shell": True}, False),
    ([GEAR, "cli", "setup", "--help"], {}, False),
    ([GEAR, "--host", "codex", "cli", "setup"], {"capture_output": True, "text": True}, False),
    ([GEAR, "--host", "claude", "--json", "cli", "setup"], {}, False),
    ([GEAR, "--verbose", "list"], {}, False),
    ([GEAR, "list"], {"env": {"HOME": "OUTSIDE"}}, False),
    ([GEAR, "list"], {"cwd": "OUTSIDE/missing"}, False),
])
def test_the_route_of_each_call(command: Any, options: dict[str, Any], forks: bool,
                                tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    copy = outside / "cli" / "bin" / "gear"
    copy.parent.mkdir(parents=True)
    shutil.copy(GEAR, copy)

    def resolve(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: resolve(item) for key, item in value.items()}
        if isinstance(value, list):
            return [resolve(item) for item in value]
        if isinstance(value, str):
            return str(copy) if value == "COPY" else value.replace("OUTSIDE", str(outside))
        return value

    harness = fork_gear.ForkGear(environ={})

    assert (harness.forkable((resolve(command),), resolve(options)) is not None) is forks


def test_a_call_from_another_thread_uses_a_real_process(harness: fork_gear.ForkGear,
                                                        root: Path) -> None:
    reports: list[dict[str, Any]] = []
    thread = threading.Thread(target=lambda: reports.append(_probe(harness.run, root)))
    thread.start()
    thread.join(30)

    assert reports[0]["ppid"] == os.getpid()


def test_only_subprocess_run_forks(harness: fork_gear.ForkGear, root: Path,
                                   monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", harness.run)

    assert _probe(subprocess.run, root)["ppid"] != os.getpid()
    assert json.loads(subprocess.check_output(_command(root, "probe"),
                                              stdin=subprocess.DEVNULL))["ppid"] != os.getpid()
    with subprocess.Popen(_command(root, "probe"), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, text=True) as process:
        assert process.stdout is not None
        assert json.loads(process.stdout.read())["ppid"] == os.getpid()


@pytest.mark.parametrize(("environ", "enabled"), [
    ({"BOOTGEAR_TEST_REAL_GEAR": "1"}, True),
    ({}, False),
])
def test_the_variable_or_a_disabled_harness_selects_real_processes(
        environ: dict[str, str], enabled: bool) -> None:
    harness = fork_gear.ForkGear(environ=environ)
    harness.enabled = enabled

    assert harness.forkable(([GEAR, "list"],), {}) is None


@pytest.mark.real_gear
def test_the_marker_selects_real_processes(request: pytest.FixtureRequest) -> None:
    assert not fork_gear.allows_fork(request.node)


def test_an_unmarked_test_may_fork(request: pytest.FixtureRequest) -> None:
    assert fork_gear.allows_fork(request.node)


# One command of each provider plugin that registers commands, with its stdin.
PARITY: dict[str, tuple[list[str], str]] = {
    "advisor": (["advisor", "hook", "--help"], ""),
    "cli": (["cli", "coordination", "poll"], ""),
    "converge": (["converge", "converge", "status", "x", "--dir", "."], ""),
    "deputy": (["deputy", "deputy", "--help"], ""),
    "engine": (["engine", "task", "state", "validate",
                str(REPOSITORY / "plugins/engine/state-machines/change-review.yaml")], ""),
    "memory-ledger": (["memory-ledger", "ledger", "doctor"], ""),
    "review": (["review", "self-review", "status"], ""),
    "spec": (["spec", "spec-feedback", "--help"], ""),
}


def test_parity_covers_every_provider_with_commands() -> None:
    providers = {registration.parent.name for registration in REPOSITORY.glob("plugins/*/gear.toml")
                 if tomllib.loads(registration.read_text()).get("commands")}

    assert set(PARITY) == providers


@pytest.mark.real_gear  # so that `subprocess.run` here is the real one
@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
@pytest.mark.parametrize("plugin", sorted(PARITY))
def test_a_fork_and_a_real_process_give_the_same_result(
        plugin: str, host: str, harness: fork_gear.ForkGear, tmp_path: Path) -> None:
    arguments, stdin = PARITY[plugin]
    home = tmp_path / "home"
    home.mkdir()
    env = {name: value for name, value in os.environ.items()
           if not name.endswith("_SESSION_ID") and name != "PI_SESSION_FILE"}
    env.update(HOME=str(home), BOOTGEAR_SESSION_ID="parity", BOOTGEAR_COORDINATION_DIR=str(home))
    command = [GEAR, "--host", host, *arguments]
    options: dict[str, Any] = {"capture_output": True, "text": True, "input": stdin, "env": env,
                               "cwd": tmp_path}

    forked = harness.run(command, **options)
    real = subprocess.run(command, **options, check=False)

    assert harness.forkable((command,), options) is not None
    assert real.stdout or real.stderr
    assert (forked.returncode, forked.stdout, forked.stderr) == (real.returncode, real.stdout, real.stderr)


RECORD = """\
import json, os, sys, sysconfig, traceback
reads = set()
environment = type(os.environ)
original = environment.__getitem__

def record(self, key):
    for frame in traceback.extract_stack()[:-1]:
        if frame.name == "<module>" and frame.filename.startswith(sys.argv[1]):
            reads.add(f"{frame.filename[len(sys.argv[1]):]} reads {key}")
    return original(self, key)

from quality import fork_gear
before = set(sys.modules)
environment.__getitem__ = record
sys.path.insert(0, str(fork_gear.REPOSITORY / "plugins/cli/src"))
if sys.argv[2:]:
    for name in sys.argv[2:]:
        __import__(name)
else:
    fork_gear.preload()
loaded = set(sys.modules) - before
packages = sysconfig.get_paths()["purelib"]
print(json.dumps({
    "reads": sorted(reads),
    "tkinter": "tkinter" in sys.modules,
    "bootgear": sorted(name for name in loaded if name.startswith("bootgear_cli.")),
    "installed": sorted({name.partition(".")[0] for name in loaded
                         if str(getattr(sys.modules[name], "__file__", "")).startswith(packages)}),
}))
"""


def _loaded(*modules: str) -> dict[str, Any]:
    result = subprocess.run([sys.executable, "-s", "-c", RECORD, str(REPOSITORY / "plugins"), *modules],
                            cwd=REPOSITORY, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _main_modules() -> set[str]:
    return {command["exec"][2]
            for registration in REPOSITORY.glob("plugins/*/gear.toml")
            for command in tomllib.loads(registration.read_text()).get("commands", {}).values()
            if command["exec"][1:2] == ["-m"]}


def test_the_preloaded_modules_follow_the_rules() -> None:
    loaded = _loaded()

    assert loaded["reads"] == []
    assert not loaded["tkinter"]
    assert "bootgear_cli.gear" in loaded["bootgear"]
    assert not _main_modules() & set(loaded["bootgear"])
    assert set(loaded["installed"]) <= {"yaml", "_yaml", "tree_sitter"}


def test_the_rule_check_finds_the_modules_that_break_a_rule() -> None:
    loaded = _loaded("bootgear_cli.coordination_cli", "bootgear_cli.setup_window")

    assert any("coordination_cli.py reads" in read for read in loaded["reads"])
    assert loaded["tkinter"]
    assert _main_modules() & set(loaded["bootgear"]) >= {"bootgear_cli.coordination_cli",
                                                         "bootgear_cli.native_setup"}
