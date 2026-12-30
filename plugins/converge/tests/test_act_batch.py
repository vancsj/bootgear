"""Standalone `act` and `no-refutation` take one batch object and write all of it or nothing."""
from __future__ import annotations

import json
import shlex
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
            "lens": "correctness", "angle": "broken-caller", "origin": "lens", "loc": loc,
            "claim": claim, "trigger": "caller passes None", "evidence": FILE_EVIDENCE, "tier": "traced"}


def _find_run(cv: Converge, result: list[str]) -> dict[str, Any]:
    return {"slate": "s1", "source_seq": len(cv.events()), "role": FINDER, "action": "find-run",
            "lens": "correctness", "angle": "broken-caller", "tell": "signature changed",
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


@pytest.mark.parametrize("mode", ["--json", "--prose"])
def test_failed_requirement_can_link_a_claim_later_in_the_same_batch(cv: Converge, mode: str) -> None:
    cv.init("s1", "correctness", "orch", "--request", "Keep the input. Keep the output.")
    review = {"slate": "s1", "source_seq": len(cv.events()), "role": FINDER, "action": "review-check",
              "requirements": {"quotes": ["Keep the input."], "results": {
                  "C1": {"check": "run input", "result": "input lost", "fail": {"Q1": "actions[1]"}}}}}
    batch = {"actions": [review, _file(cv, "The input is lost.")]}
    before = cv.path().read_bytes()
    bad = json.loads(json.dumps(batch))
    broken = bad["actions"][0]["requirements"]
    broken["quotes"].append("Keep the output.")
    broken["results"]["C1"]["fail"] = {"Q1": "actions[4]", "Q2": "actions[5]"}
    refused = cv.ok("act", "s1", "--as", FINDER, "--input", _write(cv, bad), code=2)
    assert "actions[4]" in refused.stderr and "actions[5]" in refused.stderr
    assert cv.path().read_bytes() == before
    result = cv.ok("act", "s1", "--as", FINDER, "--input", _write(cv, batch), mode)
    if mode == "--json":
        assert json.loads(result.stdout)["events"][0]["requirements"]["results"] == 1
    else:
        assert "results=1" in result.stdout
    assert "Keep the input." not in result.stdout
    assert cv.events()[-1]["requirements"]["results"]["C1"]["fail"] == {"Q1": "F001"}


def test_large_requirement_read_can_be_reassembled_without_writes(cv: Converge) -> None:
    request = "Retain résumé. " * 800
    cv.init("s1", "correctness", "orch", "--request", request)
    before = cv.path().read_bytes()
    args = ("review-check", "s1", "--as", FINDER, "--show", "--json")
    first = json.loads(cv.ok(*args, "--offset", "0").stdout)
    assert first["next_offset"] and len(first["text"]) < len(request)
    text, page = first["text"], first
    while page["next_offset"] is not None:
        page = json.loads(cv.ok(*args, "--offset", str(page["next_offset"])).stdout)
        assert page["source_seq"] == first["source_seq"]
        text += page["text"]
    assert json.loads(text) == json.loads(cv.ok(*args).stdout)["requirements"]
    body = {"requirements": {"quotes": ["Retain résumé."]}}
    cv.ok("review-check", "s1", "--as", FINDER, "--offset", "0", "--input", _write(cv, body), code=2)
    assert cv.path().read_bytes() == before
    cv.file()
    assert json.loads(cv.ok(*args, "--offset", "0").stdout)["source_seq"] == first["source_seq"]
    cv.ok("review-check", "s1", "--as", FINDER, "--input", _write(cv, body))
    assert json.loads(cv.ok(*args, "--offset", "0").stdout)["source_seq"] != first["source_seq"]


@pytest.mark.parametrize("actor", ["orch", "finder", "gap-hunter", "r1", "r2", "cutter"])
def test_requirement_reader_preserves_role_privacy_and_writes_nothing(cv: Converge, actor: str) -> None:
    # R004, R006: explicit reads expose the raw request and only the reader's own checks.
    request = "Keep the input. Keep the output."
    cv.init("s1", "correctness", "orch", "--request", request)
    body = {"requirements": {"complete": True, "quotes": ["Keep the input.", "Keep the output."],
                             "results": {"C1": {"check": "private-probe", "result": "private-result", "pass": ["Q1", "Q2"]}}}}
    result = cv.ok("review-check", "s1", "--as", "finder", "--input", _write(cv, body), "--json")
    receipt = json.loads(result.stdout)["requirements"]
    assert receipt["passed"] == 2 and "results" not in receipt
    assert "review-check" in receipt["read"] and "--show" in receipt["read"]
    command = shlex.split(receipt["read"])
    read = cv(*command[command.index("review-check"):], "--json")
    group = json.loads(read.stdout)["requirements"]["results"]["C1"]
    assert group["result"] == "private-result" and group["pass"] == ["Q1", "Q2"]
    assert group["reader"] == "finder" and group["checked_pass"] == 1
    before = cv.path().read_bytes()
    for mode in ("--json", "--prose"):
        result = cv.ok("review-check", "s1", "--as", actor, "--show", mode)
        assert request in result.stdout
        if mode == "--json":
            coverage = json.loads(result.stdout)["requirements"]
            assert coverage["quotes"] == body["requirements"]["quotes"]
            assert coverage["results"] == ({"C1": group} if actor in {"orch", "finder"} else {})
        else:
            assert "private-result" not in result.stdout and "private-probe" not in result.stdout
            assert ("C1" in result.stdout) == (actor in {"orch", "finder"})
    cv.ok("review-check", "s1", "--as", actor, "--show", "--input", _write(cv, body), code=2)
    cv.ok("review-check", "s1", "--show", code=2)
    assert cv.path().read_bytes() == before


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


def test_grouped_fixed_exclusions_keep_individual_checks_and_refusal_atomicity(cv: Converge) -> None:
    cv.ready()
    check = {"slate": "s1", "source_seq": len(cv.events()), "role": R1,
             "action": "no-refutation", "claim": "F001", "batch": 1,
             "checks": checks(BATCH_1[0])}
    excluded = {"slate": "s1", "source_seq": len(cv.events()), "role": R1,
                "action": "angle-na", "phase": "attack", "claim": "F001",
                "angles": list(BATCH_1[1:]), "reason": "The source has no clock or external input."}
    before = cv.path().read_bytes()
    bad = {**excluded, "angles": [*BATCH_1[1:], BATCH_1[1], "missing-angle"]}
    result = cv.ok("act", "s1", "--as", R1, "--input", _write(cv, {"actions": [check, bad]}), code=2)
    assert "missing-angle" in result.stderr and BATCH_1[1] in result.stderr
    assert cv.path().read_bytes() == before
    cv.ok("act", "s1", "--as", R1, "--input", _write(cv, {"actions": [check, excluded]}))
    claim = ledger.read(cv.path(), "s1").claims["F001"]
    assert claim.used_angles == {BATCH_1[0]}
    assert set(claim.na_reasons) == set(BATCH_1[1:])


def test_fixed_exclusions_cannot_close_a_claim_without_a_source_check(cv: Converge) -> None:
    cv.ready()
    for angle in BATCH_1[:-1]:
        cv.ok("angle-na", "s1", "--as", R1, "--phase", "attack", "--claim", "F001",
              "--angle", angle, "--reason", "No matching source path.")
    before = cv.path().read_bytes()
    result = cv.ok("angle-na", "s1", "--as", R1, "--phase", "attack", "--claim", "F001",
                   "--angle", BATCH_1[-1], "--reason", "No matching source path.", code=2)
    assert "evidence" in result.stderr
    assert cv.path().read_bytes() == before
