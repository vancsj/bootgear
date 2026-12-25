"""R006, R007: the task CLI binds a flow before it runs any checks."""
import json
import os
from pathlib import Path

import pytest
from gear_commands import run_task
from settlement_fixture import valid_settlement

FLOW = """\
start: verify
nodes:
  verify:
    uses: inspect
    next: {pass: succeeded, retry: retry}
    exit_checks:
      pass:
        - {argv: [test, "{first}", "=", yes_value]}
        - {argv: [test, "{second}", "=", yes_value], on_refuse: retry}
  retry: {uses: decide, next: {done: verify}}
"""


@pytest.fixture
def task(tmp_path):
    def call(*args, status=0):
        result = run_task(*args, env=dict(os.environ), cwd=tmp_path)
        assert result.returncode == status, result.stderr or result.stdout
        return result.stdout if status == 0 else result.stderr + result.stdout
    return call


@pytest.mark.parametrize("first,second,force,dest", [
    ("no", "no", False, None), ("yes_value", "no", False, "retry"),
    ("yes_value", "yes_value", False, "succeeded"), ("no", "no", True, "succeeded"),
])
def test_ordered_gates(tmp_path, task, first, second, force, dest):
    source = tmp_path / "settlement"
    source.write_text(valid_settlement(FLOW))
    path = json.loads(task("session", "init", "case", "--settlement-file", str(source), "--json"))["path"]
    task("state", "transition", "case", "--reason", "ready", "--to", "verify", "--confirm-leave")
    args = ["--force"] if force else ["--confirm-leave", "--leave-arg", f"first={first}", "--leave-arg", f"second={second}"]
    before = Path(path).read_bytes()
    result = task("state", "transition", "case", "--reason", "probe", "--to", "succeeded",
                  "--json", *args, status=int(dest is None))
    if dest is None:
        assert Path(path).read_bytes() == before
    else:
        assert json.loads(result)["to"] == dest
        if force:
            assert "exit-check" in json.loads(result)["bypassed"]
            assert "probe" in Path(path).read_text()
