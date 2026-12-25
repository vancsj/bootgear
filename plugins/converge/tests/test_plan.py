"""The plan: one row per open item of the current phase, in rank order, chunked by
`caps.batch_items`; each claim's open phase; and the plan in `status --json`."""
from __future__ import annotations

from typing import Any

from converge import ledger, model, protocol

from conftest import BATCH_1, CUTTER, DISABLED, FINDER, GAP, R1, R2, Converge


def _slate(cv: Converge) -> model.Slate:
    return ledger.read(cv.path(), "s1")


def _plan(cv: Converge) -> list[list[dict[str, Any]]]:
    return protocol.batch_plan(_slate(cv))


def _row(claim: str, action: str, role: str, batch: Any = None,
         angles: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"claim": claim, "action": action, "agent_role": role, "batch": batch,
            "angles": list(angles)}


def _fresh_row(claim: str, role: str, used: tuple[str, ...]) -> dict[str, Any]:
    return {"claim": claim, "action": "attack", "agent_role": role, "batch": "fresh-eye",
            "angles": [], "used": list(used)}


def _strip_rule(plan: list[list[dict[str, Any]]]) -> list[list[dict[str, Any]]]:
    return [[{k: v for k, v in row.items() if k != "rule"} for row in chunk] for chunk in plan]


def test_escalate_rows_name_each_claims_finder(cv: Converge) -> None:
    cv.init(config={"steps": {"cut": "both", "gap_hunt": True, "escalate": True},
                    "angles": {"disable": DISABLED}})
    cv.file()
    assert _plan(cv) == []
    cv.cover()
    cv.file(agent=GAP, origin="gap-hunt")
    cv.ok("gap-hunt-done", "s1", "--as", GAP)
    assert _plan(cv) == [[_row("F001", "escalate", "finder"), _row("F002", "escalate", GAP)]]


def test_cut_rows_follow_rank_order_and_the_finder_answers(cv: Converge) -> None:
    cv.ready(cut="before", claims=3, batch_items=2)
    assert cv.append("cut", CUTTER, claim="F002", round=1, when="before",
                     impact="security") == []
    assert cv.append("cut", CUTTER, claim="F003", round=1, when="before",
                     impact="wrong-output") == []
    assert _plan(cv) == [[_row("F002", "accept", "finder"), _row("F003", "accept", "finder")],
                         [_row("F001", "cut-before", "cutter")]]


def test_attack_rows(cv: Converge) -> None:
    cv.ready(claims=2)
    assert cv.check("F001", BATCH_1[0], outcome="refuted") == []
    assert cv.append("angle-na", R1, phase="attack", angle=BATCH_1[1], claim="F001",
                     reason="no time window") == []
    assert _plan(cv) == [[_row("F001", "attack", "r1", 1, BATCH_1[2:]),
                          _row("F002", "attack", "r1", 1, BATCH_1)]]
    for angle in BATCH_1[2:]:
        assert cv.check("F001", angle) == []
    cv.batch_1("F002")
    assert _strip_rule(_plan(cv)) == [[_fresh_row("F001", "r2", (BATCH_1[0], *BATCH_1[2:])),
                                       _fresh_row("F002", "r2", BATCH_1)]]
    cv.finish_checks()
    assert cv.append("reply", FINDER, claim="F001", batch=1, stance="rebut", evidence="e",
                     evidence_sha256=ledger.evidence_hash("e")) == []
    assert _plan(cv)[0][0] == _row("F001", "verdict", "r1", 1)

    slate = _slate(cv)
    assert protocol.claim_phase(slate, slate.claims["F001"]) == "attack"
    assert ("F001", "attack") in [(c.id, phase) for c, phase in slate.open_claims()]


def test_fresh_eye_row_has_empty_angles_and_used_list(cv: Converge) -> None:
    cv.ready()
    cv.batch_1()
    cv.check_cli("F001", "retry timing", agent=R2, batch="fresh-eye")
    [[row]] = _plan(cv)
    assert row["angles"] == []
    assert row["used"] == [*BATCH_1, "retry timing"]
    assert "choose a new angle name not listed in `used`, including names outside the fixed list." in row["rule"]
    assert "The fixed list is not a menu for this batch." in row["rule"]
    assert ("Do not expose another refuter's reasoning for diversity, including source selections, "
            "observations, conclusions, or arguments.") in row["rule"]

    status = cv.status()
    assert status["by_id"]["F001"]["fixed_remaining"] == []
    assert status["plan"] == _plan(cv)
    cv.check_cli("F001", "independent control", "--last", agent=R2, batch="fresh-eye")
    assert _plan(cv) == []
    assert cv.status()["phase"] == "cutoff"


def test_cut_after_rows_and_an_empty_plan_at_cutoff(cv: Converge) -> None:
    cv.ready(cut="after")
    cv.no_refutation()
    assert _plan(cv) == [[_row("F001", "cut-after", "cutter")]]
    cv.rate("F001")
    assert _plan(cv) == []
