"""A registered Python command runs in the Gear process and behaves as its own process did."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import sysconfig
from pathlib import Path
from textwrap import dedent

import pytest
from bootgear_cli import runtime

from .gear_test_support import CLI_ROOT, GEAR, REPO

pytestmark = pytest.mark.real_gear

BASE_PYTHON = Path(sys.base_prefix, "bin",
                   f"python{sys.version_info[0]}.{sys.version_info[1]}").resolve()

REGISTRATION = """\
[plugin]
name = "demo"

[commands.script]
exec = ["python3", "scripts/probe.py"]

[commands.module]
exec = ["python3", "-m", "probe_module"]

[commands.shell]
exec = ["./bin/probe"]

[reminders.after_compaction]
exec = ["python3", "scripts/remind.py"]
"""

REPORT = """\
import json, os, sys

names = ("GEAR_CALLER_CWD", "GEAR_ROOT", "GEAR_PLUGIN", "GEAR_PLUGIN_ROOT", "GEAR_COMMAND",
         "CLAUDE_PLUGIN_ROOT", "PLUGIN_ROOT", "BOOTGEAR_PROG", "BOOTGEAR_HOST", "VIRTUAL_ENV",
         "PATH", "PYTHONPATH", "CALLER_VALUE")
print(json.dumps({"pid": os.getpid(), "argv": sys.argv, "cwd": os.getcwd(), "path": sys.path,
                  "executable": sys.executable, "stdin": sys.stdin.read(),
                  "env": {name: os.environ.get(name) for name in names}}))
print("on stderr", file=sys.stderr)
raise SystemExit(3)
"""


@pytest.fixture(scope="module")
def environment(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A shared runtime: a virtual environment of the base interpreter with the test packages."""
    path = tmp_path_factory.mktemp("runtimes") / runtime.environment_path(interpreter=BASE_PYTHON).name
    subprocess.run([str(BASE_PYTHON), "-m", "venv", "--without-pip", str(path)], check=True)
    for entry in Path(sysconfig.get_paths()["purelib"]).iterdir():
        (_site_packages(path) / entry.name).symlink_to(entry)
    (path / ".ready").touch()
    path.with_suffix(".lock").touch()
    return path


def _site_packages(environment: Path) -> Path:
    return environment / f"lib/python{sys.version_info[0]}.{sys.version_info[1]}/site-packages"


@pytest.fixture(params=["claude", "codex", "pi"])
def env(request: pytest.FixtureRequest, tmp_path: Path, environment: Path) -> dict[str, str]:
    data = tmp_path / "gear-data" / "bootgear"
    data.mkdir(parents=True)
    (data / "python").write_text(f"{BASE_PYTHON}\n")
    (data / "runtimes").symlink_to(environment.parent, target_is_directory=True)
    home = tmp_path / "gear-home"
    home.mkdir()
    return {"PATH": os.environ["PATH"], "HOME": str(home), "XDG_DATA_HOME": str(data.parent),
            "LANG": "C.UTF-8", "BOOTGEAR_HOST": request.param}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    plugin = tmp_path / "root" / "plugins" / "demo"
    for name in ("src", "scripts", "bin"):
        (plugin / name).mkdir(parents=True)
    (plugin / "gear.toml").write_text(REGISTRATION)
    (plugin / "scripts/probe.py").write_text(REPORT)
    (plugin / "src/probe_module.py").write_text(REPORT)
    (plugin / "scripts/remind.py").write_text("import os\nprint(os.getpid())\n")
    (plugin / "bin/probe").write_text("#!/bin/sh\necho $$\n")
    (plugin / "bin/probe").chmod(0o755)
    return plugin.parents[1]


def _start(root: Path, env: dict[str, str], *args: str, prefix: tuple[str, ...] = ()
           ) -> subprocess.Popen[str]:
    """Gear as a process whose pid is the Gear pid: bash replaces itself with the interpreter."""
    return subprocess.Popen(
        [*prefix, str(GEAR), "--host", env["BOOTGEAR_HOST"], "--root", str(root), *args], cwd=root, env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _run(root: Path, env: dict[str, str], *args: str, stdin: str = ""
         ) -> tuple[int, int, str, str]:
    with _start(root, env, *args) as process:
        stdout, stderr = process.communicate(stdin, timeout=30)
    return process.pid, process.returncode, stdout, stderr


@pytest.mark.parametrize("form", ["script", "module"])
def test_python_command_runs_in_the_gear_process(form: str, root: Path, env: dict[str, str],
                                                 environment: Path, tmp_path: Path) -> None:
    plugin = root / "plugins/demo"
    extra = tmp_path / "caller-packages"
    extra.mkdir()
    caller = {**env, "PYTHONPATH": str(extra), "CALLER_VALUE": "kept"}

    pid, code, stdout, stderr = _run(root, caller, "demo", form, "a b", "--x", stdin="one\r\ntwo\n")

    assert (code, stderr) == (3, "on stderr\n")
    report = json.loads(stdout)
    assert report["pid"] == pid
    script = "scripts/probe.py" if form == "script" else str(plugin / "src/probe_module.py")
    assert report["argv"] == [script, "a b", "--x"]
    assert report["cwd"] == str(plugin)
    assert report["stdin"] == "one\r\ntwo\n"
    assert Path(report["executable"]).parts[-3:] == (environment.name, "bin", "python")
    paths = [str(CLI_ROOT / "src"), str(plugin / "src"), str(plugin / "scripts"), str(extra)]
    start = str(plugin / "scripts") if form == "script" else str(plugin)
    expected = list(dict.fromkeys([start, *paths]))
    assert report["path"][:len(expected)] == expected
    assert Path(report["path"][-1]).resolve() == _site_packages(environment).resolve()
    assert str(CLI_ROOT) not in report["path"]
    assert not any(Path(entry).name == "site-packages" for entry in report["path"][:-1])
    values = report["env"]
    assert values["CALLER_VALUE"] == "kept"
    assert values["GEAR_CALLER_CWD"] == str(root)
    assert values["GEAR_ROOT"] == str(root)
    assert values["GEAR_PLUGIN"] == "demo"
    assert values["GEAR_COMMAND"] == form
    assert values["GEAR_PLUGIN_ROOT"] == values["CLAUDE_PLUGIN_ROOT"] == values["PLUGIN_ROOT"] == str(plugin)
    assert values["BOOTGEAR_PROG"].endswith(f"demo {form}")
    assert values["BOOTGEAR_HOST"] == env["BOOTGEAR_HOST"]
    assert Path(values["VIRTUAL_ENV"]).name == environment.name
    assert values["PATH"] == f"{values['VIRTUAL_ENV']}/bin{os.pathsep}{env['PATH']}"
    assert values["PYTHONPATH"] == os.pathsep.join(paths)


def test_event_handlers_and_other_commands_keep_their_own_process(root: Path,
                                                                  env: dict[str, str]) -> None:
    for args in (("event", "after_compaction"), ("demo", "shell")):
        pid, code, stdout, stderr = _run(root, env, *args)

        assert code == 0, stderr
        assert int(stdout) != pid


WAIT = """\
import os, sys, time
print(os.getpid(), flush=True)
time.sleep(30)
"""


@pytest.mark.parametrize(("signum", "ignored"), [
    (signal.SIGINT, False), (signal.SIGTERM, False), (signal.SIGKILL, False), (signal.SIGHUP, False),
    (signal.SIGINT, True), (signal.SIGTERM, True),
])
def test_a_signal_gives_the_caller_the_same_status(signum: signal.Signals, ignored: bool, root: Path,
                                                   env: dict[str, str]) -> None:
    (root / "plugins/demo/scripts/probe.py").write_text(WAIT)
    # A background job ignores SIGINT, so set the state of this case. SIGKILL has no state to set.
    state = ("import os, signal, sys; n = int(sys.argv[1]); "
             "n == signal.SIGKILL or signal.signal(n, int(sys.argv[2])); os.execv(sys.argv[3], sys.argv[3:])")
    prefix = (sys.executable, "-c", state, str(int(signum)), str(int(ignored)))

    with _start(root, env, "demo", "script", prefix=prefix) as process:
        try:
            assert process.stdout is not None
            assert int(process.stdout.readline()) == process.pid
            process.send_signal(signum)
            if ignored:  # the command keeps running
                with pytest.raises(subprocess.TimeoutExpired):
                    process.wait(timeout=1)
                return
            assert process.wait(timeout=10) == -signum
        finally:
            process.kill()


LOCK_PROBE = """\
import atexit, fcntl, os, sys

def state(label):
    with open(os.environ["VIRTUAL_ENV"] + ".lock", "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(label, "locked", flush=True)
        else:
            print(label, "free", flush=True)

atexit.register(state, "atexit")
print(os.getpid())
state("main")
"""


def test_the_runtime_lock_is_held_until_the_provider_ends(root: Path, env: dict[str, str]) -> None:
    (root / "plugins/demo/scripts/probe.py").write_text(LOCK_PROBE)

    pid, code, stdout, stderr = _run(root, env, "demo", "script")

    assert code == 0, stderr
    assert stdout.splitlines() == [str(pid), "main locked", "atexit locked"]


@pytest.mark.parametrize("error", ["OSError('boom')", "RuntimeError('boom')"])
def test_a_provider_exception_shows_its_traceback(error: str, root: Path,
                                                  env: dict[str, str]) -> None:
    (root / "plugins/demo/scripts/probe.py").write_text(
        f"import os\nprint(os.getpid())\nraise {error}\n")

    pid, code, stdout, stderr = _run(root, env, "demo", "script")

    assert (code, stdout) == (1, f"{pid}\n")
    assert stderr.startswith("Traceback (most recent call last):\n")
    assert stderr.endswith(f"{error.split('(')[0]}: boom\n")
    assert "gear:" not in stderr


def test_provider_objects_are_still_finalized(root: Path, env: dict[str, str]) -> None:
    (root / "plugins/demo/scripts/probe.py").write_text(dedent("""\
        import os

        class Last:
            def __init__(self):
                self.itself = self

            def __del__(self):
                os.write(1, b"finalized\\n")

        Last()
    """))

    _, code, stdout, stderr = _run(root, env, "demo", "script")

    assert (code, stdout, stderr) == (0, "finalized\n", "")


def test_user_site_packages_do_not_load(root: Path, env: dict[str, str], tmp_path: Path) -> None:
    user = tmp_path / "user-base"
    packages = _site_packages(user)
    packages.mkdir(parents=True)
    (packages / "only_in_user_site.py").write_text("")
    (packages / "startup.pth").write_text("import sys; print('user site ran', file=sys.stderr)\n")
    (root / "plugins/demo/scripts/probe.py").write_text(dedent("""\
        import importlib.util, os, sys
        print(os.getpid(), importlib.util.find_spec("only_in_user_site"), str(sys.argv[1]) in sys.path)
    """))

    pid, code, stdout, stderr = _run(root, {**env, "PYTHONUSERBASE": str(user)},
                                     "demo", "script", str(packages))

    assert (code, stderr) == (0, "")
    assert stdout == f"{pid} None False\n"


def test_ledger_doctor_names_the_runtime_interpreter(env: dict[str, str], environment: Path,
                                                     tmp_path: Path) -> None:
    result = subprocess.run([str(GEAR), "--host", env["BOOTGEAR_HOST"], "--root", str(REPO),
                             "memory-ledger", "ledger", "doctor"],
                            cwd=tmp_path, env=env, capture_output=True, text=True, check=False)

    assert f"{environment.name}/bin/python" in result.stdout, result.stdout + result.stderr
