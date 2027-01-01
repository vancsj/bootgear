"""Grouped no-refutation checks retain evidence and use the normal role and batch gates."""
from __future__ import annotations

import json
from typing import Any

import pytest
from converge import ledger, protocol
from test_fresh_eye_guidance import _offer
from test_plan_discovery import _call, _request

from conftest import BATCH_1, CUTTER, FINDER, HOST, R1, R2, Converge


def checks(*angles: str) -> list[dict[str, str]]:
    return [{"angle": angle, "tell": f"tell for {angle}", "evidence": f"a.py:10 {angle}",
             "searches": f"rg {angle}", "positive_control": f"found {angle}"}
            for angle in angles]


def no_refutation(cv: Converge, *angles: str, agent: str = R1, batch: int | str = 1,
          **extra: Any) -> list[str]:
    return cv.append("no-refutation", agent, claim="F001", batch=batch, checks=checks(*angles), **extra)


def test_group_replays_each_check_with_its_evidence(cv: Converge) -> None:
    # This event must work before role work can generate it.
    cv.ready()
    before = len(cv.events())
    value = {"slate": "s1", "source_seq": before, "role": R1, "action": "no-refutation",
             "claim": "F001", "batch": 1, "checks": checks(*BATCH_1)}
    path = cv.root / "group.json"
    path.write_text(json.dumps({"actions": [value]}))
    response = json.loads(cv.ok("no-refutation", "s1", "--as", R1, "--input", str(path), "--json").stdout)
    assert response["events"][0]["event"] == "no-refutation"
    assert response["events"][0]["checks"] == checks(*BATCH_1)
    events = cv.events()
    assert len(events) == before + 1
    assert events[-1]["event"] == "no-refutation"
    assert events[-1]["checks"] == checks(*BATCH_1)
    claim = ledger.read(cv.path(), "s1").claims["F001"]
    assert claim.used_angles == set(BATCH_1)
    assert [row["angle"] for row in claim.state.attacks[1]] == list(BATCH_1)
    for row, check in zip(claim.state.attacks[1], checks(*BATCH_1), strict=True):
        assert all(row[key] == value for key, value in check.items())
        assert row["outcome"] == "no-refutation"
        assert row["seq"] == events[-1]["seq"]
    assert protocol.next_batch(ledger.read(cv.path(), "s1"), claim) == "fresh-eye"

    report = cv.ok("render", "s1", "--full").stdout
    for row in checks(*BATCH_1):
        assert row["angle"] in report and row["evidence"] in report


@pytest.mark.parametrize("command", ["no-refutation", "act"])
def test_invalid_checks_report_all_problems_and_append_nothing(cv: Converge, command: str) -> None:
    cv.ready()
    rows = checks(BATCH_1[0], BATCH_1[0], BATCH_1[1])
    rows[0]["evidence"] = ""
    rows[2]["searches"] = ""
    value = {"slate": "s1", "source_seq": len(cv.events()), "role": FINDER,
             "action": "no-refutation", "claim": "F001", "batch": 1, "checks": rows}
    path = cv.root / "invalid-group.json"
    path.write_text(json.dumps({"actions": [value]}))
    before = cv.path().read_bytes()
    result = cv.ok(command, "s1", "--as", FINDER, "--input", str(path), code=2)
    assert "checks[0]" in result.stderr and "evidence" in result.stderr
    assert "duplicate" in result.stderr and BATCH_1[0] in result.stderr
    assert "checks[2]" in result.stderr and "searches" in result.stderr
    assert "may not attack" in result.stderr
    assert cv.path().read_bytes() == before


def test_no_refutation_refuter_cannot_cut_the_claim(cv: Converge) -> None:
    cv.ready(cut="after")
    assert no_refutation(cv, *BATCH_1) == []
    assert no_refutation(cv, "new route", agent=R2, batch="fresh-eye", last=True) == []
    assert "refuters and cutters are disjoint" in cv.cut("F001", 1, R1, code=2).stderr
    assert cv.cut("F001", 1, CUTTER).returncode == 0


def test_refuted_attack_stays_separate_from_no_refutation_group(cv: Converge) -> None:
    cv.ready()
    refuted = checks(BATCH_1[0])[0]
    assert cv.append("attack", R1, claim="F001", batch=1, **refuted) == []
    assert no_refutation(cv, *BATCH_1[1:]) == []
    slate = ledger.read(cv.path(), "s1")
    claim = slate.claims["F001"]
    assert protocol.batch_state(slate, claim, 1) == "awaiting-reply-1"
    first = protocol.first_refuted(claim, 1)
    assert first is not None and first["angle"] == BATCH_1[0]
    assert [event["event"] for event in cv.events()[-2:]] == ["attack", "no-refutation"]
    assert "outcome" not in cv.events()[-2]


def test_fresh_eye_counts_checks_and_closes_only_after_the_final_check(cv: Converge) -> None:
    cv.ready(fresh_eye=5)
    assert no_refutation(cv, *BATCH_1) == []
    assert no_refutation(cv, "route one", "route two", agent=R2, batch="fresh-eye", last=True) == []
    slate = ledger.read(cv.path(), "s1")
    claim = slate.claims["F001"]
    assert protocol.next_batch(slate, claim) is None
    assert len(claim.state.attacks["fresh-eye"]) == 2
    assert "last" not in claim.state.attacks["fresh-eye"][0]
    assert claim.state.attacks["fresh-eye"][-1]["last"] is True


def test_fresh_eye_group_cap_and_old_angle_are_atomic_refusals(cv: Converge) -> None:
    cv.ready()
    assert no_refutation(cv, *BATCH_1) == []
    assert no_refutation(cv, "route one", "route two", agent=R2, batch="fresh-eye") == []
    before = cv.path().read_bytes()
    problems = no_refutation(cv, "route one", "three", "four", "five", "six", agent=R2,
                     batch="fresh-eye")
    assert any("already used" in problem for problem in problems)
    assert any("cap" in problem for problem in problems)
    assert cv.path().read_bytes() == before


def grouped(*angles: str) -> dict[str, Any]:
    return {"angles": list(angles), "tell": "the route applies", "evidence": "a.py:10 keeps the value",
            "searches": "rg value", "positive_control": "found value"}


def group_check(cv: Converge, *rows: dict[str, Any], agent: str = R1, batch: int | str = 1,
                **extra: Any) -> list[str]:
    return cv.append("no-refutation", agent, claim="F001", batch=batch, checks=list(rows), **extra)


def test_one_check_answers_several_angles_and_keeps_one_record(cv: Converge) -> None:
    cv.ready()
    assert group_check(cv, grouped(*BATCH_1)) == []
    slate = ledger.read(cv.path(), "s1")
    claim = slate.claims["F001"]
    assert claim.used_angles == set(BATCH_1)
    assert len(claim.state.attacks[1]) == 1
    assert protocol.used_angles(claim) == list(BATCH_1)
    assert protocol.next_batch(slate, claim) == "fresh-eye"
    report = cv.ok("render", "s1", "--full").stdout
    assert report.count("a.py:10 keeps the value") == 1
    assert all(angle in report for angle in BATCH_1)


@pytest.mark.parametrize("row, message", [
    ({**grouped(BATCH_1[0]), "angle": BATCH_1[1]}, "not both"),
    (grouped(), "non-empty list"),
    (grouped(BATCH_1[0], BATCH_1[0]), "duplicate"),
    (grouped(BATCH_1[0], "no-such-angle"), "no-such-angle"),
])
def test_bad_angle_list_is_an_atomic_refusal(cv: Converge, row: dict[str, Any], message: str) -> None:
    cv.ready()
    before = cv.path().read_bytes()
    problems = group_check(cv, row)
    assert any(message in problem for problem in problems), problems
    assert cv.path().read_bytes() == before


def test_an_angle_cannot_appear_in_two_checks(cv: Converge) -> None:
    cv.ready()
    problems = group_check(cv, grouped(BATCH_1[0], BATCH_1[1]), grouped(BATCH_1[1]))
    assert any("duplicate" in problem and BATCH_1[1] in problem for problem in problems), problems


def test_attack_keeps_one_angle(cv: Converge) -> None:
    cv.ready()
    before = cv.path().read_bytes()
    assert cv.append("attack", R1, claim="F001", batch=1, **grouped(BATCH_1[0]))
    assert cv.path().read_bytes() == before


def test_fresh_eye_cap_counts_angles_not_checks(cv: Converge) -> None:
    cv.ready(fresh_eye=3)
    assert group_check(cv, grouped(*BATCH_1)) == []
    problems = group_check(cv, grouped("one", "two", "three", "four"), agent=R2, batch="fresh-eye")
    assert any("cap" in problem for problem in problems), problems
    assert group_check(cv, grouped("one", "two"), agent=R2, batch="fresh-eye") == []
    problems = group_check(cv, grouped("three", "four"), agent=R2, batch="fresh-eye")
    assert any("cap" in problem for problem in problems), problems
    assert group_check(cv, grouped("three"), agent=R2, batch="fresh-eye") == []
    slate = ledger.read(cv.path(), "s1")
    assert protocol.next_batch(slate, slate.claims["F001"]) is None
    status = cv.status(full=True)
    assert status["by_id"]["F001"]["fresh_eye"] == [row["angle"] for row in status["adhoc_angles"]] == ["one", "two", "three"]


def test_offered_template_has_no_row_per_angle_and_a_missing_angle_is_named(cv: Converge) -> None:
    cv.ready()
    offer = _offer(cv, R1)
    value = next(row["input"] for row in offer["work"]["actions"] if row["input"]["action"] == "no-refutation")
    assert [check["angles"] for check in value["checks"]] == [[]]
    assert "angle" not in value["checks"][0]
    assert offer["work"]["items"][0]["angles"] == list(BATCH_1)
    value.update(slate="s1", role=R1, checks=[grouped(*BATCH_1[:-1])])
    path = cv.root / "missing-angle.json"
    path.write_text(json.dumps({"actions": [value]}))
    request = _request(cv)
    request.update(discover=False, seat=R1, role=R1, complete={"work": offer["work"]})
    cv.ok("act", "s1", "--as", R1, "--input", str(path))
    result = _call(request, HOST)
    assert BATCH_1[-1] in result.stdout + result.stderr
