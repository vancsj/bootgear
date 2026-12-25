"""Public feedback validation and read-only helper boundaries."""
from __future__ import annotations

import json
import shlex
import subprocess

import pytest


@pytest.mark.parametrize("state,destination,ready,design,problem", [
    pytest.param("empty", None, False, False, "--destination", id="missing-destination"),
    pytest.param("empty", "spec", True, False, None, id="bootstrap"),
    pytest.param("requirements", "spec-review", True, False, None, id="requirements"),
    pytest.param("design", "spec-review", True, True, None, id="design"),
    pytest.param("design", "spec", False, False, None, id="existing-design-refuses-bootstrap"),
    pytest.param("checkpoint", "spec", False, False, "checkpoint", id="checkpoint-refuses-bootstrap"),
    pytest.param("orphan", "spec", False, False, "requirements", id="orphan-refuses-bootstrap"),
])
def test_intake_package_routes_and_no_writes(feedback, state, destination, ready, design, problem):
    task, inventory, _, run, log = feedback
    if state in ("requirements", "design"):
        (task / "requirements.md").write_text("required contract")
    if state in ("design", "orphan"):
        (task / "design.md").write_text("design contract")
    before = {p.name: p.read_bytes() for p in task.iterdir() if p.is_file()}
    env = {"HISTORY": '[{"stage":"spec","visit":1}]'} if state == "checkpoint" else {}
    if destination is None:
        result, data = run("intake", "--observations", inventory)
        assert result.returncode != 0 and data["outcome"] == "refused"
        assert any(problem in item for item in data["problems"])
        assert data["next"] and "example:" in result.stderr and "intake" in result.stderr
        assert not log.exists() and not list(task.iterdir())
        return
    result, data = run("intake", "--observations", inventory, "--destination", destination, **env)
    assert (result.returncode == 0) == ready, result.stdout + result.stderr
    if ready:
        assert data["destination"] == destination
        assert data["design_path"] == (str(task / "design.md") if design else None)
    else:
        assert data["outcome"] == "refused"
        if problem:
            assert any(problem in p for p in data["problems"])
    assert json.loads(log.read_text().splitlines()[0]) == ["self-review", "status", "--task-folder", str(task.resolve()), "--stage", "spec", "--json"]
    assert {p.name: p.read_bytes() for p in task.iterdir() if p.is_file()} == before


@pytest.mark.parametrize("state,problem", [
    pytest.param("covered", None, id="covered"),
    pytest.param("open-gate", "F001 is open in attack", id="open-gate"),
    pytest.param("missing-check", "O1", id="missing-check"),
    pytest.param("prior-slate", "slate", id="prior-slate"),
    pytest.param("empty", None, id="explicit-empty"),
])
def test_gate_requires_coverage_and_normal_converge(feedback, tmp_path, state, problem):
    task, inventory, checks, run, log = feedback
    report = json.loads(checks.read_text())
    if state in ("missing-check", "empty"):
        report["checks"] = []
    if state == "empty":
        inventory.write_text('{"observations": []}')
    if state == "prior-slate":
        report["slate"] = "s0"
        report["checks"][0]["claim_ids"] = ["F001"]
    checks.write_text(json.dumps(report))
    env = {"GATE_OPEN": "1"} if state == "open-gate" else {}
    result, data = run("gate", "--slate", "s1", "--converge-dir", tmp_path,
                       "--observations", inventory, "--checks", checks, **env)
    assert (result.returncode == 0) == (problem is None), result.stdout + result.stderr
    if problem:
        assert any(problem in p for p in data["problems"])
    else:
        assert data["outcome"] == "passed"
        if state == "covered":
            assert data["checks"][0]["claim_ids"] == []
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        assert calls == [["converge", "status", "s1", "--dir", str(tmp_path), "--json"],
                         ["converge", "gate", "s1", "--dir", str(tmp_path), "--json"]]
    assert list(task.iterdir()) == []


def test_gate_groups_invalid_entries_and_fields(feedback, tmp_path):
    _, inventory, checks, run, _ = feedback
    inventory.write_text(json.dumps({"observations": [
        {"id": "O1", "evidence_paths": [str(tmp_path / "missing.txt")]},
        {"id": "O1", "evidence_paths": []}, {"id": "O2"}, {"id": "O3"}]}))
    checks.write_text(json.dumps({"slate": "s1", "checks": [
        {"id": "O1", "state": "checked", "evidence_refs": [], "disposition": "", "claim_ids": ["F999"]},
        {"id": "O1", "state": "unassessed", "evidence_refs": [], "disposition": "", "claim_ids": []},
        {"id": "O9", "state": "checked", "evidence_refs": ["trace:1"], "disposition": "checked", "claim_ids": []}]}))
    result, data = run("gate", "--slate", "s1", "--converge-dir", tmp_path,
                       "--observations", inventory, "--checks", checks)
    assert result.returncode != 0
    text = "\n".join(data["problems"])
    for fragment in ("duplicate observation O1", "duplicate check O1", "unknown observation O9",
                     "O2: missing check", "O3: missing check", "unassessed", "evidence_refs",
                     "disposition", "F999", "missing.txt", "evidence_paths"):
        assert fragment in text


@pytest.mark.parametrize("mode,flag,wants_json", [
    pytest.param(None, None, False, id="default-prose"),
    ("json", None, True),
    ("prose", None, False),
    ("json", "--prose", False),
    ("prose", "--json", True),
])
def test_gear_honors_output_environment_and_explicit_flags(feedback, tmp_path, mode, flag, wants_json):
    _, _, _, run, _ = feedback
    args = [*run.prefix, "settings", "--task-folder", str(tmp_path)]
    if flag is not None:
        args.append(flag)
    env = dict(run.env)
    env.pop("BOOTGEAR_OUTPUT", None)
    if mode is not None:
        env["BOOTGEAR_OUTPUT"] = mode
    result = subprocess.run(args, env=env,
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    if wants_json:
        assert json.loads(result.stdout)["outcome"] == "ready"
    else:
        assert not result.stdout.lstrip().startswith("{")
        assert result.stdout.splitlines()[-1].startswith("next:")


def test_relative_paths_use_caller_folder(feedback, tmp_path):
    _, inventory, checks, run, _ = feedback
    inventory.write_text('{"observations": [{"id":"O1","evidence_paths":["raw.txt"]}]}')
    result, data = run("gate", "--slate", "s1", "--converge-dir", tmp_path,
                       "--observations", inventory.name, "--checks", checks.name,
                       GEAR_CALLER_CWD=str(tmp_path))
    assert result.returncode == 0 and data["observations_path"] == str(inventory.resolve())


def test_option_like_values_refuse_before_public_calls(feedback, tmp_path):
    _, inventory, checks, run, log = feedback
    result, data = run("gate", "--slate=-s1", "--converge-dir", tmp_path,
                       "--observations", inventory, "--checks", checks)
    assert result.returncode != 0 and any("slate" in p for p in data["problems"])
    assert not log.exists()


def test_missing_registered_helpers_report_actual_subprocess_diagnostics(feedback, tmp_path):
    _, inventory, checks, run, _ = feedback
    (run.root / "plugins/review/gear.toml").unlink()
    (tmp_path / "commands/self-review").unlink()
    result, data = run("intake", "--observations", inventory, "--destination", "spec")
    assert result.returncode != 0 and data["outcome"] == "unavailable", result.stdout + result.stderr
    assert "self-review" in data["diagnostic"] and "No such file" in data["diagnostic"]
    (run.root / "plugins/converge/gear.toml").unlink()
    (tmp_path / "commands/converge").unlink()
    result, data = run("gate", "--slate", "s1", "--converge-dir", tmp_path,
                       "--observations", inventory, "--checks", checks)
    assert result.returncode != 0 and data["outcome"] == "unavailable"
    assert "converge" in data["diagnostic"]


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_feedback_settings_through_public_gear_route(feedback, host):
    _, _, _, run, _ = feedback
    result, data = run("settings", BOOTGEAR_HOST=host)
    assert result.returncode == 0, result.stdout + result.stderr
    assert data["outcome"] == "ready"
    for command, owner in (("self-review", "review"), ("converge", "converge")):
        argv = shlex.split(data["capabilities"][command]["command"])
        assert argv[-2:] == [owner, command]
        assert argv[1:3] == ["--host", host]
