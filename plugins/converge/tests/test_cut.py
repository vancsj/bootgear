"""The cut: cut rounds per `when`, the cut modes of `steps.cut`, unverified claims, and the
per-lens cap map."""
from __future__ import annotations

from typing import Any

import pytest
from converge import ledger, model, protocol
from events_test_support import has_problem

from conftest import BATCH_1, CUTTER, DISABLED, FINDER, Converge

KEPT = {"impact": "wrong-output", "reach": "normal"}   # default attack_if[0], report_if[0]
BELOW = {"impact": "cosmetic", "reach": "normal"}       # no default rule matches


def _slate(cv: Converge) -> model.Slate:
    return ledger.read(cv.path(), "s1")


def _cuts(cv: Converge) -> dict[str, tuple[bool, str]]:
    return protocol.cut_reasons(_slate(cv))


def _status(cv: Converge, cid: str) -> str:
    slate = _slate(cv)
    return protocol.status(slate, slate.claims[cid])


# -- cut rounds --------------------------------------------------------------------


def _round(rnd: int, impact: str = "wrong-output") -> dict[str, Any]:
    return {"round": rnd, "impact": impact, "size": "one", "reach": "normal", "rate": 0,
            "difficulty": "local"}


@pytest.mark.parametrize(("rounds", "pending", "accepted", "state"), [
    ((), 0, 0, "open"),
    (("wrong-output",), 0, 0, "open"),
    (("wrong-output",), 0, 1, "converged"),
    (("wrong-output",), 1, 1, "open"),
    (("wrong-output", "wrong-output"), 1, 0, "converged"),
    (("wrong-output", "security"), 1, 0, "open"),
    (("wrong-output", "wrong-output"), 0, 0, "open"),
    (("wrong-output", "security", "cosmetic"), 2, 0, "capped"),
    (("wrong-output", "security", "security"), 2, 0, "converged"),
])
def test_cut_track_state(rounds: tuple[str, ...], pending: int, accepted: int,
                         state: str) -> None:
    track = protocol.CutTrack({n: _round(n, impact) for n, impact in enumerate(rounds, start=1)},
                              pending, accepted)
    assert protocol.cut_track_state(track, 3) == state


def test_rebut_reopens_a_converged_cut_in_its_phase(cv: Converge) -> None:
    cv.ready(cut="before", claims=2)
    cv.rate("F001", "before", **KEPT)
    assert protocol.cut_track_state(_slate(cv).claims["F001"].state.cuts["before"], 5) == "converged"
    assert cv.append("rebut", FINDER, claim="F001", when="before", evidence="prod shows more",
                     evidence_sha256=ledger.evidence_hash("prod shows more")) == []
    assert cv.append("cut", CUTTER, claim="F001", round=2, when="before",
                     impact="security") == []


def test_capped_cut_takes_no_rebut(cv: Converge) -> None:
    cv.ready(cut="before", claims=2, cut_rounds=1)
    assert cv.append("cut", CUTTER, claim="F001", round=1, when="before") == []
    assert (has_problem(cv.append("rebut", FINDER, claim="F001", when="before", evidence="e",
                         evidence_sha256=ledger.evidence_hash("e")), 'rebut:', 'F001', 'before', 'capped'))


def test_cut_budget_counts_per_when(cv: Converge) -> None:
    cv.ready(cut="both", cut_rounds=1)
    assert cv.append("cut", CUTTER, claim="F001", round=1, when="before", **KEPT) == []
    cv.no_refutation()
    assert cv.append("cut", CUTTER, claim="F001", round=1, when="after", **KEPT) == []
    assert protocol.slate_phase(_slate(cv)) == "cutoff"


# -- cut modes -------------------------------------------------------------------------


def test_before_cut_claims_are_unverified_and_never_attacked(cv: Converge) -> None:
    cv.ready(cut="before", claims=2)
    cv.rate("F001", "before", **KEPT)
    cv.rate("F002", "before", **BELOW)
    assert protocol.unverified_ids(_slate(cv)) == {"F002"}
    assert _status(cv, "F002") == "unverified"
    assert (any(all(part in problem for part in ('attack:', 'F002', 'unverified')) for problem in cv.check("F002", BATCH_1[0])))
    cv.no_refutation("F001")
    assert protocol.slate_phase(_slate(cv)) == "cutoff"
    assert _cuts(cv) == {"F001": (False, "report_if[0]"), "F002": (True, "unverified")}


def test_after_cut_rates_attacked_claims(cv: Converge) -> None:
    cv.ready(cut="after", claims=2)
    for cid in ("F001", "F002"):
        cv.no_refutation(cid)
    assert protocol.slate_phase(_slate(cv)) == "cut-after"
    cv.rate("F001", **KEPT)
    cv.rate("F002", **BELOW)
    assert protocol.unverified_ids(_slate(cv)) == set()
    assert _cuts(cv) == {"F001": (False, "report_if[0]"), "F002": (True, "no rule matched")}
    assert _status(cv, "F002") == "survived"


def test_both_rerates_and_may_cut_a_claim_the_first_cut_kept(cv: Converge) -> None:
    cv.ready(cut="both", claims=2)
    cv.rate("F001", "before", **KEPT)
    cv.rate("F002", "before", **BELOW)
    cv.no_refutation("F001")
    assert (has_problem(cv.append("cut", CUTTER, claim="F002", round=1, when="after"), 'cut:', 'F002', 'unverified', 'after'))
    cv.rate("F001", **BELOW)
    slate = _slate(cv)
    assert slate.claims["F001"].state.rating is not None
    assert slate.claims["F001"].state.rating["impact"] == "cosmetic"
    assert _cuts(cv) == {"F001": (True, "no rule matched"), "F002": (True, "unverified")}
    assert _status(cv, "F001") == "survived"


def test_none_rates_nothing(cv: Converge) -> None:
    cv.ready(cut="none")
    assert (has_problem(cv.append("cut", CUTTER, claim="F001", round=1, when="before"), 'cut:', 'phase attack', 'cut-before'))
    cv.no_refutation()
    assert protocol.slate_phase(_slate(cv)) == "cutoff"
    assert _cuts(cv) == {"F001": (False, "cut none")}

    rows = protocol.cutoff_results(protocol.compute_cutoff(ledger.read(cv.path(), "s1")))
    assert all(row["result"] == "finding" and row["reason"] == "cut none" for row in rows)


# -- the per-lens cap ----------------------------------------------------------------


def test_unverified_claims_take_no_cap_slot(cv: Converge) -> None:
    cv.ready(cut="both", claims=2, per_lens={"default": 1})
    cv.rate("F001", "before", impact="cosmetic", reach="unreachable")
    cv.rate("F002", "before", impact="security")
    cv.no_refutation("F002")
    cv.rate("F002", **KEPT)
    assert _cuts(cv) == {"F001": (True, "unverified"), "F002": (False, "report_if[0]")}


def test_unverified_set_holds_after_a_kill(cv: Converge) -> None:
    cv.ready(cut="before", claims=2, per_lens={"default": 1})
    cv.rate("F001", "before", impact="security")
    cv.rate("F002", "before", **BELOW)
    cv.batch_1("F001", refuted=(BATCH_1[0],))
    cv.finish_checks()
    assert cv.append("reply", FINDER, claim="F001", batch=1, stance="withdraw") == []
    assert protocol.unverified_ids(_slate(cv)) == {"F002"}
    assert protocol.slate_phase(_slate(cv)) == "cutoff"


def test_per_lens_cap_applies_per_lens(cv: Converge) -> None:
    cv.init(config={"steps": {"cut": "after", "gap_hunt": False, "escalate": False},
                    "angles": {"disable": DISABLED},
                    "caps": {"per_lens": {"default": 1, "security": 2}}})
    for index, lens in enumerate(("correctness", "correctness", "security", "security")):
        cv.file(lens=lens, claim=f"supported claim {index}")
    cv.cover()
    for cid in ("F001", "F002", "F003", "F004"):
        cv.no_refutation(cid)
    for cid in ("F001", "F002", "F003", "F004"):
        cv.rate(cid, **KEPT)
    assert _cuts(cv) == {"F001": (False, "report_if[0]"),
                         "F002": (True, "per-lens cap 1 (correctness)"),
                         "F003": (False, "report_if[0]"), "F004": (False, "report_if[0]")}


@pytest.mark.parametrize("impact,size,reach,attacked", [
    ("clarity", "one", "normal", False), ("cosmetic", "one", "normal", False),
    ("wrong-output", "rare", "normal", False), ("wrong-output", "one", "normal", True),
    ("wrong-output", "rare", "crafted", False), ("wrong-output", "one", "crafted", True),
    ("security", "one", "normal", True), ("data-loss", "one", "normal", True),
    ("security", "one", "crafted", True), ("data-loss", "one", "crafted", True),
])
def test_default_pre_attack_cut_preserves_reproduced_claims_except_rare_wrong_output(
        cv: Converge, impact: str, size: str, reach: str, attacked: bool) -> None:
    cv.init(config={"steps": {"cut": "before", "gap_hunt": False, "escalate": False},
                    "angles": {"disable": DISABLED}})
    cv.file(tier="reproduced")
    cv.cover()
    cv.cut("F001", 1, CUTTER, "before", impact, size, reach)
    cv.accept("F001", 1, when="before")
    assert cv.status()["phase"] == ("attack" if attacked else "cutoff")


def test_failed_requirement_reopens_a_skipped_rare_claim_for_challenge(cv: Converge) -> None:
    import json

    cv.init("s1", "correctness,security", "orch", "--request", "Keep the input.",
            config={"steps": {"cut": "before", "gap_hunt": False, "escalate": False},
                    "angles": {"disable": DISABLED}})
    cv.file()
    cv.cover()
    cv.cut("F001", 1, CUTTER, "before", "wrong-output", "rare")
    cv.accept("F001", 1, when="before")
    assert cv.status()["phase"] == "cutoff"
    path = cv.root / "requirement.json"
    path.write_text(json.dumps({"requirements": {"quotes": ["Keep the input."], "results": {
        "C1": {"check": "run the input", "result": "input lost", "fail": {"Q1": "F001"}}}}}))
    cv.ok("review-check", "s1", "--as", FINDER, "--input", str(path))
    assert cv.status()["phase"] == "attack"
    cv.no_refutation()
    assert json.loads(cv.ok("cutoff", "s1", "--json").stdout)["rows"][0]["result"] == "finding"
    path.write_text(json.dumps({"requirements": {"quotes": ["Keep the input."], "results": {
        "C1": {"check": "rerun the input", "result": "input retained", "pass": ["Q1"]}}}}))
    cv.ok("review-check", "s1", "--as", FINDER, "--input", str(path))
    assert json.loads(cv.ok("cutoff", "s1", "--json").stdout)["rows"][0]["result"] == "follow-up"


@pytest.mark.parametrize("returned", [False, True])
@pytest.mark.parametrize("angle", ["whole-design-alternative", "request-against-itself"])
@pytest.mark.parametrize("survives", [True, False])
def test_decision_claims_receive_challenge_before_low_ratings(
        cv: Converge, angle: str, returned: bool, survives: bool) -> None:
    import json

    from conftest import REPO_ROOT

    cv.angles.write_text(cv.angles.read_text() + f"\n- {{id: {angle}, tag: find, lens: simplicity, tell: design, asks: compare}}\n")
    settlement = cv.root / "settlement.yaml"
    settlement.write_text(json.dumps({"review_context": {"conflicts": [], "reduction_returned": returned}}))
    defaults = REPO_ROOT / "plugins/spec/skills/spec-review/references/cutoff.yaml"
    cv.init("s1", "simplicity", "orch", "--defaults", str(defaults), "--settlement", str(settlement),
            config={"steps": {"cut": "both", "gap_hunt": False, "escalate": False},
                    "angles": {"disable": [*DISABLED, "mixed-duties"]}})
    cv.file(lens="simplicity", angle=angle, evidence="Remove the copy. Keep the owner. Both requirements use the owner.")
    cv.cover(lenses=("simplicity",))
    cv.ok("find-run", "s1", "--as", FINDER, "--lens", "simplicity", "--angle", angle,
          "--tell", "design has a copy", "--searches", "read both parts", "--positive-control", "owner exists", "--result", "F001")
    cv.cut("F001", 1, CUTTER, "before", "clarity")
    cv.accept("F001", 1, when="before")
    assert cv.status()["phase"] == "attack"
    if survives:
        cv.no_refutation()
    else:
        cv.batch_1(refuted=(BATCH_1[0],))
        cv.fresh_eye()
        cv.ok("reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1",
              "--stance", "rebut", "--evidence", "the owner supplies the requirement")
        cv.ok("verdict", "s1", "--as", "r1", "--claim", "F001", "--batch", "1",
              "--verdict", "reject-reply", "--evidence", "the owner drops a required input")
    cv.cut("F001", 1, CUTTER, "after", "clarity", "one", "normal", "cross-cutting",
           "--callers", "none", "--migration", "none")
    cv.accept("F001", 1)
    result = json.loads(cv.ok("cutoff", "s1", "--json").stdout)["rows"][0]["result"]
    assert result == ("follow-up" if not survives or angle == "whole-design-alternative" and returned else "finding")


@pytest.mark.parametrize("plugin,lens,impact,expected", [
    ("review", "contract", "clarity", "follow-up"),
    ("review", "consistency", "clarity", "follow-up"),
    ("review", "architecture", "clarity", "follow-up"),
    ("review", "architecture", "cosmetic", "follow-up"),
    ("review", "architecture", "wrong-output", "finding"),
    ("review", "architecture", "security", "finding"),
    ("review", "architecture", "data-loss", "finding"),
    ("review", "security", "clarity", "follow-up"),
    ("review", "security", "cosmetic", "follow-up"),
    ("review", "security", "wrong-output", "finding"),
    ("review", "security", "security", "finding"),
    ("review", "security", "data-loss", "finding"),
    ("review", "correctness", "wrong-output", "finding"),
    ("review", "correctness", "security", "finding"),
    ("review", "correctness", "data-loss", "finding"),
    ("spec", "request-fit", "clarity", "follow-up"),
    ("spec", "simplicity", "clarity", "follow-up"),
    ("spec", "request-fit", "wrong-output", "finding"),
    ("spec", "request-fit", "security", "finding"),
    ("spec", "request-fit", "data-loss", "finding"),
])
@pytest.mark.parametrize("review_pass", [1, 2])
@pytest.mark.parametrize("when", ["before", "after"])
def test_shipped_cutoffs_keep_code_and_design_findings(
        cv: Converge, plugin: str, lens: str, impact: str, expected: str, review_pass: int, when: str) -> None:
    import json

    from conftest import REPO_ROOT

    defaults = REPO_ROOT / "plugins" / plugin / "skills" / ("spec-review" if plugin == "spec" else "review") / "references/cutoff.yaml"
    cv.init("s1", lens, "orch", "--defaults", str(defaults), "--pass", str(review_pass),
            config={"steps": {"cut": when, "gap_hunt": False, "escalate": False},
                    "angles": {"disable": [*DISABLED, "mixed-duties"]}})
    cv.file(lens=lens, tier="reproduced")
    cv.cover(lenses=(lens,))
    if when == "after":
        cv.no_refutation()
    rate = (("--rate", "1", "--evidence", "call-site-count=rg sample finds one documented caller")
            if plugin == "review" and lens == "correctness" else ())
    if lens == "architecture":
        rate = ("--rate", "3", "--evidence", "call-site-count=three callers import the same duplicated policy")
    after = ("--callers", "none", "--migration", "none") if when == "after" else ()
    cv.cut("F001", 1, CUTTER, when, impact, "one", "normal", "cross-cutting", *after, *rate)
    cv.accept("F001", 1, when=when)
    if when == "before":
        assert cv.status()["phase"] == ("attack" if expected == "finding" else "cutoff")
        if expected == "finding":
            cv.no_refutation()
    result = json.loads(cv.ok("cutoff", "s1", "--json").stdout)
    assert result["rows"][0]["result"] == expected
