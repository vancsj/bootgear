"""Attack batches: fixed chunks of table angles, the fresh-eye batch, who attacks each batch,
and the slate phase order."""
from __future__ import annotations

from typing import Any

import pytest
from converge import ledger, model, protocol

from conftest import BATCH_1, CUTTER, DISABLED, FINDER, GAP, R1, R2, Converge

BATCH_2 = tuple(DISABLED[:5])
TWO_BATCHES = {"angles": {"disable": DISABLED[5:]}}
TABLE = (*BATCH_1, *BATCH_2)


def _slate(cv: Converge) -> model.Slate:
    return ledger.read(cv.path(), "s1")


def _next(cv: Converge, cid: str = "F001") -> Any:
    slate = _slate(cv)
    return protocol.next_batch(slate, slate.claims[cid])


def _batch_state(cv: Converge, batch: Any, cid: str = "F001") -> str:
    slate = _slate(cv)
    return protocol.batch_state(slate, slate.claims[cid], batch)


def _na(cv: Converge, angle: str, cid: str = "F001", agent: str = R1) -> list[str]:
    return cv.append("angle-na", agent, phase="attack", angle=angle, claim=cid,
                     reason="no such path")


# -- table batches ----------------------------------------------------------------


def test_table_batches_keep_all_angles_together(cv: Converge) -> None:
    cv.ready(claims=2, config=TWO_BATCHES, fresh_eye=3)
    assert cv.check("F001", "new angle", agent=R2, batch="fresh-eye")
    slate = _slate(cv)
    assert protocol.table_batches(slate) == [list(TABLE)]
    for angle in TABLE[:-1]:
        assert cv.check("F001", angle) == []
    assert (_next(cv), _batch_state(cv, 1)) == (1, "open")
    assert _na(cv, TABLE[-1]) == []
    assert (_next(cv), _batch_state(cv, 1)) == ("fresh-eye", "done")
    assert _next(cv, "F002") == 1


def test_table_batches_are_attacked_by_r1(cv: Converge) -> None:
    cv.ready(claims=2)
    assert cv.check("F001", BATCH_1[0]) == []
    assert any("table batches are attacked by r1" in item for item in cv.check("F002", BATCH_1[0], agent=R2))
    assert any("table batches are attacked by r1" in item for item in _na(cv, BATCH_1[0], "F002", R2))


@pytest.mark.parametrize("cap", [pytest.param(5, id="default-cap"), pytest.param(20, id="custom-cap")])
def test_fresh_eye_batch_holds_up_to_fresh_eye_attacks(cv: Converge, cap: int) -> None:
    if cap == 5:
        cv.ready(claims=2)
    else:
        cv.ready(claims=2, fresh_eye=cap)
    cv.batch_1()
    assert _batch_state(cv, "fresh-eye") == "open"
    assert protocol.slate_phase(_slate(cv)) == "attack"
    for n in range(1, cap + 1):
        assert _next(cv) == "fresh-eye"
        cv.check_cli("F001", f"angle {n}", agent=R2, batch="fresh-eye")
    assert _next(cv) is None
    assert _batch_state(cv, "fresh-eye") == "done"
    before = cv.path().read_bytes()
    err = cv.check_cli("F001", "one too many", agent=R2, batch="fresh-eye", code=2).stderr
    assert "F001" in err and "finished" in err
    assert cv.path().read_bytes() == before


def test_last_closes_the_fresh_eye_batch(cv: Converge) -> None:
    cv.ready()
    cv.batch_1()
    assert cv.check("F001", "angle 1", agent=R2, batch="fresh-eye", last=False) == []
    assert _next(cv) == "fresh-eye"
    assert cv.check("F001", "angle 2", agent=R2, batch="fresh-eye", last=True) == []
    assert _next(cv) is None


@pytest.mark.parametrize(("refuters", "gap"), [
    pytest.param(2, False, id="two-refuters"),
    pytest.param(1, False, id="one-refuter"),
    pytest.param(2, True, id="gap-claim"),
])
def test_fresh_eye_attacker_is_r2(cv: Converge, refuters: int, gap: bool) -> None:
    cv.init("s1", "correctness,security", "orch", "--refuters", str(refuters),
            config={"steps": {"cut": "both", "gap_hunt": gap, "escalate": True},
                    "angles": {"disable": DISABLED}})
    cid = cv.file()
    cv.cover()
    if gap:
        cid = cv.file(agent=GAP, origin="gap-hunt")
        cv.ok("gap-hunt-done", "s1", "--as", GAP)
    for claim in cv.status()["claims"]:
        finder = GAP if claim["id"] == cid and gap else FINDER
        cv.ok("escalate", "s1", "--as", finder, "--claim", claim["id"])
    for claim in cv.status()["claims"]:
        finder = GAP if claim["id"] == cid and gap else FINDER
        cv.cut(claim["id"], 1, when="before")
        cv.accept(claim["id"], 1, finder, "before")
    for claim in cv.status()["claims"]:
        cv.batch_1(claim["id"])
    owner, other = (R1, R2) if refuters == 1 else (R2, R1)
    before = cv.path().read_bytes()
    problems = cv.check(cid, "angle 1", agent=other, batch="fresh-eye")
    assert any("fresh-eye batch" in problem and "attacked by" in problem for problem in problems)
    assert cv.path().read_bytes() == before
    for claim in cv.status()["claims"]:
        cv.check_cli(claim["id"], "angle 1", "--last", agent=owner, batch="fresh-eye")
    for claim in cv.status()["claims"]:
        finder = GAP if claim["id"] == cid and gap else FINDER
        cv.cut(claim["id"], 1)
        cv.accept(claim["id"], 1, finder)
    cv.ok("cutoff", "s1")
    cv.ok("gate", "s1")


def _phase(cv: Converge) -> str:
    return protocol.slate_phase(_slate(cv))


def _cut_round(cv: Converge, when: str) -> None:
    assert cv.append("cut", CUTTER, claim="F001", round=1, when=when) == []
    assert cv.append("accept", FINDER, claim="F001", round=1, when=when) == []


@pytest.mark.parametrize(("cut", "escalate", "phases"), [
    ("both", True, ["find", "escalate", "cut-before", "attack", "cut-after", "cutoff"]),
    ("before", True, ["find", "escalate", "cut-before", "attack", "cutoff"]),
    ("after", False, ["find", "attack", "cut-after", "cutoff"]),
    ("none", True, ["find", "escalate", "attack", "cutoff"]),
])
def test_phase_order(cv: Converge, cut: str, escalate: bool, phases: list[str]) -> None:
    cv.init(config={"steps": {"cut": cut, "gap_hunt": False, "escalate": escalate},
                    "angles": {"disable": DISABLED}})
    cv.file()
    seen = [_phase(cv)]
    cv.cover()
    seen.append(_phase(cv))
    if escalate:
        assert cv.append("escalate", FINDER, claim="F001") == []
        seen.append(_phase(cv))
    if cut in ("before", "both"):
        _cut_round(cv, "before")
        seen.append(_phase(cv))
    cv.batch_1()
    assert _phase(cv) == "attack"
    cv.fresh_eye()
    seen.append(_phase(cv))
    if cut in ("after", "both"):
        _cut_round(cv, "after")
        seen.append(_phase(cv))
    assert seen == phases
