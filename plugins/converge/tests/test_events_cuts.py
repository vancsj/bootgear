from __future__ import annotations

from converge import model
from events_test_support import (
    _claim,
    _cut,
    _rating,
    _rebut,
    _reply,
    _state,
    _verdict,
    has_problem,
)

from conftest import BATCH_1, CUTTER, FINDER, R1, Converge

# -- cut, accept and rebut -----------------------------------------------------------


def test_cut_accept_and_rebut_need_when(cv: Converge) -> None:
    cv.ready(cut="before")
    assert "cut: missing required field `when`" in _cut(cv, None)
    assert has_problem(_cut(cv, "during"), '`when`', "'during'")
    assert _cut(cv, "before") == []
    problems = cv.append("accept", FINDER, claim="F001", round=1)
    assert any(("accept: missing required field `when`") in problem for problem in problems)
    assert "rebut: missing required field `when`" in _rebut(cv, "e", when=None)


def test_cut_values_and_evidence(cv: Converge) -> None:
    cv.ready(cut="before")
    assert "`impact` must be one of" in " ".join(_cut(cv, "before", impact="huge"))
    assert "`reach` must be one of" in " ".join(_cut(cv, "before", reach="far"))
    assert "cut: no evidence for `size`" in " ".join(
        _cut(cv, "before", evidence={"entry-points": "x", "blast-radius": "y",
                                     "files-touched": "z"}))
    assert _cut(cv, "before", choice="split or patch") == []


def test_finder_answers_a_cut_round_before_the_next(cv: Converge) -> None:
    cv.ready(cut="before")
    assert _cut(cv, "before") == []
    assert ("cut: F001 before round 1 awaits its finder; the finder must accept or rebut it "
            "first") in _cut(cv, "before", rnd=2)
    assert ("accept: only F001's finder finder may accept"
            in cv.append("accept", R1, claim="F001", round=1, when="before"))
    assert ("accept: F001 latest before cut round is 1, got 2"
            in cv.append("accept", FINDER, claim="F001", round=2, when="before"))
    assert ("accept: F001 has no after cut round to accept"
            in cv.append("accept", FINDER, claim="F001", round=1, when="after"))
    assert "rebut: F001 has no after cut round to rebut" in _rebut(cv, "e", when="after")
    assert "rebut: only F001's finder finder may rebut" in _rebut(cv, "e", agent=R1)
    assert _rebut(cv, "e") == []
    assert ("accept: F001 before cut round 1 was rebutted; answer the next cut round"
            in cv.append("accept", FINDER, claim="F001", round=1, when="before"))
    assert "cut: F001 next before cut round is 2, got 3" in _cut(cv, "before", rnd=3)
    assert _cut(cv, "before", rnd=2, impact="cosmetic") == []
    assert cv.append("accept", FINDER, claim="F001", round=2, when="before") == []
    assert ("accept: F001 before cut round 2 is already accepted"
            in cv.append("accept", FINDER, claim="F001", round=2, when="before"))


def test_cut_rounds_and_cap_count_per_when(cv: Converge) -> None:
    cv.ready(cut="both", cut_rounds=2)
    assert _cut(cv, "before") == []
    assert _rebut(cv, "e1") == []
    assert _cut(cv, "before", rnd=2, impact="data-loss") == []
    assert "cut: round 3 exceeds caps.cut_rounds 2" in _cut(cv, "before", rnd=3)
    assert _rating(cv)["impact"] == "data-loss"
    assert model.rank_key(_claim(cv))[0] == model.IMPACT.index("data-loss")
    cv.batch_1()
    cv.fresh_eye()
    assert "cut: F001 next after cut round is 1, got 2" in _cut(cv, "after", rnd=2)
    assert _cut(cv, "after", impact="security") == []
    assert cv.append("accept", FINDER, claim="F001", round=1, when="after") == []
    state = _state(cv)
    assert sorted(state.cuts["before"].rounds) == [1, 2]
    assert sorted(state.cuts["after"].rounds) == [1]
    assert state.cuts["after"].accepted == 1
    assert _rating(cv)["impact"] == "security" and state.cutters == {CUTTER}
    assert model.rank_key(_claim(cv))[0] == model.IMPACT.index("security")


def test_rebut_needs_new_evidence(cv: Converge) -> None:
    cv.ready(cut="before", cut_rounds=3)
    assert _cut(cv, "before") == []
    assert _rebut(cv, "e1") == []
    assert _cut(cv, "before", rnd=2, impact="cosmetic") == []
    assert (has_problem(_rebut(cv, "e1"), 'rebut:', 'evidence', 'already given', 'F001'))


def test_cut_commands_take_when(cv: Converge) -> None:
    cv.ready(cut="before")
    out = cv.cut("F001", 1, when="before").stdout
    assert out.startswith("CUT seq=") and out.splitlines()[0].endswith("F001 when=before round=1")
    out = cv.rebut_cut("F001", "the retry path reaches it", when="before").stdout
    assert out.startswith("REBUT seq=") and out.splitlines()[0].endswith("F001 when=before")
    cv.cut("F001", 2, when="before", impact="cosmetic")
    out = cv.accept("F001", 2, when="before").stdout
    assert out.startswith("ACCEPT seq=") and out.splitlines()[0].endswith("F001 when=before round=2")
    err = cv.refused("rebut", "s1", "--as", FINDER, "--claim", "F001", "--evidence", "x")
    assert all(part in err for part in ('required', '--when'))


# -- the phase gate ------------------------------------------------------------------


def test_gate_escalate_needs_the_escalate_phase(cv: Converge) -> None:
    cv.init()
    cv.file()
    assert (has_problem(cv.append("escalate", FINDER, claim="F001"), 'escalate:', 'phase find', 'phase escalate'))


def test_gate_before_cut_needs_the_cut_before_phase(cv: Converge) -> None:
    cv.ready(cut="both")
    assert _cut(cv, "before") == []
    assert cv.append("accept", FINDER, claim="F001", round=1, when="before") == []
    assert (has_problem(_cut(cv, "before", rnd=2), 'cut:', 'phase attack', 'cut-before'))
    assert (has_problem(_rebut(cv, "e1"), 'rebut:', 'phase attack', 'cut-before'))


def test_gate_before_cut_is_refused_when_steps_cut_excludes_it(cv: Converge) -> None:
    cv.ready(cut="after")
    assert (has_problem(_cut(cv, "before"), 'cut:', 'phase attack', 'cut-before'))


def test_gate_attack_needs_the_attack_phase(cv: Converge) -> None:
    cv.ready(cut="before")
    assert (any(all(part in problem for part in ('attack:', 'phase cut-before', 'phase attack')) for problem in cv.check("F001", BATCH_1[0])))
    assert (has_problem(cv.append("angle-na", R1, phase="attack", angle=BATCH_1[0], claim="F001",
                         reason="r"), 'angle-na:', 'phase cut-before', 'phase attack'))
    assert (has_problem(_reply(cv), 'reply:', 'phase cut-before', 'phase attack'))
    assert (has_problem(_verdict(cv, "accept-reply"), 'verdict:', 'phase cut-before', 'phase attack'))


def test_gate_after_cut_needs_the_cut_after_phase(cv: Converge) -> None:
    cv.ready(cut="after", claims=2)
    cv.batch_1("F001")
    cv.fresh_eye("F001")
    assert (has_problem(_cut(cv, "after"), 'cut:', 'phase attack', 'cut-after'))
    assert (has_problem(cv.append("accept", FINDER, claim="F001", round=1, when="after"), 'accept:', 'phase attack', 'cut-after'))


def test_gate_after_cut_is_refused_when_steps_cut_excludes_it(cv: Converge) -> None:
    cv.ready(cut="before")
    assert _cut(cv, "before") == []
    assert cv.append("accept", FINDER, claim="F001", round=1, when="before") == []
    cv.batch_1()
    cv.fresh_eye()
    assert (has_problem(_cut(cv, "after"), 'cut:', 'phase cutoff', 'cut-after'))


def test_gate_claim_needs_an_open_item_of_the_phase(cv: Converge) -> None:
    cv.ready(cut="before", claims=2)
    assert _cut(cv, "before") == []
    assert cv.append("accept", FINDER, claim="F001", round=1, when="before") == []
    assert has_problem(_cut(cv, "before",
                                                                             rnd=2), 'cut:', 'F001', 'before', 'converged')
    assert has_problem(cv.append(
        "accept", FINDER, claim="F001", round=1, when="before"), 'accept:', 'F001', 'before', 'converged')
