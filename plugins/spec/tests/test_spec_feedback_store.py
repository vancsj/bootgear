"""Observation store, invariant lock and impl-gate through the public Gear route."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

STORE = "observation-store.json"
LOCK = "invariants.lock.json"
HOSTS = ["claude", "codex"]
HEADINGS = ["Goal", "Acceptance checks", "Contracts"]
REQUIREMENTS = """# Requirements

## Goal

The spec stage stays bounded.

## Boundaries

Anything may change here.

## Contracts

| C1 | Round check. |

## Acceptance checks

| AC1 | A walk enters the node twice. |
"""


def evidence(run) -> str:
    return str(run.task.parent / "raw.txt")


def file_row(run, oid="O1", **env):
    return run("file", "--id", oid, "--evidence-path", evidence(run), **env)


def close_row(run, tmp_path, disposition="reviewed", ref="spec revision 2", oid="O1", **env):
    checks = tmp_path / "checks.json"
    return run("close", "--id", oid, "--disposition", disposition, "--evidence-ref", ref,
               "--slate", "s1", "--converge-dir", tmp_path, "--checks", checks, **env)


def rows(task: Path) -> list[dict]:
    return json.loads((task / STORE).read_text())["observations"]


def snapshot(task: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(task.iterdir())
            if p.is_file() and p.name != ".spec-feedback.lock"}


def write_requirements(task: Path, text: str = REQUIREMENTS) -> None:
    (task / "requirements.md").write_text(text)


@pytest.mark.parametrize("host", HOSTS)
def test_file_adds_open_row_for_current_run(feedback, host):
    task, _, _, run, _ = feedback
    result, data = file_row(run, BOOTGEAR_HOST=host)
    assert result.returncode == 0, result.stdout + result.stderr
    assert data["outcome"] == "ready"
    assert rows(task) == [{"id": "O1", "run": "run-a", "evidence_paths": [evidence(run)],
                           "status": "open"}]
    result, data = file_row(run, "O2", BOOTGEAR_HOST=host)
    assert [row["id"] for row in rows(task)] == ["O1", "O2"]


def test_file_refuses_bad_input_with_grouped_problems_and_keeps_file(feedback, tmp_path):
    task, _, _, run, _ = feedback
    file_row(run)
    before = snapshot(task)
    result, data = run("file", "--id", "O1", "--evidence-path", tmp_path / "missing.txt",
                       "--evidence-path", tmp_path / "missing-too.txt")
    assert result.returncode != 0 and data["outcome"] == "refused"
    text = "\n".join(data["problems"])
    for fragment in ("O1", "missing.txt", "missing-too.txt"):
        assert fragment in text
    assert snapshot(task) == before


def test_file_without_run_id_refuses(feedback):
    task, _, _, run, _ = feedback
    env = {key: value for key, value in run.env.items() if key != "BOOTGEAR_SESSION_ID"}
    result = subprocess.run([*run.prefix, "file", "--task-folder", str(task), "--json",
                             "--id", "O1", "--evidence-path", evidence(run)],
                            env=env, text=True, capture_output=True, check=False)
    data = json.loads(result.stdout)
    assert result.returncode != 0 and any("run" in p for p in data["problems"])
    assert not (task / STORE).exists()


def test_sixth_observation_of_a_run_is_refused_and_other_run_does_not_count(feedback):
    task, _, _, run, _ = feedback
    for index in range(1, 6):
        assert file_row(run, f"O{index}")[0].returncode == 0
    before = snapshot(task)
    result, data = file_row(run, "O6")
    assert result.returncode != 0 and data["outcome"] == "refused"
    assert any("5" in p for p in data["problems"])
    assert snapshot(task) == before
    result, _ = file_row(run, "O6", BOOTGEAR_SESSION_ID="run-b")
    assert result.returncode == 0
    assert [row["run"] for row in rows(task)].count("run-b") == 1
    assert file_row(run, "O7", BOOTGEAR_SESSION_ID="run-b")[0].returncode == 0


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("disposition,ref", [("reviewed", "spec revision 2"),
                                             ("deferred", "todo:follow-up-3"),
                                             ("rejected", "the stop matches the spec")])
def test_close_records_each_disposition(feedback, tmp_path, host, disposition, ref):
    task, _, _, run, log = feedback
    file_row(run, BOOTGEAR_HOST=host)
    result, data = close_row(run, tmp_path, disposition, ref, BOOTGEAR_HOST=host)
    assert result.returncode == 0, result.stdout + result.stderr
    assert data["outcome"] == "passed"
    assert rows(task) == [{"id": "O1", "run": "run-a", "evidence_paths": [evidence(run)],
                           "status": "closed", "disposition": disposition, "slate": "s1",
                           "evidence_ref": ref}]
    assert [json.loads(line)[:2] for line in log.read_text().splitlines()] == [
        ["converge", "status"], ["converge", "gate"]]


@pytest.mark.parametrize("owner", ["run-a", "run-b"], ids=["same-run", "other-run"])
def test_close_accepts_checks_that_cover_other_rows(feedback, tmp_path, owner):
    task, _, checks, run, _ = feedback
    file_row(run, BOOTGEAR_SESSION_ID=owner)
    file_row(run, "O2")
    report = json.loads(checks.read_text())
    report["checks"].append({**report["checks"][0], "id": "O2"})
    checks.write_text(json.dumps(report))
    assert close_row(run, tmp_path)[0].returncode == 0
    assert [row["status"] for row in rows(task)] == ["closed", "open"]
    assert rows(task)[0]["run"] == owner


def break_slate(checks: Path) -> None:
    report = json.loads(checks.read_text())
    report["slate"] = "s0"
    checks.write_text(json.dumps(report))


def drop_row(checks: Path) -> None:
    checks.write_text(json.dumps({"slate": "s1", "checks": []}))


def other_row_only(checks: Path) -> None:
    report = json.loads(checks.read_text())
    report["checks"][0]["id"] = "O2"
    checks.write_text(json.dumps(report))


def unassess(checks: Path) -> None:
    report = json.loads(checks.read_text())
    report["checks"][0]["state"] = "unassessed"
    checks.write_text(json.dumps(report))


@pytest.mark.parametrize("mutate,fragment", [
    pytest.param(None, "F001 is open in attack", id="open-gate"),
    (break_slate, "slate"), (drop_row, "O1"), (other_row_only, "O1"), (unassess, "unassessed")])
def test_close_refuses_missing_or_foreign_checks_and_keeps_file(feedback, tmp_path, mutate, fragment):
    task, _, checks, run, _ = feedback
    file_row(run)
    file_row(run, "O2")
    if mutate is not None:
        mutate(checks)
    before = snapshot(task)
    env = {"GATE_OPEN": "1"} if mutate is None else {}
    result, data = close_row(run, tmp_path, **env)
    assert result.returncode != 0 and data["outcome"] == "refused", result.stdout
    assert fragment in "\n".join(data["problems"])
    assert snapshot(task) == before


@pytest.mark.parametrize("args,fragment", [
    (("--disposition", "ignored", "--evidence-ref", "x"), "disposition"),
    (("--disposition", "deferred", "--evidence-ref", " "), "evidence_ref"),
    (("--disposition", "rejected", "--evidence-ref", "two\\nlines"), "evidence_ref"),
])
def test_close_refuses_invalid_disposition_or_reference(feedback, tmp_path, args, fragment):
    task, _, checks, run, _ = feedback
    file_row(run)
    before = snapshot(task)
    arguments = [value.replace("\\n", "\n") for value in args]
    result, data = run("close", "--id", "O1", *arguments, "--slate", "s1",
                       "--converge-dir", tmp_path, "--checks", checks)
    assert result.returncode != 0 and data["outcome"] == "refused"
    assert fragment in "\n".join(data["problems"])
    assert snapshot(task) == before


def test_close_refuses_unknown_and_closed_rows(feedback, tmp_path):
    task, _, _, run, _ = feedback
    result, data = close_row(run, tmp_path, oid="O9")
    assert result.returncode != 0 and any("O9" in p for p in data["problems"])
    file_row(run)
    assert close_row(run, tmp_path)[0].returncode == 0
    before = snapshot(task)
    result, data = close_row(run, tmp_path)
    assert result.returncode != 0 and any("closed" in p for p in data["problems"])
    assert snapshot(task) == before


@pytest.mark.parametrize("host", HOSTS)
def test_lock_then_check_passes_on_unchanged_text(feedback, host):
    task, _, _, run, _ = feedback
    write_requirements(task)
    result, data = run("invariants lock", BOOTGEAR_HOST=host)
    assert result.returncode == 0, result.stdout + result.stderr
    assert data["outcome"] == "ready"
    assert set(json.loads((task / LOCK).read_text())["sections"]) == set(HEADINGS)
    result, data = run("invariants check", BOOTGEAR_HOST=host)
    assert result.returncode == 0 and data["outcome"] == "passed", result.stdout


@pytest.mark.parametrize("heading", HEADINGS)
def test_check_fails_after_edit_of_each_locked_heading(feedback, heading):
    task, _, _, run, _ = feedback
    write_requirements(task)
    run("invariants lock")
    other = [name for name in HEADINGS if name != heading]
    text = (task / "requirements.md").read_text()
    marker = f"## {heading}\n\n"
    write_requirements(task, text.replace(marker, marker + "An extra rule.\n\n", 1))
    result, data = run("invariants check")
    assert result.returncode != 0 and data["outcome"] == "refused"
    problems = "\n".join(data["problems"])
    assert heading in problems
    assert not any(name in problems for name in other)


def test_check_ignores_edits_outside_locked_headings_and_relock_recovers(feedback):
    task, _, _, run, _ = feedback
    write_requirements(task)
    run("invariants lock")
    text = (task / "requirements.md").read_text()
    write_requirements(task, text.replace("Anything may change here.", "Changed boundary."))
    assert run("invariants check")[0].returncode == 0
    write_requirements(task, text.replace("The spec stage stays bounded.", "A new goal."))
    assert run("invariants check")[0].returncode != 0
    assert run("invariants lock")[0].returncode == 0
    assert run("invariants check")[0].returncode == 0


def test_check_fails_without_lock_and_without_heading(feedback):
    task, _, _, run, _ = feedback
    write_requirements(task)
    result, data = run("invariants check")
    assert result.returncode != 0 and any("lock" in p for p in data["problems"])
    run("invariants lock")
    write_requirements(task, REQUIREMENTS.replace("## Contracts", "## Interfaces"))
    result, data = run("invariants check")
    assert result.returncode != 0 and any("Contracts" in p for p in data["problems"])


@pytest.mark.parametrize("existing", [False, True], ids=["missing-contracts-no-lock", "all-missing-old-lock"])
def test_lock_refuses_every_missing_heading_in_one_message_and_keeps_old_lock(feedback, existing):
    task, _, _, run, _ = feedback
    write_requirements(task)
    if existing:
        run("invariants lock")
    text = "# Requirements\n\n## Boundaries\n\ntext\n" if existing else REQUIREMENTS.replace("## Contracts", "## Renamed")
    write_requirements(task, text)
    before = snapshot(task)
    result, data = run("invariants lock")
    problems = "\n".join(data["problems"])
    missing = HEADINGS if existing else ["Contracts"]
    assert result.returncode != 0 and data["outcome"] == "refused"
    assert all(name in problems for name in missing)
    assert snapshot(task) == before
    assert (task / LOCK).exists() is existing


@pytest.mark.parametrize("owner", ["run-a", "run-b"], ids=["same-run", "other-run"])
def test_impl_gate_refuses_each_case_and_passes_after_close_and_lock(feedback, tmp_path, owner):
    task, _, _, run, _ = feedback
    write_requirements(task)
    run("invariants lock")
    assert run("impl-gate")[0].returncode == 0
    assert not (task / STORE).exists()
    (task / LOCK).unlink()
    file_row(run, BOOTGEAR_SESSION_ID=owner)
    result, data = run("impl-gate")
    problems = "\n".join(data["problems"])
    assert result.returncode != 0 and data["outcome"] == "refused"
    assert "O1" in problems and "lock" in problems
    run("invariants lock")
    result, data = run("impl-gate")
    problems = "\n".join(data["problems"])
    assert result.returncode != 0 and "O1" in problems and "lock" not in problems
    assert close_row(run, tmp_path)[0].returncode == 0
    result, data = run("impl-gate")
    assert result.returncode == 0 and data["outcome"] == "passed", result.stdout
    text = (task / "requirements.md").read_text()
    write_requirements(task, text.replace("A walk enters", "A walk skips"))
    result, data = run("impl-gate")
    assert result.returncode != 0 and "Acceptance checks" in "\n".join(data["problems"])
    run("invariants lock")
    assert run("impl-gate")[0].returncode == 0


@pytest.mark.parametrize("host", HOSTS)
def test_intake_store_limit_flag_fails_below_five_and_passes_at_five(feedback, host):
    _, inventory, _, run, _ = feedback
    args = ("--observations", inventory, "--destination", "spec", "--store-limit-reached")
    result, data = run("intake", *args, BOOTGEAR_HOST=host)
    assert result.returncode != 0 and any("0 of 5" in p for p in data["problems"]), result.stdout
    for index in range(1, 6):
        file_row(run, f"O{index}", BOOTGEAR_SESSION_ID="run-b" if index == 5 else "run-a")
    result, data = run("intake", *args, BOOTGEAR_HOST=host)
    assert result.returncode != 0 and any("4 of 5" in p for p in data["problems"])
    file_row(run, "O6")
    result, data = run("intake", *args, BOOTGEAR_HOST=host)
    assert result.returncode == 0 and data["outcome"] == "ready", result.stdout
    result, data = run("intake", "--observations", inventory, "--destination", "spec",
                       BOOTGEAR_SESSION_ID="run-c")
    assert result.returncode == 0
