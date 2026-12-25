"""R006, R007: only the engine's latest process results can satisfy an opted-in exit."""
import json
import os
import sys
from pathlib import Path

import pytest
from gear_commands import run_task
from settlement_fixture import valid_settlement

SOURCE = """start: run
nodes:
  run:
    uses: test
    input: change
    test_record: true
    next: {pass: succeeded, no_suite: finish, fail: retry}
  retry: {uses: decide, next: {done: run}}
  finish: {uses: decide, next: {done: succeeded}}
"""


@pytest.fixture
def run(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "target").write_text("version one")
    path = tmp_path / "settlement"
    path.write_text(valid_settlement(SOURCE).split("\n", 1)[1])

    def task(*args, status=0):
        result = run_task(*args, env={**os.environ, "BOOTGEAR_SESSION_ID": "record"}, cwd=project)
        assert result.returncode == status, result.stderr or result.stdout
        return result.stdout

    task("session", "init", "--settlement-file", str(path))
    task("state", "transition", "--to", "run", "--reason", "start", "--confirm-leave")
    return task


@pytest.mark.parametrize("case", ["missing", "stale", "modified", "lost-output", "failed-retry",
                                  "other-suite", "next-visit", "passed", "force"])
def test_record_gate(tmp_path, run, case):
    def move(dest, *args, status=0):
        return run("state", "transition", "--to", dest, "--reason", "check", "--confirm-leave",
                   "--json", *args, status=status)

    def execute(code, status=0):
        return run("test", "run", "--json", "--", sys.executable, "-c", code, status=status)

    command = "from pathlib import Path; print('probe'); exit(int(Path('../fail').exists()))"
    if case not in {"missing", "force"}:
        result = json.loads(execute(command))
        assert result["exit_code"] == 0 and "probe" in Path(result["output"]).read_text()
        if case == "lost-output":
            Path(result["output"]).unlink()
    if case == "stale":
        (tmp_path / "project/target").write_text("version two")
    if case == "modified":
        execute("from pathlib import Path; Path('target').write_text('new')")
    if case in {"failed-retry", "other-suite"}:
        (tmp_path / "fail").touch()
        execute(command, status=1)
        if case == "other-suite":
            execute("print('different suite')")
    if case == "next-visit":
        move("retry")
        move("run")
    if case == "force":
        assert json.loads(move("succeeded", "--force"))["bypassed"] == ["exit-check"]
    elif case == "passed":
        assert json.loads(move("succeeded"))["to"] == "succeeded"
    else:
        before = run("session", "read", "--section", "state")
        move("finish", status=1)
        assert run("session", "read", "--section", "state") == before


def test_required_commands_must_all_pass(tmp_path, run):
    import yaml

    data = yaml.safe_load(SOURCE)
    commands = [[sys.executable, "-c", f"print({number})"] for number in (1, 2)]
    data["nodes"]["run"]["test_commands"] = commands
    path = tmp_path / "settlement"
    path.write_text(valid_settlement(yaml.safe_dump(data)).split("\n", 1)[1])
    run("session", "init", "--settlement-file", str(path), "--force")
    run("state", "transition", "--to", "run", "--reason", "start", "--confirm-leave")
    run("test", "run", "--", *commands[0])
    gate = ("test", "gate", "--expect", "passed")
    run(*gate, status=1)
    run("test", "run", "--", sys.executable, "-V", status=1)
    run("test", "run", "--", *commands[1])
    run(*gate)


def test_start_failure_does_not_count_as_a_new_suite(run):
    run("test", "run", "--", "missing-test-program", status=1)
    run("test", "run", "--", sys.executable, "-c", "print('ok')")
    run("test", "gate", "--expect", "passed")


@pytest.mark.real_gear
def test_project_commands_keep_the_caller_runtime_and_directory(tmp_path):
    import subprocess

    from gear_commands import TASK

    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "input").write_text("probe")
    source = tmp_path / "settlement"
    graph = SOURCE.replace("    test_record: true", """    test_record: true
    exit_checks:
      pass: {argv: [test, -f, input]}""")
    source.write_text(valid_settlement(graph))
    env = {**os.environ, "VIRTUAL_ENV": str(folder), "BOOTGEAR_SESSION_ID": "caller"}

    def invoke(*args):
        result = subprocess.run([*TASK, *args], cwd=folder, env=env, capture_output=True, text=True, check=False)
        assert result.returncode == 0, result.stderr

    invoke("session", "init", "--settlement-file", str(source))
    invoke("state", "transition", "--to", "run", "--confirm-leave", "--reason", "begin")
    invoke("test", "run", "--", sys.executable, "-c", "import os; assert os.path.samefile(os.environ['VIRTUAL_ENV'], '.')")
    invoke("state", "transition", "--to", "succeeded", "--confirm-leave", "--reason", "checked")
