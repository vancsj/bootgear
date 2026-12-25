"""The gap hunter seat: ownership of the gap hunt, role refusals and the claim path."""
from __future__ import annotations

import json
from typing import Any

import pytest
from converge import assignments, correction, ledger
from converge import work as work_model
from test_plan_discovery import _call, _request

from conftest import (
    BATCH_1,
    CUTTER,
    DISABLED,
    FINDER,
    GAP,
    HOST,
    MAIN,
    R1,
    R2,
    Converge,
)

ONE_BATCH = {"angles": {"disable": DISABLED}}


def _open(cv: Converge, *extra: str, **steps: Any) -> None:
    """A slate on default settings, except `steps`, with its find coverage complete."""
    cv.init("s1", "correctness,security", MAIN, *extra,
            config={**ONE_BATCH, **({"steps": steps} if steps else {})})
    cv.cover()


def _work(cv: Converge, actor: str, role: str | None = None) -> dict[str, Any]:
    return work_model.package(ledger.read(cv.path(), "s1"), actor, HOST, requested=role)


def _actions(cv: Converge, actor: str) -> list[str]:
    return [row["input"]["action"] for row in _work(cv, actor, actor)["actions"]]


def _gap_claim(cv: Converge, claim: str = "the retry path is missing", **kwargs: Any) -> str:
    return cv.file(agent=GAP, origin="gap-hunt", claim=claim, **kwargs)


def test_full_depth_slate_gives_the_gap_hunt_to_the_gap_hunter_only(cv: Converge) -> None:
    _open(cv)
    slate = ledger.read(cv.path(), "s1")
    assert assignments.workers(slate) == {"finder": "finder", "r1": "r1", "r2": "r2", GAP: GAP}
    assert cv.status()["phase"] == "gap-hunt"
    package = _work(cv, GAP, GAP)
    assert [item["action"] for item in package["items"]] == ["gap-hunt"]
    assert _actions(cv, GAP) == ["file", "gap-hunt-done"]
    assert _work(cv, R2, R2)["actions"] == []
    assert _work(cv, R2, R2)["items"] == []


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
def test_planner_offers_the_gap_hunt_to_the_gap_hunter_only(cv: Converge, host: str) -> None:
    _open(cv)
    result = _call(_request(cv), host)
    assert result.returncode == 0, result.stderr
    assert '"seat": "gap-hunter"' in result.stdout
    assert '"seat": "r2"' not in result.stdout


def test_only_the_gap_hunter_files_gap_hunt_claims_and_ends_the_hunt(cv: Converge) -> None:
    _open(cv)
    before = cv.path().read_bytes()
    for agent in (R2, R1, FINDER):
        refusal = cv.file(agent=agent, origin="gap-hunt", code=2)
        assert "only gap-hunter files gap-hunt claims" in refusal
        assert "only gap-hunter owns the gap hunt" in cv.refused("gap-hunt-done", "s1", "--as", agent)
    assert cv.path().read_bytes() == before
    _gap_claim(cv)
    cv.ok("gap-hunt-done", "s1", "--as", GAP)
    assert cv.status()["phase"] == "escalate"


def test_the_gap_hunter_never_judges(cv: Converge) -> None:
    _open(cv, escalate=False, cut="before")
    cid = cv.file(agent=FINDER)
    cv.ok("gap-hunt-done", "s1", "--as", GAP)
    before = cv.path().read_bytes()
    refused = "gap-hunter files gap-hunt claims and answers attacks on them; it never writes"
    assert f"{refused} cut" in cv.cut(cid, 1, GAP, "before", code=2).stderr
    assert cv.path().read_bytes() == before
    cv.rate(cid, "before")
    before = cv.path().read_bytes()
    for outcome in ("no-refutation", "refuted"):
        problems = cv.check(cid, BATCH_1[0], agent=GAP, outcome=outcome)
        assert any(f"{refused} attack" in problem for problem in problems), problems
    problems = cv.append("angle-na", GAP, phase="attack", claim=cid, angle=BATCH_1[0], reason="no")
    assert any(f"{refused} attack" in problem for problem in problems), problems
    assert cv.path().read_bytes() == before
    assert cv.check(cid, BATCH_1[0], outcome="refuted") == []
    for angle in BATCH_1[1:]:
        assert cv.check(cid, angle) == []
    cv.fresh_eye(cid)
    assert cv.append("reply", FINDER, claim=cid, batch=1, stance="rebut", evidence="seen",
                     evidence_sha256=ledger.evidence_hash("seen")) == []
    problems = cv.append("verdict", GAP, claim=cid, batch=1, verdict="accept-reply")
    assert any(f"{refused} verdict" in problem for problem in problems), problems


@pytest.mark.parametrize("refuters", [1, 2])
def test_a_gap_hunt_claim_takes_the_finder_claim_path_within_the_agent_cap(
        cv: Converge, refuters: int) -> None:
    _open(cv, "--refuters", str(refuters))
    gap = _gap_claim(cv)
    cv.ok("gap-hunt-done", "s1", "--as", GAP)
    cv.ok("escalate", "s1", "--as", GAP, "--claim", gap)
    cv.cut(gap, 1, CUTTER, "before", "data-loss")
    assert "only F001's finder gap-hunter may accept" in cv.accept(
        gap, 1, FINDER, "before", code=2).stderr
    cv.accept(gap, 1, GAP, "before")
    fresh_eye = R2 if refuters == 2 else R1
    for angle in BATCH_1:
        assert cv.check(gap, angle) == []
    if refuters == 2:
        assert any(f"attacked by r2, not r1 ({R1})" in problem
                   for problem in cv.check(gap, "retry timing", batch="fresh-eye"))
    cv.fresh_eye(gap, agent=fresh_eye)
    cv.cut(gap, 1, CUTTER, "after")
    cv.accept(gap, 1, GAP, "after")
    cv.ok("cutoff", "s1")
    status = cv.status()
    assert status["phase"] == "done"
    assert set(status["agents"]) == {MAIN, FINDER, GAP, R1, CUTTER, fresh_eye}
    assert status["agent_cap"] == 6
    assert "GATE ok s1" in cv("gate", "s1", "--dir", str(cv.dir)).stdout


def test_a_zero_claim_gap_hunt_passes_the_gate(cv: Converge) -> None:
    _open(cv)
    cv.ok("gap-hunt-done", "s1", "--as", GAP)
    cv.ok("cutoff", "s1")
    assert "GATE ok s1" in cv("gate", "s1", "--dir", str(cv.dir)).stdout


def test_one_refuter_slate_runs_the_gap_hunt(cv: Converge) -> None:
    _open(cv, "--refuters", "1", gap_hunt=True)
    assert cv.status()["phase"] == "gap-hunt"
    assert _actions(cv, GAP) == ["file", "gap-hunt-done"]


@pytest.mark.parametrize(("flags", "key"), [((), False), (("--no-gap-hunt",), True)])
def test_the_config_key_or_the_switch_removes_the_gap_hunt(
        cv: Converge, flags: tuple[str, ...], key: bool) -> None:
    _open(cv, *flags, gap_hunt=key, escalate=False)
    cid = cv.file(agent=FINDER)
    slate = ledger.read(cv.path(), "s1")
    assert GAP not in assignments.workers(slate)
    assert slate.config["steps"]["gap_hunt"] is False
    status = cv.status()
    assert status["phase"] != "gap-hunt"
    assert status["agent_cap"] == 5
    assert "this slate has no gap hunt" in cv.file(agent=GAP, origin="gap-hunt", code=2)
    assert "--no-gap-hunt" in correction.recovery(slate)["command"].split()
    assert cid == "F001"


def test_correction_command_keeps_the_gap_hunt_when_the_source_has_one(cv: Converge) -> None:
    _open(cv)
    command = correction.recovery(ledger.read(cv.path(), "s1"))["command"]
    assert "--no-gap-hunt" not in command.split()


RULES = ("a finding is only a defect in behavior, interface, security or data",
         "at most 3 claims about missing tests, with lens tests",
         "file nothing about style, wording or preference",
         "do not repeat a claim in `filed`")


def _private_slate(cv: Converge) -> None:
    """One claim of the finder, whose evidence and trigger the gap hunter must not get."""
    cv.init("s1", "correctness,security", MAIN, config=ONE_BATCH)
    cv.file(agent=FINDER, claim="None crashes the parser", evidence="private-evidence", loc="src/a.py:7")
    cv.cover()


def test_gap_hunt_item_carries_the_rule_and_only_the_filed_claim_fields(cv: Converge) -> None:
    _private_slate(cv)
    package = _work(cv, GAP, GAP)
    [item] = package["items"]
    assert set(item) == {"action", "rule", "filed"}
    assert item["filed"] == [{"id": "F001", "lens": "correctness", "loc": "src/a.py:7",
                              "claim": "None crashes the parser"}]
    for text in RULES:
        assert text in item["rule"]
    everything = json.dumps(package)
    assert "private-evidence" not in everything
    assert "caller passes None" not in everything


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
def test_planned_gap_hunt_work_holds_no_evidence_of_another_seat(cv: Converge, host: str) -> None:
    _private_slate(cv)
    request = _request(cv)
    request.update(discover=False, seat=GAP, role=GAP)
    result = _call(request, host)
    assert result.returncode == 0, result.stderr
    [item] = json.loads(result.stdout)["work"]["items"]
    assert [row["claim"] for row in item["filed"]] == ["None crashes the parser"]
    assert "private-evidence" not in result.stdout
    assert "caller passes None" not in result.stdout


def test_a_fourth_gap_hunt_claim_about_tests_is_refused(cv: Converge) -> None:
    _open(cv)
    for n in range(3):
        _gap_claim(cv, f"missing test {n}", lens="tests", angle="a label")
    before = cv.path().read_bytes()
    refusal = _gap_claim(cv, "missing test 3", lens="tests", angle="a label", code=2)
    assert "file: the gap hunt takes at most 3 claims with lens tests; 3 are filed" in refusal
    assert cv.path().read_bytes() == before
    assert _gap_claim(cv, "a lost write") == "F004"
    assert "at most 3 claims with lens tests" in " ".join(cv("file", "--help").stdout.split())


def test_the_test_cap_counts_gap_hunt_claims_only(cv: Converge) -> None:
    cv.init("s1", "tests", MAIN, config=ONE_BATCH)
    for n in range(3):
        cv.file(lens="tests", claim=f"lens claim {n}")
    cv.cover(lenses=("tests",))
    assert _gap_claim(cv, "a missing test", lens="tests", angle="a label") == "F004"


def test_a_slate_without_the_seat_model_is_refused_without_a_write(cv: Converge) -> None:
    cv.init()
    event = cv.events()[0]
    del event["seat_model"]
    cv.path().write_text(json.dumps(event) + "\n")
    before = cv.path().read_bytes()
    for command, args in (("status", ()), ("angle-na", ("--as", FINDER, "--phase", "find", "--angle",
                                                        "broken-caller", "--lens", "security", "--reason", "r"))):
        refusal = cv.refused(command, "s1", *args)
        assert "slate 's1' was opened by an older converge version" in refusal
        assert "init a fresh slate" in refusal
    assert cv.path().read_bytes() == before


def test_the_gap_hunter_files_no_lens_claim(cv: Converge) -> None:
    _open(cv)
    before = cv.path().read_bytes()
    assert "file: gap-hunter files only gap-hunt claims" in cv.file(agent=GAP, code=2)
    assert cv.path().read_bytes() == before


def test_a_claim_mode_gap_hunt_rule_names_only_the_claims_lens(cv: Converge) -> None:
    cv.init("s1", "", MAIN, "--mode", "claim", config=ONE_BATCH)
    cv.ok("angle-na", "s1", "--as", FINDER, "--phase", "find", "--angle", "load-bearing-assertions",
          "--lens", "claims", "--reason", "no assertion here")
    [item] = _work(cv, GAP, GAP)["items"]
    assert "about missing tests, with lens claims" in item["rule"]
    assert "lens tests" not in item["rule"]
