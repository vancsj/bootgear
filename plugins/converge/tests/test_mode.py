"""Slate modes: what a slate converges on, set at init (finding, claim, both)."""
from __future__ import annotations

import json
from typing import Any

import pytest
from converge import ledger, model, protocol
from converge import work as work_model
from events_test_support import _reply, _verdict

from conftest import BATCH_1, DISABLED, FINDER, GAP, HOST, MAIN, Converge

CLAIM_ANGLE = "load-bearing-assertions"


def _init_refused(cv: Converge, *args: str) -> str:
    return cv.refused("init", "s1", "--as", MAIN, "--angles", str(cv.angles),
                      "--project-root", str(cv.project), *args)


# -- init: --mode and the lens rule ---------------------------------------------------


@pytest.mark.parametrize(("mode", "lenses", "expected"), [
    pytest.param(None, "correctness,security", ["correctness", "security"], id="default-finding"),
    pytest.param("claim", "", ["claims"], id="assertions-only"),
    pytest.param("both", "correctness,security", ["correctness", "security", "claims"], id="mixed-mode"),
])
def test_mode_claim_takes_only_the_claims_lens(cv: Converge, mode: str | None, lenses: str, expected: list[str]) -> None:
    cv.init("s1", lenses, MAIN, *(("--mode", mode) if mode else ()))
    init = cv.events()[0]
    assert init["mode"] == (mode or "finding")
    assert ledger.read(cv.path(), "s1").mode == (mode or "finding")
    assert init["lenses"] == expected
    rows = [row for row in init["angles"] if row["id"] == CLAIM_ANGLE]
    if mode:
        assert len(rows) == 1 and (rows[0]["tag"], rows[0]["lens"]) == ("find", "claims")
    else:
        assert rows == []


@pytest.mark.parametrize(("options", "identifiers"), [
    pytest.param(("--mode", "claim", "--lenses", "x"), ("mode claim", "--lenses"), id="claim-rejects-lenses"),
    pytest.param(("--mode", "finding", "--lenses", "correctness,claims"), ("`claims`", "reserved"), id="reserved-lens"),
    pytest.param(("--mode", "finding"), ("mode finding", "--lenses"), id="finding-needs-lens"),
    pytest.param(("--mode", "both"), ("mode both", "--lenses"), id="both-needs-lens"),
    pytest.param(("--mode", "both", "--lenses", "claims"), ("`claims`", "reserved", "mode both", "--lenses"), id="grouped-mode-errors"),
    pytest.param(("--mode", "full", "--lenses", "correctness"), ("finding", "claim", "both"), id="unknown-mode"),
])
def test_invalid_mode_lenses_are_refused_without_writing(cv: Converge, options: tuple[str, ...], identifiers: tuple[str, ...]) -> None:
    err = _init_refused(cv, *options)
    assert all(identifier in err for identifier in identifiers)
    assert not cv.path().exists()


# -- the init event on replay ---------------------------------------------------------


# -- helpers --------------------------------------------------------------------------


def _open(cv: Converge, mode: str = "claim", lenses: str = "", cut: str = "none",
          escalate: bool = False, gap_hunt: bool = False, config: dict[str, Any] | None = None,
          refuters: int = 2) -> None:
    """Init a slate of `mode` whose attack table is one batch."""
    task: dict[str, Any] = {"steps": {"cut": cut, "gap_hunt": gap_hunt, "escalate": escalate},
                            "angles": {"disable": DISABLED}, **(config or {})}
    cv.init("s1", lenses, MAIN, "--mode", mode, "--refuters", str(refuters), config=task)


def _cover(cv: Converge, *lenses: str) -> None:
    """Close find coverage: each find angle of each lens is recorded not applicable."""
    for lens in lenses:
        angles = (CLAIM_ANGLE,) if lens == model.CLAIM_LENS else ("broken-caller", "broken-write")
        for angle in angles:
            cv.ok("angle-na", "s1", "--as", FINDER, "--phase", "find", "--angle", angle,
                  "--lens", lens, "--reason", "nothing to find")


def _assert(cv: Converge, claim: str = "the doc says x holds", **extra: Any) -> str:
    return cv.file(lens=model.CLAIM_LENS, angle=CLAIM_ANGLE, claim=claim, **extra)


# -- find angles ----------------------------------------------------------------------


def test_claims_lens_has_only_its_own_find_angle_in_coverage(cv: Converge) -> None:
    _open(cv, "both", "correctness")
    out = cv.ok("coverage", "s1").stdout
    assert f"LENS claims ran=- na=- missing={CLAIM_ANGLE}" in out
    assert "LENS correctness ran=- na=- missing=broken-caller,broken-write" in out
    assert CLAIM_ANGLE not in next(line for line in out.splitlines()
                                   if line.startswith("LENS correctness"))


def test_claims_lens_takes_no_lens_less_find_angle(cv: Converge) -> None:
    _open(cv, "both", "correctness,security")
    err = cv.file(lens="claims", angle="broken-caller", code=2)
    assert all(part in err for part in ("'broken-caller'", 'has no lens', 'claims'))
    for command in ("find-run", "angle-na"):
        args = ("--as", FINDER, "--lens", "claims", "--angle", "broken-caller")
        extra = (("--tell", "t", "--searches", "s", "--positive-control", "p", "--result", "none")
                 if command == "find-run" else ("--phase", "find", "--reason", "r"))
        assert all(part in cv.refused(command, "s1", *args, *extra) for part in ('lens claims', 'only angles'))
    assert len(cv.events()) == 1

    assert "belongs to lens 'claims'" in cv.file(lens="correctness", angle=CLAIM_ANGLE, code=2)


# -- file rules by mode ---------------------------------------------------------------


@pytest.mark.parametrize(("mode", "origin"), [
    pytest.param("finding", "lens", id="assertion-in-finding-mode"),
    pytest.param("claim", "lens", id="finding-in-claim-mode"),
    pytest.param("claim", "gap-hunt", id="gap-finding-in-claim-mode"),
])
def test_file_with_another_lens_is_refused_in_claim_mode(cv: Converge, mode: str, origin: str) -> None:
    gap = origin == "gap-hunt"
    _open(cv, mode, "correctness" if mode == "finding" else "", gap_hunt=gap)
    if gap:
        _cover(cv, "claims")
    before = cv.path().read_bytes()
    if mode == "finding":
        err = _assert(cv, code=2)
        assert "lens claims" in err and "mode is finding" in err
    else:
        err = cv.file(agent=GAP if gap else FINDER, origin=origin, lens="correctness",
                      angle="a label" if gap else "broken-caller", code=2)
        assert "mode claim" in err and "'correctness'" in err
    assert cv.path().read_bytes() == before
    if gap:
        assert cv.file(agent=GAP, origin="gap-hunt", lens="claims", angle="a label") == "F001"


def test_both_mode_files_findings_and_assertions(cv: Converge) -> None:
    _open(cv, "both", "correctness")
    assert cv.file(lens="correctness") == "F001"
    assert _assert(cv) == "F002"
    claims = {c.id: c.is_assertion for c in ledger.read(cv.path(), "s1").claims.values()}
    assert claims == {"F001": False, "F002": True}


def test_caps_claims_limits_assertions_with_gap_hunt_ones_included(cv: Converge) -> None:
    _open(cv, "both", "correctness", gap_hunt=True, config={"caps": {"claims": 2}})
    assert cv.file(lens="correctness") == "F001"
    assert _assert(cv, "first") == "F002"
    _cover(cv, "correctness", "claims")
    assert cv.file(agent=GAP, origin="gap-hunt", lens="claims", angle="a label",
                   claim="second") == "F003"
    err = cv.file(agent=GAP, origin="gap-hunt", lens="claims", angle="another label",
                  claim="third", code=2)
    assert all(part in err for part in ('caps.claims', '2', 'assertions'))
    assert cv.file(agent=GAP, origin="gap-hunt", lens="correctness", angle="a label",
                   claim="a finding") == "F004"


# -- assertions: cut, attack, results, convergence ------------------------------------


def _attacked(cv: Converge, cid: str = "F001", refuted: tuple[str, ...] = ()) -> None:
    cv.batch_1(cid, refuted=refuted)
    if not refuted:
        cv.fresh_eye(cid)


def _plan(cv: Converge) -> list[tuple[str, str]]:
    return [(row["claim"], row["action"]) for chunk in cv.status()["plan"] for row in chunk]


def _cutoff_rows(cv: Converge) -> dict[str, dict[str, Any]]:
    out = json.loads(cv.ok("cutoff", "s1", "--json").stdout)
    return {row["claim"]: row for row in out["rows"]}


def test_claim_slate_reaches_done_and_passes_gate_with_no_cut(cv: Converge) -> None:
    _open(cv, "claim", cut="both")
    _assert(cv, "kept")
    _assert(cv, "dropped")
    _cover(cv, "claims")
    _attacked(cv)
    _attacked(cv, "F002", refuted=(BATCH_1[0],))
    cv.finish_checks()
    assert cv.append("reply", FINDER, claim="F002", batch=1, stance="withdraw") == []
    cv.ok("cutoff", "s1")
    cv("gate", "s1", "--dir", str(cv.dir))
    assert cv.status()["phase"] == "done"
    assert "cut" not in {event["event"] for event in cv.events()}
    assert _cutoff_rows(cv)["F001"]["result"] == "upheld"

    assert _cutoff_rows(cv)["F002"]["result"] == "refuted"
    assert cv.ok("converged", "s1").stdout.startswith("CONVERGED")


def test_rejected_reply_assertion_is_disputed_and_blocks_converged(cv: Converge) -> None:
    _open(cv, "claim")
    _assert(cv)
    _cover(cv, "claims")
    cv.batch_1("F001", refuted=(BATCH_1[0],))
    cv.finish_checks()
    assert _reply(cv, evidence="first b.py:1") == []
    assert _verdict(cv, "reject-reply", evidence="no b.py:2") == []
    cv.fresh_eye("F001")
    cv.ok("cutoff", "s1")
    row = _cutoff_rows(cv)["F001"]
    assert (row["result"], row["status"], row["cut"]) == ("disputed", "disputed", "no")
    result = cv("converged", "s1", "--dir", str(cv.dir), code=1)
    assert "F001 disputed cut=no" in result.stdout
    assert "disputed claims: F001" in result.stdout
    assert ledger.read(cv.path(), "s1").claims["F001"].state.status == "disputed"


def test_both_mode_findings_keep_both_cuts_and_assertions_take_none(cv: Converge) -> None:
    _open(cv, "both", "correctness", cut="both", escalate=True)
    cv.file(lens="correctness")
    _assert(cv)
    cv.file(lens="correctness", claim="a minor finding")
    _cover(cv, "correctness", "claims")
    before = cv.path().read_bytes()
    err = cv.refused("escalate", "s1", "--as", FINDER, "--claim", "F002", "--wider", "w", "--evidence", "e")
    assert "F002 is an assertion; it takes no widening" in err
    assert cv.path().read_bytes() == before
    package = work_model.package(ledger.read(cv.path(), "s1"), FINDER, HOST)
    escalates = [row["input"] for row in package["actions"] if row["input"]["action"] == "escalate"]
    assert any("wider" in value for value in escalates if value["claim"] == "F001")
    assert not any("wider" in value for value in escalates if value["claim"] == "F002")
    for cid in ("F001", "F002", "F003"):
        cv.ok("escalate", "s1", "--as", FINDER, "--claim", cid)
    assert _plan(cv) == [("F001", "cut-before"), ("F003", "cut-before")]
    assert "assertions take no cut" in cv.cut("F002", 1, when="before", code=2).stderr
    cv.rate("F001", when="before", impact="wrong-output")
    cv.rate("F003", when="before", impact="cosmetic", reach="unreachable")
    slate = ledger.read(cv.path(), "s1")
    assert protocol.unverified_ids(slate) == {"F003"}
    assert protocol.gate1(slate, slate.claims["F002"], None)[0] is True
    assert _plan(cv) == [("F001", "attack"), ("F002", "attack")]
    _attacked(cv, "F001")
    _attacked(cv, "F002")
    assert _plan(cv) == [("F001", "cut-after")]
    cv.rate("F001", when="after", impact="wrong-output")
    assert cv.status()["phase"] == "cutoff"
    assert {e["claim"] for e in cv.events() if e["event"] == "cut"} == {"F001", "F003"}
    assert "assertions take no cut" in cv.cut("F002", 1, when="after", code=2).stderr
    actions: tuple[tuple[str, dict[str, Any]], ...] = (("accept", {"round": 1}), ("rebut", {"evidence": "e"}))
    for kind, extra in actions:
        problems = cv.append(kind, FINDER, claim="F002", when="after", **extra)
        assert any("F002 is an assertion; assertions take no cut" in p for p in problems)
    results = {r: row["result"] for r, row in _cutoff_rows(cv).items()}
    assert results == {"F001": "finding", "F002": "upheld", "F003": "follow-up"}


def test_assertions_rank_after_rated_claims_by_tier_then_id(cv: Converge) -> None:
    _open(cv, "both", "correctness", cut="after")
    _assert(cv, "inferred one", tier="inferred")
    _assert(cv, "traced two", tier="traced")
    cv.file(lens="correctness", claim="a finding")
    _assert(cv, "traced four", tier="traced")
    _cover(cv, "correctness", "claims")
    for cid in ("F001", "F002", "F003", "F004"):
        _attacked(cv, cid)
    cv.rate("F003", when="after", impact="wrong-output", size="one", reach="normal")
    rows = _cutoff_rows(cv)
    assert [(cid, row["rank"]) for cid, row in rows.items()] == [
        ("F003", 1), ("F002", 2), ("F004", 3), ("F001", 4)]


# -- counts, cutoff rows and render ---------------------------------------------------


def _mixed_slate(cv: Converge) -> None:
    """Both mode: F001 a killed finding, F002 a refuted assertion, F003 an upheld one, F004 a
    disputed one."""
    _open(cv, "both", "correctness")
    cv.file(lens="correctness", claim="finding text")
    for text in ("refuted text", "upheld text", "disputed text"):
        _assert(cv, text)
    _cover(cv, "correctness", "claims")
    for cid in ("F001", "F002", "F004"):
        cv.batch_1(cid, refuted=(BATCH_1[0],))
    for cid in ("F001", "F002"):
        cv.finish_checks()
        assert cv.append("reply", FINDER, claim=cid, batch=1, stance="withdraw") == []
    _attacked(cv, "F003")
    cv.finish_checks()
    assert _reply(cv, "F004", evidence="first b.py:1") == []
    assert _verdict(cv, "reject-reply", "F004", evidence="no b.py:2") == []
    cv.fresh_eye("F004")


@pytest.mark.parametrize("mode", [pytest.param("finding", id="finding-fields"), pytest.param("claim", id="claim-fields"), pytest.param("both", id="mixed-counts")])
def test_counts_name_assertion_results_and_killed_counts_findings_only(cv: Converge, mode: str) -> None:
    if mode == "finding":
        cv.ready(cut="after")
        cv.no_refutation()
        cv.rate()
        out = cv.ok("cutoff", "s1").stdout
        assert out.splitlines()[0].endswith("fix-now=0 fixed=0 findings=1 follow-up=0 killed=0")
        text = cv.ok("render", "s1", "--full").stdout
        assert "## Claims" not in text and "upheld" not in text
        assert " mode=" not in cv.ok("status", "s1").stdout
        return
    if mode == "claim":
        _open(cv, "claim")
        assert cv.status()["mode"] == "claim"
        return
    _mixed_slate(cv)
    out = cv.ok("cutoff", "s1").stdout
    assert out.splitlines()[0].endswith(
        "fix-now=0 fixed=0 findings=0 follow-up=0 killed=1 upheld=1 refuted=1 disputed=1")
    rows = _cutoff_rows(cv)
    assert {cid: row["result"] for cid, row in rows.items()} == {
        "F001": "killed", "F002": "refuted", "F003": "upheld", "F004": "disputed"}


def test_render_lists_claims_with_results_and_killed_findings_only(cv: Converge) -> None:
    _mixed_slate(cv)
    text = cv.ok("render", "s1", "--full").stdout
    assert " upheld=1 refuted=1 disputed=1 converged=no" in text
    claims = text.split("## Claims")[1].split("## Killed")[0]
    assert ("- **F002** refuted by r1 (cited-but-unread, batch 1) — refuted text — "
            "evidence: read a.py:10") in claims
    assert "- **F003** upheld — upheld text" in claims
    assert "- **F004** disputed — disputed text" in claims
    assert "F001" not in claims
    killed = text.split("## Killed")[1].split("## Attack checks")[0]
    assert "- **F001** killed by r1" in killed and "F002" not in killed
    patches = text.split("## Artifact patches")[1].split("## Findings")[0]
    assert "F001" in patches and not any(cid in patches for cid in ("F002", "F003", "F004"))


# -- role work ------------------------------------------------------------------------
