"""Agent budget: at most caps.agents distinct ids per slate, main included."""
from __future__ import annotations

from conftest import BATCH_1, CUTTER, DISABLED, FINDER, GAP, MAIN, R1, R2, Converge


def test_fifth_agent_allowed_sixth_refused(cv: Converge) -> None:
    cv.ready(cut="after")                                 # 1 orch, 2 finder
    cv.batch_1()                                          # 3 r1
    cv.fresh_eye()                                        # 4 r2
    cv.cut("F001", 1, CUTTER)                             # 5 cutter
    before = cv.path().read_bytes()
    err = cv.cut("F001", 2, "cutter-2", code=2).stderr
    assert all(part in err for part in ('cutter-2', 'agent 6', 'caps.agents', '5'))
    assert "(orch, finder, r1, r2, cutter)" in err
    assert cv.path().read_bytes() == before
    cv.accept("F001", 1)                                  # a known id still writes
    status = cv.status()
    assert status["agents"] == [MAIN, FINDER, R1, R2, CUTTER] and status["agent_cap"] == 5
    assert "agents=5/5" in cv.ok("status", "s1").stdout


def test_custom_cap_three(cv: Converge) -> None:
    cv.ready(agents=3)
    assert cv.check("F001", BATCH_1[0], agent=R1) == []
    problems = cv.check("F001", BATCH_1[1], agent=R2)
    assert any(all(part in p for part in ('r2', 'agent 4', 'caps.agents', '3')) for p in problems)
    assert cv.check("F001", BATCH_1[1], agent=R1) == []


def _cut(cv: Converge, cid: str, when: str, rnd: int, impact: str) -> None:
    cv.cut(cid, rnd, CUTTER, when, impact)


def _gate_ok(cv: Converge) -> None:
    assert cv.status()["phase"] == "cutoff"
    cv.ok("cutoff", "s1")
    assert "GATE ok s1" in cv("gate", "s1", "--dir", str(cv.dir)).stdout


def test_full_depth_allocation_with_gap_hunt(cv: Converge) -> None:
    """main, F (all lenses), R1, R2, gap hunter, C; the gap-hunt claim takes the same path as
    a finder claim."""
    cv.init(config={"steps": {"cut": "both", "gap_hunt": True, "escalate": True},
                    "angles": {"disable": DISABLED}})
    cv.cover()
    lens_claim = cv.file(agent=FINDER, claim="None crashes the parser")
    gap = cv.file(agent=GAP, origin="gap-hunt", claim="ticket asks for retries")
    cv.ok("gap-hunt-done", "s1", "--as", GAP)
    cv.ok("escalate", "s1", "--as", FINDER, "--claim", lens_claim)
    cv.ok("escalate", "s1", "--as", GAP, "--claim", gap)
    _cut(cv, lens_claim, "before", 1, "wrong-output")
    _cut(cv, gap, "before", 1, "data-loss")
    assert "only F002's finder gap-hunter may accept" in cv.accept(gap, 1, FINDER, "before",
                                                           code=2).stderr
    cv.accept(lens_claim, 1, FINDER, "before")
    cv.accept(gap, 1, GAP, "before")
    for angle in BATCH_1:
        cv.check_cli(lens_claim, angle)
    assert "gap-hunter filed F002 and may not attack it" in cv.check_cli(
        gap, BATCH_1[0], agent=GAP, code=2).stderr
    for angle in BATCH_1:
        cv.check_cli(gap, angle)
    cv.check_cli(lens_claim, "retry timing", "--last", agent=R2, batch="fresh-eye")
    cv.check_cli(gap, "retry timing", "--last", agent=R2, batch="fresh-eye")
    _cut(cv, lens_claim, "after", 1, "wrong-output")
    _cut(cv, gap, "after", 1, "data-loss")
    cv.accept(lens_claim, 1, FINDER)
    cv.rebut_cut(gap, "every retry path is hit on deploy", GAP)
    _cut(cv, gap, "after", 2, "data-loss")
    _gate_ok(cv)
    assert cv.status()["agents"] == [MAIN, FINDER, GAP, CUTTER, R1, R2]
    assert cv.ok("converged", "s1").stdout.startswith("CONVERGED\n")


def test_quick_depth_shape(cv: Converge) -> None:
    """main, F, R1, C: one refuter attacks every batch, the fresh-eye batch included."""
    cv.init("s1", "correctness,tests", MAIN, "--refuters", "1",
            config={"steps": {"cut": "both", "gap_hunt": False, "escalate": True},
                    "angles": {"disable": DISABLED}})
    cv.cover(lenses=("correctness", "tests"))
    cid = cv.file(agent=FINDER)
    cv.ok("escalate", "s1", "--as", FINDER, "--claim", cid)
    _cut(cv, cid, "before", 1, "wrong-output")
    cv.accept(cid, 1, FINDER, "before")
    for angle in BATCH_1:
        cv.check_cli(cid, angle)
    cv.check_cli(cid, "retry timing", "--last", agent=R1, batch="fresh-eye")
    _cut(cv, cid, "after", 1, "wrong-output")
    cv.accept(cid, 1, FINDER)
    _gate_ok(cv)
    assert cv.status()["agents"] == [MAIN, FINDER, CUTTER, R1]


def test_cap_above_five_refused_at_init(cv: Converge) -> None:
    task = cv.root / "task.yaml"
    task.write_text("caps: {agents: 6}\n")
    err = cv.refused("init", "s1", "--as", MAIN, "--lenses", "correctness",
                     "--project-root", str(cv.project), "--config", str(task))
    assert all(part in err for part in ('caps.agents', '5'))
    assert not cv.path().exists()
