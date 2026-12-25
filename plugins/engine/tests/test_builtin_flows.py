"""R006, R007: compare every shipped graph and command view to the frozen complete graphs."""
import os
from pathlib import Path

import pytest
import yaml
from engine.operations import expand, fields
from gear_commands import run_task
from settlement_fixture import valid_settlement

HERE = Path(__file__).parent
EXPECTED = HERE.parent / "state-machines"
SOURCES = HERE / "fixtures/flows"
REQUIRED = {
    "ticket-to-pr": {"review_skill", "spec_skill", "task_folder", "test_skill"},
    "change-review": {"review_skill", "spec_skill", "task_folder"},
    "design-doc": {"spec_skill", "work_dir"},
    "ticket-writing": set(),
    "triage": {"test_skill", "triage_cutoff"},
    "artefact-review": {"artefact_review", "task_folder"},
}


def views(folder, machine):
    def task(*args):
        result = run_task(*args, env={**os.environ, "HOME": str(folder)}, cwd=folder)
        assert result.returncode == 0, result.stderr or result.stdout
        return result.stdout

    path = folder / "graph.yaml"
    path.write_text(machine)
    yield task("state", "diagram", str(path))
    name = yaml.safe_load(machine)["name"]
    extra = {"triage": "triage_cutoff: product\n", "design-doc": "work_dir: ~/work\n",
             "artefact-review": f"artefact_review: {{request: inspect, inputs: [{path}]}}\n"}
    settlement = valid_settlement(machine, extra=extra.get(name, ""))
    path.write_text(settlement.replace("task_type: ticket-to-pr", f"task_type: {name}"))
    task("session", "init", "flow", "--force", "--settlement-file", str(path))
    yield task("state", "show", "flow")
    for name in yaml.safe_load(machine)["nodes"]:
        if name != "clarify":
            yield task("state", "transition", "flow", "--to", name, "--reason", "compare", "--force")
        yield task("state", "current", "flow")


@pytest.mark.parametrize("name", REQUIRED)
def test_builtin_contract(tmp_path, name):
    expected = (EXPECTED / f"{name}.yaml").read_text()
    source = yaml.safe_load((SOURCES / f"{name}.yaml").read_text())
    actual = expand(source)
    assert actual == yaml.safe_load(expected)
    assert fields(source) == REQUIRED[name]
    assert list(views(tmp_path, yaml.safe_dump(actual, sort_keys=False))) == list(views(tmp_path, expected))
