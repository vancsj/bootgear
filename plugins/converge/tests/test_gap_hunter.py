"""The gap hunter seat: ownership of the gap hunt, role refusals and the claim path."""
from __future__ import annotations

from typing import Any

import pytest
from converge import assignments, correction, ledger
from converge import work as work_model
from test_plan_discovery import _call, _request

from conftest import BATCH_1, CUTTER, DISABLED, FINDER, GAP, HOST, MAIN, R1, R2, Converge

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
