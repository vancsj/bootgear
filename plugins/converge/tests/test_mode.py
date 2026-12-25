"""Slate modes: what a slate converges on, set at init (finding, claim, both)."""
from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from converge import config as config_mod
from converge import ledger, model, protocol
from converge import work as work_model
from events_test_support import _reply, _verdict

from conftest import BATCH_1, DISABLED, FINDER, GAP, MAIN, Converge

CLAIM_ANGLE = "load-bearing-assertions"


def _init_refused(cv: Converge, *args: str) -> str:
    return cv.refused("init", "s1", "--as", MAIN, "--angles", str(cv.angles),
                      "--project-root", str(cv.project), *args)


def _event(**fields: Any) -> dict[str, Any]:
    event = {"seq": 1, "ts": "2026-10-09T00:00:00Z", "event": "init", "as": MAIN,
             "lenses": ["correctness"], "angles": [], "config": copy.deepcopy(config_mod.DEFAULTS),
             "refuters": 2, "mode": "finding", "seat_model": model.SEAT_MODEL, **fields}
    return {key: value for key, value in event.items() if value is not None}


# -- init: --mode and the lens rule ---------------------------------------------------


def test_default_mode_is_finding_and_adds_no_lens(cv: Converge) -> None:
    cv.init()
    init = cv.events()[0]
    assert init["mode"] == "finding"
    assert init["lenses"] == ["correctness", "security"]
    assert CLAIM_ANGLE not in {row["id"] for row in init["angles"]}
    assert ledger.read(cv.path(), "s1").mode == "finding"


def test_mode_claim_takes_only_the_claims_lens(cv: Converge) -> None:
    cv.init("s1", "", MAIN, "--mode", "claim")
    init = cv.events()[0]
    assert init["mode"] == "claim"
    assert init["lenses"] == [model.CLAIM_LENS] == ["claims"]
    row = next(row for row in init["angles"] if row["id"] == CLAIM_ANGLE)
    assert (row["tag"], row["lens"]) == ("find", "claims")


def test_mode_both_adds_the_claims_lens_to_the_caller_lenses(cv: Converge) -> None:
    cv.init("s1", "correctness,security", MAIN, "--mode", "both")
    init = cv.events()[0]
    assert init["mode"] == "both"
    assert init["lenses"] == ["correctness", "security", "claims"]
    assert CLAIM_ANGLE in {row["id"] for row in init["angles"]}


def test_claim_mode_with_lenses_is_refused_and_writes_nothing(cv: Converge) -> None:
    err = _init_refused(cv, "--mode", "claim", "--lenses", "x")
    assert "mode claim takes no --lenses" in err
    assert not cv.path().exists()


def test_finding_mode_with_the_claims_lens_is_refused_and_writes_nothing(cv: Converge) -> None:
    err = _init_refused(cv, "--mode", "finding", "--lenses", "correctness,claims")
    assert "`claims` is reserved" in err
    assert not cv.path().exists()


@pytest.mark.parametrize("mode", ("finding", "both"))
def test_modes_with_lenses_need_one(cv: Converge, mode: str) -> None:
    err = _init_refused(cv, "--mode", mode)
    assert f"mode {mode} needs at least one lens in --lenses" in err
    assert not cv.path().exists()


def test_init_refusal_groups_every_mode_problem(cv: Converge) -> None:
    err = _init_refused(cv, "--mode", "both", "--lenses", "claims")
    assert "`claims` is reserved" in err
    assert "mode both needs at least one lens in --lenses" in err
    assert not cv.path().exists()


def test_unknown_mode_is_refused(cv: Converge) -> None:
    err = _init_refused(cv, "--mode", "full", "--lenses", "correctness")
    assert "finding" in err and "claim" in err and "both" in err
    assert not cv.path().exists()


def test_init_help_lists_modes_lens_rules_and_one_example(cv: Converge) -> None:
    text = " ".join(cv("init", "--help").stdout.split())
    for term in ("--mode", "finding", "claim", "both", "claims", "no --lenses",
                 "--mode both --lenses"):
        assert term in text, (term, text)


def test_init_prose_names_a_non_finding_mode(cv: Converge) -> None:
    out = cv("init", "s1", "--dir", str(cv.dir), "--as", MAIN, "--mode", "claim",
             "--angles", str(cv.angles), "--project-root", str(cv.project)).stdout
    assert out.startswith("INIT s1 mode=claim lenses=claims ")


# -- the init event on replay ---------------------------------------------------------


def test_init_event_requires_a_known_mode() -> None:
    slate = model.Slate("s1")
    assert ledger.validate_event(slate, _event()) == []
    assert "init: missing required field `mode`" in ledger.validate_event(slate, _event(mode=None))
    problems = ledger.validate_event(slate, _event(mode="full"))
    assert any("`mode` must be one of finding, claim, both; got 'full'" in p for p in problems)


@pytest.mark.parametrize("mode,lenses,fragment", [
    ("finding", ["correctness", "claims"], "mode finding takes no `claims` lens"),
    ("claim", ["correctness"], "mode claim takes only the `claims` lens"),
    ("claim", ["claims", "correctness"], "mode claim takes only the `claims` lens"),
    ("both", ["correctness"], "mode both needs the `claims` lens and another lens"),
    ("both", ["claims"], "mode both needs the `claims` lens and another lens"),
])
def test_init_event_lenses_must_fit_the_mode(mode: str, lenses: list[str], fragment: str) -> None:
    problems = ledger.validate_event(model.Slate("s1"), _event(mode=mode, lenses=lenses))
    assert any(fragment in p for p in problems), problems


def test_init_event_valid_lens_sets_by_mode() -> None:
    slate = model.Slate("s1")
    assert ledger.validate_event(slate, _event(mode="claim", lenses=["claims"])) == []
    assert ledger.validate_event(slate, _event(mode="both", lenses=["correctness", "claims"])) == []


def test_old_init_without_mode_fails_replay(cv: Converge) -> None:
    cv.dir.mkdir()
    cv.path().write_text(json.dumps(_event(mode=None)) + "\n")
    err = cv.refused("status", "s1")
    assert "line 1: init: missing required field `mode`" in err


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


def test_other_lenses_never_get_the_claims_angle(cv: Converge) -> None:
    _open(cv, "both", "correctness,security")
    err = cv.file(lens="correctness", angle=CLAIM_ANGLE, code=2)
    assert f"angle '{CLAIM_ANGLE}' belongs to lens 'claims', not 'correctness'" in err


def test_claims_lens_takes_no_lens_less_find_angle(cv: Converge) -> None:
    _open(cv, "claim")
    err = cv.file(lens="claims", angle="broken-caller", code=2)
    assert "angle 'broken-caller' has no lens; lens claims uses only angles of lens claims" in err
    for command in ("find-run", "angle-na"):
        args = ("--as", FINDER, "--lens", "claims", "--angle", "broken-caller")
        extra = (("--tell", "t", "--searches", "s", "--positive-control", "p", "--result", "none")
                 if command == "find-run" else ("--phase", "find", "--reason", "r"))
        assert "lens claims uses only angles of lens claims" in cv.refused(command, "s1", *args, *extra)
    assert len(cv.events()) == 1


# -- file rules by mode ---------------------------------------------------------------


def test_file_with_the_claims_lens_is_refused_in_finding_mode(cv: Converge) -> None:
    _open(cv, "finding", "correctness")
    err = _assert(cv, code=2)
    assert "file: lens claims is for assertions; this slate's mode is finding" in err
    assert len(cv.events()) == 1


def test_file_with_another_lens_is_refused_in_claim_mode(cv: Converge) -> None:
    _open(cv, "claim")
    err = cv.file(lens="correctness", angle="broken-caller", code=2)
    assert "file: mode claim takes only lens claims; got 'correctness'" in err
    assert len(cv.events()) == 1


def test_both_mode_files_findings_and_assertions(cv: Converge) -> None:
    _open(cv, "both", "correctness")
    assert cv.file(lens="correctness") == "F001"
    assert _assert(cv) == "F002"
    claims = {c.id: c.is_assertion for c in ledger.read(cv.path(), "s1").claims.values()}
    assert claims == {"F001": False, "F002": True}


def test_gap_hunt_claim_in_claim_mode_must_use_the_claims_lens(cv: Converge) -> None:
    _open(cv, "claim", gap_hunt=True)
    _cover(cv, "claims")
    err = cv.file(agent=GAP, origin="gap-hunt", lens="correctness", angle="a label", code=2)
    assert "file: mode claim takes only lens claims; got 'correctness'" in err
    assert cv.file(agent=GAP, origin="gap-hunt", lens="claims", angle="a label") == "F001"


def test_caps_claims_limits_assertions_with_gap_hunt_ones_included(cv: Converge) -> None:
    _open(cv, "both", "correctness", gap_hunt=True, config={"caps": {"claims": 2}})
    assert cv.file(lens="correctness") == "F001"
    assert _assert(cv, "first") == "F002"
    _cover(cv, "correctness", "claims")
    assert cv.file(agent=GAP, origin="gap-hunt", lens="claims", angle="a label",
                   claim="second") == "F003"
    err = cv.file(agent=GAP, origin="gap-hunt", lens="claims", angle="another label",
                  claim="third", code=2)
    assert "file: caps.claims is 2; 2 assertions are filed" in err
    assert cv.file(agent=GAP, origin="gap-hunt", lens="correctness", angle="a label",
                   claim="a finding") == "F004"


def test_caps_claims_default_and_validation(cv: Converge) -> None:
    assert config_mod.DEFAULTS["caps"]["claims"] == 20
    layer = cv.root / "layer.yaml"
    layer.write_text("caps: {claims: 0}\n")
    err = cv("config", "validate", "--project-root", str(cv.project), "--config", str(layer),
             code=2).stderr
    assert "caps.claims must be a positive integer; got 0" in err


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
    _assert(cv)
    _cover(cv, "claims")
    _attacked(cv)
    cv.ok("cutoff", "s1")
    cv("gate", "s1", "--dir", str(cv.dir))
    assert cv.status()["phase"] == "done"
    assert "cut" not in {event["event"] for event in cv.events()}
    assert _cutoff_rows(cv)["F001"]["result"] == "upheld"


def test_unrefuted_assertion_is_upheld_and_a_withdrawn_one_is_refuted(cv: Converge) -> None:
    _open(cv, "claim")
    _assert(cv, "kept")
    _assert(cv, "dropped")
    _cover(cv, "claims")
    _attacked(cv, "F001")
    _attacked(cv, "F002", refuted=(BATCH_1[0],))
    cv.finish_checks()
    assert cv.append("reply", FINDER, claim="F002", batch=1, stance="withdraw") == []
    cv.ok("cutoff", "s1")
    rows = _cutoff_rows(cv)
    assert (rows["F001"]["result"], rows["F001"]["status"], rows["F001"]["cut"]) == ("upheld", "survived", "no")
    assert (rows["F002"]["result"], rows["F002"]["status"], rows["F002"]["cut"]) == ("refuted", "killed", "no")
    out = cv.ok("cutoff", "s1").stdout
    assert "F001 upheld status=survived" in out and "F002 refuted status=killed" in out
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
    _open(cv, "both", "correctness", cut="both")
    cv.file(lens="correctness")
    _assert(cv)
    _cover(cv, "correctness", "claims")
    assert _plan(cv) == [("F001", "cut-before")]
    err = cv.cut("F002", 1, when="before", code=2).stderr
    assert "cut: F002 is an assertion; assertions take no cut" in err
    cv.rate("F001", when="before", impact="wrong-output", size="one", reach="normal")
    assert _plan(cv) == [("F001", "attack"), ("F002", "attack")]
    _attacked(cv, "F001")
    _attacked(cv, "F002")
    assert _plan(cv) == [("F001", "cut-after")]
    cv.rate("F001", when="after", impact="wrong-output", size="one", reach="normal")
    assert cv.status()["phase"] == "cutoff"
    assert {e["claim"] for e in cv.events() if e["event"] == "cut"} == {"F001"}
    assert cv.cut("F002", 1, when="after", code=2).stderr.count("assertions take no cut") == 1
    extras: list[tuple[str, dict[str, Any]]] = [("accept", {"round": 1}), ("rebut", {"evidence": "e"})]
    for kind, extra in extras:
        problems = cv.append(kind, FINDER, claim="F002", when="after", **extra)
        assert any("F002 is an assertion; assertions take no cut" in p for p in problems), problems
    results = {r: row["result"] for r, row in _cutoff_rows(cv).items()}
    assert results["F002"] == "upheld" and results["F001"] != "upheld"


def test_escalate_refuses_wider_for_an_assertion_and_its_work_offers_none(cv: Converge) -> None:
    _open(cv, "both", "correctness", escalate=True)
    cv.file(lens="correctness")
    _assert(cv)
    _cover(cv, "correctness", "claims")
    problems = cv.append("escalate", FINDER, claim="F002", wider="wider text", evidence="route")
    assert any("escalate: F002 is an assertion; it takes no widening" in p for p in problems), problems
    err = cv.refused("escalate", "s1", "--as", FINDER, "--claim", "F002", "--wider", "w",
                     "--evidence", "e")
    assert "F002 is an assertion; it takes no widening" in err
    package = work_model.package(ledger.read(cv.path(), "s1"), FINDER, "claude")
    escalates = {claim: [row["input"] for row in package["actions"]
                         if row["input"]["action"] == "escalate" and row["input"]["claim"] == claim]
                 for claim in ("F001", "F002")}
    assert any("wider" in value for value in escalates["F001"])
    assert escalates["F002"] and not any("wider" in value for value in escalates["F002"])
    assert cv.append("escalate", FINDER, claim="F002") == []


def test_assertion_is_always_attacked_even_when_gate_one_would_skip_a_finding(cv: Converge) -> None:
    policy = {"cutoff": {"lenses": {"default": {"attack_if": [{"impact": ["security"]}]}}}}
    _open(cv, "both", "correctness", cut="before", config=policy)
    cv.file(lens="correctness")
    _assert(cv)
    _cover(cv, "correctness", "claims")
    cv.rate("F001", when="before", impact="cosmetic", size="one", reach="unreachable")
    slate = ledger.read(cv.path(), "s1")
    assert protocol.unverified_ids(slate) == {"F001"}
    assert protocol.gate1(slate, slate.claims["F002"], None)[0] is True
    assert _plan(cv) == [("F002", "attack")]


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


def test_counts_name_assertion_results_and_killed_counts_findings_only(cv: Converge) -> None:
    _mixed_slate(cv)
    out = cv.ok("cutoff", "s1").stdout
    assert out.splitlines()[0].endswith(
        "fix-now=0 fixed=0 findings=0 follow-up=0 killed=1 upheld=1 refuted=1 disputed=1")
    rows = _cutoff_rows(cv)
    assert {cid: row["result"] for cid, row in rows.items()} == {
        "F001": "killed", "F002": "refuted", "F003": "upheld", "F004": "disputed"}


def test_render_lists_claims_with_results_and_killed_findings_only(cv: Converge) -> None:
    _mixed_slate(cv)
    text = cv.ok("render", "s1").stdout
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


def test_finding_mode_keeps_counts_cutoff_rows_and_render_format(cv: Converge) -> None:
    cv.ready(cut="after", claims=1)
    cv.no_refutation()
    cv.rate()
    out = cv.ok("cutoff", "s1").stdout
    assert out.splitlines()[0].endswith("fix-now=0 fixed=0 findings=1 follow-up=0 killed=0")
    text = cv.ok("render", "s1").stdout
    assert "## Claims" not in text
    assert "findings=1 follow-up=0 killed=0 converged=" in text
    assert "upheld" not in text
    assert " mode=" not in cv.ok("status", "s1").stdout


def test_status_names_a_non_finding_mode(cv: Converge) -> None:
    _open(cv, "claim")
    assert cv.ok("status", "s1").stdout.startswith("SLATE s1 mode=claim lenses=claims ")
    assert cv.status()["mode"] == "claim"


# -- role work ------------------------------------------------------------------------


def test_gap_hunt_work_names_the_mode_and_the_claims_lens(cv: Converge) -> None:
    _open(cv, "claim", gap_hunt=True)
    _cover(cv, "claims")
    package = work_model.package(ledger.read(cv.path(), "s1"), GAP, "claude")
    [item] = [item for item in package["items"] if item["action"] == "gap-hunt"]
    assert "mode is claim" in item["rule"]
    assert "lens claims is for the artifact's own assertions" in item["rule"]
    assert "file every claim with lens claims" in item["rule"]


def test_finding_mode_gap_hunt_work_is_unchanged(cv: Converge) -> None:
    cv.init("s1", "correctness", MAIN, config={"steps": {"gap_hunt": True},
                                                 "angles": {"disable": DISABLED}})
    _cover(cv, "correctness")
    package = work_model.package(ledger.read(cv.path(), "s1"), GAP, "claude")
    [item] = [item for item in package["items"] if item["action"] == "gap-hunt"]
    assert item["rule"] == work_model.GAP_RULE.format(test_lens="tests")


def test_find_work_for_the_claims_lens_names_its_cap(cv: Converge) -> None:
    _open(cv, "both", "correctness")
    package = work_model.package(ledger.read(cv.path(), "s1"), FINDER, "claude")
    files = [row["conditions"] for row in package["actions"] if row["input"]["action"] == "file"
             and row["input"]["lens"] == "claims"]
    assert files and any("caps.claims" in text for text in files[0])
    other = [row["conditions"] for row in package["actions"] if row["input"]["action"] == "file"
             and row["input"]["lens"] == "correctness"]
    assert not any("caps.claims" in text for text in other[0])
