"""Exercise finder profiles through the public Converge commands on both host routes."""
from __future__ import annotations

import json

from converge import ledger, work

from conftest import HOST, MAIN, Converge


def _policy() -> dict:
    specialist, mechanical = ("gpt-6.2-sol", "gpt-5.6-luna") if HOST == "codex" else ("opus", "haiku")
    if HOST == "pi":
        specialist, mechanical = "fixture/specialist", "fixture/mechanical"
    return {
        "parallelism": {"finder": 3},
        "finder_routing": {
            "default": {"model": mechanical, "effort": "xhigh"},
            "groups": [{"lenses": ["security", "architecture", "architecture-fit"],
                        "workers": 1, "model": specialist, "effort": "high"}],
        },
    }


def _finders(cv: Converge) -> dict:
    package = work.package(ledger.read(cv.path(), "s1"), MAIN, HOST)
    return {item["id"]: item for item in package["workers"] if item["seat"] == "finder"}


def test_routed_finders_use_the_saved_host_policy(cv: Converge) -> None:
    policy = _policy()
    personal = cv.home / f".{HOST}" / "converge.yaml"
    personal.parent.mkdir()
    personal.write_text(json.dumps(policy))
    cv.init(lenses="correctness,security,architecture,architecture-fit")

    personal.write_text('{"parallelism":{"finder":1},"finder_routing":null}')
    assert cv.events()[0]["native_host"] == HOST
    workers = _finders(cv)
    assert list(workers) == ["finder", "finder-2", "finder-3"]
    specialist = policy["finder_routing"]["groups"][0]
    for index, item in enumerate(workers.values()):
        expected = specialist if index == 0 else policy["finder_routing"]["default"]
        assert item["profile"] == {"host": HOST, "model": expected["model"], "effort": expected["effort"]}
    assert {lens for lens, _ in workers["finder"]["assignment"]["find"]} == set(specialist["lenses"])
    assert workers["finder-2"]["assignment"]["find"] == [["correctness", "broken-caller"]]
    assert workers["finder-3"]["assignment"]["find"] == [["correctness", "broken-write"]]


def test_stage_profiles_merge_across_layers_and_direct_use_keeps_default(cv: Converge) -> None:
    policy = _policy()
    routing = policy["finder_routing"]
    fallback = routing["default"]
    spec = {**fallback, "model": routing["groups"][0]["model"]}
    user = cv.home / f".{HOST}" / "converge.yaml"
    user.parent.mkdir(exist_ok=True)
    user.write_text(json.dumps({"finder_routing": {"default": fallback, "spec": spec}}))
    project = cv.project / ".bootgear" / "config" / "converge.yaml"
    project.parent.mkdir(parents=True)
    project.write_text("finder_routing: {spec: {effort: low}}\n")
    task = cv.root / "task.yaml"
    task.write_text("finder_routing: {spec: {effort: high}}\n")
    args = ("config", "resolve", "--project-root", str(cv.project))
    merged = json.loads(cv(*args, "--json").stdout)["effective"]["finder_routing"]
    assert merged["spec"] == {**spec, "effort": "low"} and merged["code"] == fallback
    resolved = json.loads(cv(*args, "--config", str(task), "--prose").stdout)["effective"]["finder_routing"]
    assert resolved["spec"] == {**spec, "effort": "high"} and resolved["code"] == fallback
    cv.init("s1", "correctness", MAIN, "--mode", "both", "--config", str(task))
    assert _finders(cv)["finder"]["profile"] == {"host": HOST, **fallback}
    assert cv.events()[0]["config"]["finder_routing"] == {"default": fallback}


def test_stage_group_conflict_lists_routing_files_before_writes(cv: Converge) -> None:
    policy = _policy()["finder_routing"]
    user = cv.home / f".{HOST}" / "converge.yaml"
    user.parent.mkdir(exist_ok=True)
    user.write_text(json.dumps({"finder_routing": {"default": policy["default"]}}))
    project = cv.project / ".bootgear" / "config" / "converge.yaml"
    project.parent.mkdir(parents=True)
    project.write_text(json.dumps({"finder_routing": {"groups": policy["groups"]}}))
    task = cv.root / "task.yaml"
    task.write_text(json.dumps({"finder_routing": {"code": policy["default"]}}))
    error = cv.refused("init", "s1", "--as", MAIN, "--lenses", "correctness", "--config", str(task),
                       "--project-root", str(cv.project), "--angles", str(cv.angles))
    assert all(error.count(str(path)) == 1 for path in (user, project, task)), error
    assert not cv.path().exists()
    task.write_text(json.dumps({"parallelism": {"finder": 0}, "finder_routing": {"code": policy["default"]}}))
    error = cv("config", "resolve", "--project-root", str(cv.project), "--config", str(task), code=2).stderr
    assert "parallelism.finder" in error and str(project) in error and str(user) in error
    task.write_text(json.dumps({"finder_routing": {"groups": [], "code": policy["default"]}}))
    cv.init("s1", "correctness", MAIN, "--config", str(task))
    assert list(_finders(cv)) == ["finder"]


def test_stage_profile_refusals_identify_invalid_fields(cv: Converge) -> None:
    fallback = _policy()["finder_routing"]["default"]
    path = cv.root / "task.yaml"
    for overrides, fields in [
        ({"specs": fallback, "spec": {"model": "-bad", "effort": "invalid"}}, ("specs", "spec.model", "spec.effort")),
        ({"code": {"effort": "high"}}, ("code.model",)),
        ({"spec": None}, ("finder_routing.spec",)),
    ]:
        path.write_text(json.dumps({"finder_routing": {"default": fallback, **overrides}}))
        error = cv("config", "resolve", "--project-root", str(cv.project), "--config", str(path), code=2).stderr
        assert all(error.count(field) == 1 for field in fields), error
    path.write_text(json.dumps({"parallelism": {"finder": 0}, "finder_routing": {
        "default": fallback, "spec": {"effort": "high"}}}))
    error = cv("config", "resolve", "--project-root", str(cv.project), "--config", str(path), code=2).stderr
    assert "parallelism.finder" in error and "spec.model" in error
    user = cv.home / f".{HOST}" / "converge.yaml"
    user.parent.mkdir(exist_ok=True)
    user.write_text("finder_routing: [")
    path.write_text(json.dumps({"finder_routing": {"spec": fallback}}))
    error = cv("config", "resolve", "--project-root", str(cv.project), "--config", str(path), code=2).stderr
    assert str(user) in error and "finder_routing.default" not in error


def test_report_rules_extend_the_task_configuration(cv: Converge) -> None:
    task = cv.root / "rules.yaml"
    task.write_text("parallelism: {finder: 3, r1: 3, r2: 1}\ncutoff: {report_rules: [R004]}\n")
    cv.init("with-rules", "correctness", MAIN, "--config", str(task), "--report-rule", "R006")
    cutoff = cv.events("with-rules")[0]["config"]["cutoff"]
    assert cutoff["report_rules"] == ["R004", "R006"]


def test_routing_capacity_is_checked_before_snapshots_or_slate_writes(cv: Converge) -> None:
    policy = _policy()
    policy["parallelism"]["finder"] = 1
    task = cv.root / "capacity.yaml"
    task.write_text(json.dumps(policy))
    error = cv.refused("init", "s1", "--as", MAIN, "--lenses", "correctness,security",
                       "--angles", str(cv.angles), "--config", str(task), "--snapshot", "--pass", "1")
    assert "default angles need a worker within finder budget 1" in error
    assert not cv.path().exists()
