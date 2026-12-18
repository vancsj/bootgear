"""Standalone `act` and `no-refutation` take one batch object and write all of it or nothing."""
from __future__ import annotations

import json
from typing import Any

import pytest
from converge import ledger
from test_no_refutation import checks

from conftest import BATCH_1, FILE_EVIDENCE, FINDER, R1, Converge


def _write(cv: Converge, value: Any, name: str = "batch.json") -> str:
    path = cv.root / name
    path.write_text(json.dumps(value))
    return str(path)


def _file(cv: Converge, claim: str, loc: str = "src/a.py:10") -> dict[str, Any]:
    return {"slate": "s1", "source_seq": len(cv.events()), "role": FINDER, "action": "file",
            "lens": "correctness", "angle": "changed-contract", "origin": "lens", "loc": loc,
            "claim": claim, "trigger": "caller passes None", "evidence": FILE_EVIDENCE, "tier": "traced"}


def _find_run(cv: Converge, result: list[str]) -> dict[str, Any]:
    return {"slate": "s1", "source_seq": len(cv.events()), "role": FINDER, "action": "find-run",
            "lens": "correctness", "angle": "changed-contract", "tell": "signature changed",
            "searches": "rg callers", "positive_control": "rg callers finds one", "result": result}


def test_a_finder_batch_files_claims_and_names_them_in_find_run_by_reference(cv: Converge) -> None:
    # A1: claim actions apply first, so the find-run listed first still sees both claims.
    cv.init()
    batch = {"actions": [_find_run(cv, ["actions[1]", "actions[2]"]),
                         _file(cv, "first claim"), _file(cv, "second claim", "src/b.py:3")]}
    result = cv.ok("act", "s1", "--as", FINDER, "--input", _write(cv, batch), "--json")
    data = json.loads(result.stdout)
    assert [event["event"] for event in data["events"]] == ["find-run", "file", "file"]
    assert [claim["claim"] for claim in data["claims"]] == ["F001", "F002"]
    events = cv.events()
    assert [event["event"] for event in events[1:]] == ["file", "file", "find-run"]
    assert events[-1]["result"] == ["F001", "F002"]
    assert [event["seq"] for event in events] == [1, 2, 3, 4]


def test_a_batch_of_attack_checks_for_two_claims_prints_each_event_and_claim(cv: Converge) -> None:
    cv.ready(claims=2)

    def check(claim: str) -> dict[str, Any]:
        return {"slate": "s1", "source_seq": len(cv.events()), "role": R1, "action": "no-refutation",
                "claim": claim, "batch": 1, "checks": checks(*BATCH_1)}

    result = cv.ok("no-refutation", "s1", "--as", R1, "--input", _write(cv, {"actions": [check("F001"), check("F002")]}))
    lines = result.stdout.splitlines()
    assert lines[0].startswith("NO-REFUTATION seq=") and lines[0].endswith(" F001")
    assert lines[1].startswith("NO-REFUTATION seq=") and lines[1].endswith(" F002")
    assert [line.split()[1] for line in lines[2:4]] == ["claim=F001", "claim=F002"]
    assert [event["event"] for event in cv.events()[-2:]] == ["no-refutation"] * 2


def test_a_refused_batch_names_every_problem_and_writes_nothing(cv: Converge) -> None:
    # A2: one grouped refusal; the slate file stays as it was.
    cv.init()
    first = _file(cv, "first claim")
    first["evidence"] = ""
    first["seq"] = 9
    second = _file(cv, "second claim", "src/b.py:3")
    second["tier"] = "guessed"
    batch = {"actions": [first, second], "extra": 1}
    before = cv.path().read_bytes()
    result = cv.ok("act", "s1", "--as", FINDER, "--input", _write(cv, batch), code=2)
    for label in ("input (1):", "actions[0] (", "actions[1] ("):
        assert label in result.stderr
    assert "unknown key `extra`" in result.stderr
    assert "`seq` is computed" in result.stderr
    assert result.stderr.splitlines()[-1].startswith("next: correct each listed problem and run ")
    assert cv.path().read_bytes() == before


@pytest.mark.parametrize("command", ["act", "no-refutation"])
@pytest.mark.parametrize("key,value", [("assignment_id", "a1"), ("complete", True), ("reply", "done")])
def test_standalone_refuses_the_coordinated_keys(cv: Converge, command: str, key: str, value: Any) -> None:
    # A8
    cv.ready()
    action = {"slate": "s1", "source_seq": len(cv.events()), "role": R1, "action": "no-refutation",
              "claim": "F001", "batch": 1, "checks": checks(*BATCH_1)}
    before = cv.path().read_bytes()
    result = cv.ok(command, "s1", "--as", R1, "--input", _write(cv, {"actions": [action], key: value}), code=2)
    assert f"`{key}` belongs to coordinated act only" in result.stderr
    assert cv.path().read_bytes() == before


@pytest.mark.parametrize("command", ["act", "no-refutation"])
def test_standalone_refuses_the_one_object_form(cv: Converge, command: str) -> None:
    # A9
    cv.ready()
    value = {"slate": "s1", "source_seq": len(cv.events()), "role": R1, "action": "no-refutation",
             "claim": "F001", "batch": 1, "checks": checks(*BATCH_1)}
    before = cv.path().read_bytes()
    result = cv.ok(command, "s1", "--as", R1, "--input", _write(cv, value), code=2)
    assert "`actions` must be a list of action inputs" in result.stderr
    assert "The one-object form is removed" in result.stderr
    assert cv.path().read_bytes() == before


def test_no_refutation_accepts_only_no_refutation_items(cv: Converge) -> None:
    cv.init()
    result = cv.ok("no-refutation", "s1", "--as", FINDER, "--input", _write(cv, {"actions": [_file(cv, "c")]}), code=2)
    assert "actions[0] (1):" in result.stderr
    assert "no-refutation accepts only action no-refutation" in result.stderr
    assert len(ledger.read(cv.path(), "s1").events) == 1


@pytest.mark.parametrize("complete, refused", [(False, True), (True, False)])
def test_coordinated_empty_batch_needs_complete_true(complete: bool, refused: bool) -> None:
    from converge import act_batch

    _, problems = act_batch.parse({"assignment_id": "a1", "actions": [], "complete": complete}, coordinated=True)
    assert bool(problems) is refused
    assert not refused or "needs complete true" in problems[0][1]
