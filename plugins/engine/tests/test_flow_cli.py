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


def adhoc(machine):
    return valid_settlement(machine).split("\n", 1)[1]


@pytest.mark.parametrize("item,instruction", [
    ("change", ""), ("change", "do: Check the patch, "), ("document", "reminder: {do: Check the patch}, "),
], ids=["default", "custom", "nested"])
def test_review_names_the_settled_skill(tmp_path, task, item, instruction):
    path = tmp_path / "settlement"
    machine = f"start: audit\nnodes:\n  audit: {{uses: review, input: {item}, {instruction}next: {{pass: succeeded}}}}\n"
    path.write_text(adhoc(machine).replace("review_skill: review", "review_skill: check-diff"))
    task("session", "init", "local", "--settlement-file", str(path))
    task("state", "transition", "local", "--to", "audit", "--reason", "ready", "--confirm-leave")
    reminder = json.loads(task("state", "current", "local", "--json"))["reminder"]
    assert "check-diff" in reminder["do"]
    if instruction:
        assert "patch" in reminder["do"]


def test_trimmed_workflow_names_the_test_skill_and_keeps_the_review_gate(tmp_path, task):
    import yaml

    source = yaml.safe_load((Path(__file__).parents[1] / "state-machines/ticket-to-pr.yaml").read_text())
    nodes = source["nodes"]
    source["nodes"] = {key: nodes[key] for key in ("clarify", "test-code", "review", "succeeded", "failed")}
    for name, result, target in (("clarify", "done", "test-code"), ("test-code", "pass", "review"),
                                 ("review", "pass", "succeeded")):
        nodes[name]["next"] = {result: target}
        nodes[name]["reminder"].pop("branches", None)
    nodes["review"]["reminder"]["exit_checks"].pop("fix")
    path = tmp_path / "settlement"
    path.write_text(valid_settlement(yaml.safe_dump(source)).replace("test_skill: test", "test_skill: check-suite"))
    task("session", "init", "trim", "--settlement-file", str(path))
    task("state", "transition", "trim", "--to", "test-code", "--reason", "ready", "--confirm-leave")
    assert "check-suite" in task("state", "current", "trim")
    edited = json.loads(task("state", "show", "trim", "--json"))["machine"]
    edited["nodes"]["review"]["next"].append("retry")
    edited["nodes"]["retry"] = {"uses": "inspect", "next": {"done": "test-code"}}
    path.write_text(yaml.safe_dump(edited))
    task("state", "amend", "trim", "--machine-file", str(path), "--reason", "add retry")
    assert "check-suite" in task("state", "current", "trim")
    task("state", "transition", "trim", "--to", "review", "--reason", "passed", "--confirm-leave")
    review = json.loads(task("state", "current", "trim", "--json"))["reminder"]
    assert review["exit_checks"]["succeeded"]["argv"][:2] == ["converge", "gate"]


def test_local_run_restores_the_saved_version(tmp_path, task, monkeypatch):
    from engine.operations import OPERATIONS

    path = tmp_path / "settlement"
    path.write_text(adhoc(FLOW))
    task("session", "init", "local", "--settlement-file", str(path))
    task("state", "transition", "local", "--to", "verify", "--reason", "start", "--confirm-leave")
    before = task("state", "show", "local")
    monkeypatch.setitem(OPERATIONS, "inspect", ("changed", "changed"))
    path.unlink()
    task("session", "validate", "local")
    assert task("state", "show", "local") == before
    recalled = json.loads(task("session", "recall", "local", "--json"))["current_node"]
    assert recalled["current"] == "verify"
    assert recalled["reminder"]["do"] != "changed"
    task("state", "transition", "local", "--to", "succeeded", "--reason", "checked",
         "--confirm-leave", "--leave-arg", "first=yes_value", "--leave-arg", "second=yes_value")
    task("session", "close", "local", "--outcome", "succeeded")


@pytest.mark.parametrize("item,review,expected", [
    ("document", "change", "warn"), ("design", "change", "refuse"),
    ("change", "change", "pass"), ("implementation", "change", "pass"),
    ("change", "document", "refuse"), ("spec", "spec", "pass"),
])
def test_review_routes(tmp_path, task, item, review, expected):
    path = tmp_path / "machine"
    source = f"""start: write
nodes:
  write: {{uses: author, input: {item}, next: {{done: audit}}}}
  audit: {{uses: review, input: {review}, next: {{pass: succeeded}}}}
"""
    path.write_text(source)
    result = task("state", "validate", str(path), "--json", status=int(expected == "refuse"))
    data = json.loads(result)
    if expected == "refuse":
        assert any("write" in problem and "succeeded" in problem for problem in data["problems"])
    elif expected == "warn":
        assert any("write" in notice and "succeeded" in notice for notice in data["notices"])


def test_later_edit_requires_review_or_explicit_reason(tmp_path, task):
    path = tmp_path / "settlement"
    machine = """start: audit
nodes:
  audit: {uses: review, input: change, next: {pass: succeeded, revise: patch}}
  patch: {uses: fix, input: change, next: {done: audit, skip: ship}}
  ship: {uses: deliver, next: {done: succeeded}}
"""
    path.write_text(adhoc(machine))
    args = ("session", "init", "local", "--settlement-file", str(path))
    assert "patch -> ship" in task(*args, status=1)
    path.write_text(adhoc("review_reason: Local disposable change\n" + machine))
    task(*args)
    assert "Local disposable change" in task("state", "show", "local")


@pytest.mark.parametrize("name", sorted(p.stem for p in (Path(__file__).parents[1] / "state-machines").glob("*.yaml")))
def test_extra_check_on_a_copy_keeps_the_fixed_routes(tmp_path, task, name):
    import yaml
    source = yaml.safe_load((Path(__file__).parents[1] / f"state-machines/{name}.yaml").read_text())
    source["nodes"]["clarify"]["exit_checks"] = {"done": {"argv": ["lint"]}}
    path = tmp_path / "machine"
    path.write_text(yaml.safe_dump(source))
    task("state", "validate", str(path))


def test_validate_compares_the_selected_original(tmp_path, task):
    old, new = tmp_path / "old", tmp_path / "new"
    old.write_text(FLOW)
    new.write_text(FLOW.replace("second", "replacement"))
    data = json.loads(task("state", "validate", str(new), "--against", str(old), "--preview", "--json"))
    assert any("{second}" in msg and "{replacement}" in msg for msg in data["notices"])
    assert any("replacement=--leave-arg" in command for command in data["commands"])


def test_renamed_operation_keeps_its_fields(tmp_path, task):
    path = tmp_path / "settlement"
    source = "start: peer\nnodes:\n  peer: {uses: review, input: change, next: {pass: succeeded}}\n"
    path.write_text("\n".join(line for line in adhoc(source).splitlines()
                              if not line.startswith(("review_skill:", "task_folder:"))))
    error = task("session", "init", "local", "--settlement-file", str(path), status=1)
    assert "review_skill" in error and "task_folder" in error


def test_ticket_writes_use_current_graph_and_keep_prior_ownership(tmp_path, task):
    from session_task_fields_test_support import BODY

    path = tmp_path / "settlement"
    read = "start: draft\nnodes:\n  draft: {uses: inspect, next: {done: succeeded}}\n"
    write = read.replace("uses: inspect", "uses: author, input: ticket")
    path.write_text(adhoc(read))
    task("session", "init", "local", "--settlement-file", str(path))
    body = tmp_path / "body"
    body.write_text(BODY)
    command = ("session", "write-ticket", "local", "--body-file", str(body))
    task(*command, status=1)
    for graph, status in [(write, 0), (read, 1)]:
        path.write_text(graph)
        task("state", "amend", "local", "--machine-file", str(path), "--reason", "change scope")
        task(*command, status=status)
        task("session", "validate", "local")


def test_edit_from_state_show_preserves_review_checks(tmp_path, task):
    import yaml
    source = """start: draft
nodes:
  draft: {uses: author, input: change, next: {done: peer}}
  peer: {uses: review, input: change, next: {pass: succeeded}}
"""
    path = tmp_path / "settlement"
    path.write_text(adhoc(source))
    task("session", "init", "editing", "--settlement-file", str(path))
    before = task("state", "show", "editing", "--json")
    machine = json.loads(before)["machine"]
    machine["nodes"]["draft"]["next"].append("succeeded")
    path.write_text(yaml.safe_dump(machine))
    args = ("state", "amend", "editing", "--machine-file", str(path), "--reason", "extra exit")
    assert "draft -> succeeded" in task(*args, status=1)
    assert task("state", "show", "editing", "--json") == before
    machine["review_reason"] = "Inspection only"
    path.write_text(yaml.safe_dump(machine))
    task(*args)
    assert "Inspection only" in task("state", "show", "editing")


@pytest.mark.parametrize("operation", [
    "uses: review, input: change",
    "uses: test, input: change, test_record: true",
])
def test_nonstandard_result_warns_about_missing_gate(tmp_path, task, operation):
    path = tmp_path / "flow"
    path.write_text(f"start: work\nnodes:\n  work: {{{operation}, next: {{done: succeeded}}}}")
    notices = json.loads(task("state", "validate", str(path), "--json"))["notices"]
    assert any("work" in notice and "pass" in notice for notice in notices)


def test_complete_graph_cannot_ignore_result_checks(tmp_path, task):
    path = tmp_path / "flow"
    path.write_text("""nodes:
  clarify: {next: [succeeded], exit_checks: {pass: {argv: [lint]}}}
  succeeded: {terminal: true}
  failed: {terminal: true}
""")
    assert "pass" in task("state", "validate", str(path), status=1)


def test_complete_graph_needs_the_bound_folder_for_a_gate(tmp_path, task):
    path = tmp_path / "settlement"
    source = """nodes:
  clarify:
    reminder: {leave: ready, leave_check: [test, -d, "{task_folder}"]}
    next: [succeeded]
  succeeded: {terminal: true}
  failed: {terminal: true}
"""
    path.write_text("\n".join(line for line in adhoc(source).splitlines() if not line.startswith("task_folder:")))
    assert "task_folder" in task("session", "validate", "case", "--settlement-file", str(path), status=1)


def test_amendment_uses_the_effective_review_skill(tmp_path, task):
    path = tmp_path / "settlement"
    path.write_text(adhoc(FLOW).replace("review_skill: review\n", ""))
    task("session", "init", "skills", "--settlement-file", str(path))
    task("session", "record-decision", "skills", "--mode", "solo",
         "--summary", "AMENDMENT review_skill: absent -> review")
    path.write_text("start: audit\nnodes:\n  audit: {uses: review, input: change, next: {pass: succeeded}}")
    task("state", "amend", "skills", "--machine-file", str(path), "--reason", "add review")


def test_invalid_graph_preserves_known_domain_requirements(tmp_path, task):
    path = tmp_path / "settlement"
    path.write_text(valid_settlement("start: read\nnodes:\n  read: {uses: unknown, next: {done: succeeded}}",
                                     extra="triage_cutoff: product\n").replace("task_type: ticket-to-pr", "task_type: triage"))
    error = task("session", "validate", "case", "--settlement-file", str(path), status=1)
    assert "unknown" in error and "triage_cutoff" not in error
