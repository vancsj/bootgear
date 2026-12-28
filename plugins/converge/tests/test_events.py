from __future__ import annotations

import re

import pytest
from converge import model
from events_test_support import (
    _claim,
    _cut,
    _reply,
    _state,
    _verdict,
    has_problem,
)

from conftest import BATCH_1, CUTTER, FINDER, MAIN, R1, R2, Converge

# -- the event list and the common checks ----------------------------------------


def test_reserved_agent_id_is_refused(cv: Converge) -> None:
    cv.ready()
    before = cv.path().read_bytes()
    problems = [cv.check_cli("F001", BATCH_1[0], agent=model.CONVERGE_AGENT, code=2).stderr]
    assert any(("agent id 'converge' is reserved for computed cutoff events") in problem for problem in problems)
    assert ("agent id 'converge' is reserved for computed cutoff events"
            in cv.file(agent=model.CONVERGE_AGENT, code=2))

    assert cv.path().read_bytes() == before


# -- file and escalate ------------------------------------------------------------


@pytest.mark.parametrize("loc", ["src/a.py:10", "src/a.py:10-20", "src/a.py:7-7", "a.py:1,5-9",
                                 "a.py:1;b.py:2", "issue.md:22-24,82-89;a.py:10-20;b.py:5",
                                 "a.py:1;a.py:5", "a.py:1; b.py:2", "tsconfig.json", "a.py:1; tsconfig.json"])
def test_file_accepts_lines_ranges_and_several_files(cv: Converge, loc: str) -> None:
    cv.init()
    assert cv.file(loc=loc) == "F001"
    assert [row["loc"] for row in cv.events() if row["event"] == "file"] == [loc]


@pytest.mark.parametrize(("loc", "ranges"), [
    pytest.param("src/a.py:", (), id="missing-range"),
    pytest.param("a.py:1;b.py:1-", (), id="mixed-broken-range"),
    pytest.param("a.py:20-10;b.py:9-2", ((20, 10), (9, 2)), id="two-reversed-ranges"),
])
def test_file_refuses_a_malformed_loc_and_leaves_the_slate_unchanged(
        cv: Converge, loc: str, ranges: tuple[tuple[int, int], ...]) -> None:
    cv.init()
    before = cv.path().read_bytes()
    err = cv.file(loc=loc, code=2)
    assert "`loc`" in err
    if ranges:
        for start, end in ranges:
            assert re.search(rf"\bstart\s+{start}\b.*\bgreater\s+than\b.*\bend\s+{end}\b", err)
    else:
        assert repr(loc) in err and "\\A" not in err
    assert cv.path().read_bytes() == before


def test_file_needs_evidence_and_tier(cv: Converge) -> None:
    cv.init()
    err = cv.refused("file", "s1", "--as", FINDER, "--lens", "correctness",
                     "--angle", "broken-caller", "--origin", "lens", "--loc", "a.py:1",
                     "--claim", "c", "--trigger", "t")
    assert "required" in err and "--evidence" in err and "--tier" in err
    assert "--tier <tier>" in err
    err = cv.file(tier="guessed", code=2)
    assert all(part in err for part in ('`tier`', "'guessed'"))
    fields = {"id": "F001", "loc": "a.py:1", "claim": "c", "trigger": "t", "origin": "lens",
              "lens": "correctness", "angle": "broken-caller"}
    problems = cv.append("file", FINDER, **fields)
    assert any(("file: missing required field `evidence`") in problem for problem in problems)
    assert any(("file: missing required field `tier`") in problem for problem in problems)
    problems = cv.append("file", FINDER, **fields, evidence=" ", tier="traced")
    assert len(problems) == 1 and has_problem(problems, "`evidence`", "non-empty")
    assert all(part in cv.file(origin="slate", code=2) for part in ("`origin`", "'slate'"))
    assert cv.file(tier="reproduced") == "F001"
    assert cv.events()[-1]["tier"] == "reproduced"


@pytest.mark.parametrize("first", [
    pytest.param("escalate", id="after-escalation"),
    pytest.param("attack", id="after-attack"),
    pytest.param("cut", id="after-cut"),
])
def test_file_and_escalate_are_refused_after_the_first_attack(cv: Converge, first: str) -> None:
    cv.ready(cut="before" if first == "cut" else "none", claims=2, escalate=False)
    if first == "cut":
        assert _cut(cv, "before") == []
    elif first == "attack":
        cv.check_cli("F001", BATCH_1[0])
    else:
        # A separate slate enables the escalation step.
        cv = Converge(cv.root / "escalation")
        cv.ready(claims=2)
    before = cv.path().read_bytes()
    assert all(part in cv.file(code=2) for part in ("file:", "claims", "before", first))
    if first != "escalate":
        assert has_problem(cv.append("escalate", FINDER, claim="F002"), "escalate:", "before", first)
    assert cv.path().read_bytes() == before


# -- angle-na ------------------------------------------------------------------------


# -- attack ------------------------------------------------------------------


def test_table_attack_angle_rules(cv: Converge) -> None:
    cv.ready()
    before = cv.path().read_bytes()
    assert any("`last`" in p and "fresh-eye" in p for p in cv.check("F001", BATCH_1[0], last=True))
    assert any("tell" in p for p in cv.append("attack", R1, claim="F001", batch=1, angle=BATCH_1[0]))
    assert cv.path().read_bytes() == before
    assert (any(all(part in problem for part in ('attack angle', "'made-up'")) for problem in cv.check("F001", "made-up")))
    assert any(all(part in problem for part in ('attack angle', "'intended-or-decided'")) for problem in cv.check(
        "F001", "intended-or-decided"))
    assert cv.check("F001", BATCH_1[0]) == []
    assert (any((f"attack: angle {BATCH_1[0]!r} was already used on F001") in problem for problem in cv.check("F001", BATCH_1[0])))
    assert cv.append("angle-na", R1, phase="attack", angle=BATCH_1[1], claim="F001",
                     reason="no time window in the claim") == []
    assert (any((f"attack: angle {BATCH_1[1]!r} is recorded not applicable to F001") in problem for problem in cv.check("F001", BATCH_1[1])))


def test_fresh_eye_angle_is_free_text_not_used_before(cv: Converge) -> None:
    cv.ready()
    cv.batch_1()
    assert (any(all(part in problem for part in ('`last`', "'yes'")) for problem in cv.check("F001", "retry timing", agent=R2, batch="fresh-eye", last="yes")))
    before = cv.path().read_bytes()
    assert "printable" in cv.check_cli("F001", "novel\nname", agent=R2, batch="fresh-eye", code=2).stderr
    assert cv.path().read_bytes() == before
    cv.check_cli("F001", "retry timing", agent=R2, batch="fresh-eye")
    for name in ("retry timing", BATCH_1[2]):
        before = cv.path().read_bytes()
        err = cv.check_cli("F001", name, agent=R2, batch="fresh-eye", code=2).stderr
        assert repr(name) in err and "F001" in err and "already used" in err
        assert cv.path().read_bytes() == before


def test_status_lists_adhoc_names_slate_wide(cv: Converge) -> None:
    cv.ready(claims=2)
    assert cv.append("angle-na", R1, phase="attack", angle=BATCH_1[0], claim="F001", reason="absent tell") == []
    cv.batch_1("F001")
    cv.batch_1("F002")
    assert cv.check("F001", BATCH_1[0], agent=R2, batch="fresh-eye") == []
    assert cv.check("F001", "novel-name", agent=R2, batch="fresh-eye") == []
    assert cv.check("F002", "novel-name", agent=R2, batch="fresh-eye") == []
    seqs = {event["claim"]: event["seq"] for event in cv.events()
            if any(row["angle"] == "novel-name" for row in event.get("checks", []))}
    assert cv.status()["adhoc_angles"] == [
        {"angle": "novel-name", "claim": "F001", "seq": seqs["F001"]},
        {"angle": "novel-name", "claim": "F002", "seq": seqs["F002"]}]
    [adhoc] = [line for line in cv.ok("status", "s1").stdout.splitlines()
               if line.startswith("ADHOC ")]
    assert adhoc == (f"ADHOC novel-name claim=F001 seq={seqs['F001']}, "
                     f"novel-name claim=F002 seq={seqs['F002']}")

    assert cv.check("F001", "fresh-eye", agent=R2, batch="fresh-eye") == []
    assert any(row["angle"] == "fresh-eye" for row in cv.status()["adhoc_angles"])


def test_angle_na_reason_is_one_printable_line(cv: Converge) -> None:
    cv.ready()
    assert ("`reason` must be one printable line"
            in cv.append("angle-na", R1, phase="attack", angle=BATCH_1[0], claim="F001",
                         reason="no time window\nPLAN 1 F009 attack r1 batch=1 angles=fake"))
    assert _claim(cv).na_reasons == {}


@pytest.mark.parametrize("agent", [pytest.param(FINDER, id="finder"), pytest.param(MAIN, id="main"), pytest.param(CUTTER, id="cutter")])
@pytest.mark.parametrize("command", [pytest.param("attack", id="refutation"), pytest.param("no-refutation", id="checked-group")])
def test_attacker_is_not_the_finder_the_orchestrator_or_a_cutter(cv: Converge, agent: str, command: str) -> None:
    cv.ready(cut="before")
    assert _cut(cv, "before") == []
    assert cv.append("accept", FINDER, claim="F001", round=1, when="before") == []
    before = cv.path().read_bytes()
    err = cv.check_cli("F001", BATCH_1[0], agent=agent,
                       outcome="refuted" if command == "attack" else "no-refutation", code=2).stderr
    expected = {FINDER: "may not attack", MAIN: "orchestrator never writes attack", CUTTER: "refuters and cutters are disjoint"}
    assert expected[agent] in err
    assert cv.path().read_bytes() == before


def test_cutter_is_not_a_refuter(cv: Converge) -> None:
    cv.ready(cut="after", claims=2)
    cv.batch_1()
    cv.fresh_eye()
    cv.no_refutation("F002")
    assert ("cut: r1 attacked F001; refuters and cutters are disjoint"
            in _cut(cv, "after", agent=R1))
    state = _state(cv)
    assert state.refuters == {R1, R2} and state.cutters == set()
    assert _claim(cv).used_angles == {*BATCH_1, "retry timing"}
    assert [e["angle"] for e in state.attacks[1]] == list(BATCH_1)
    assert [e["angle"] for e in state.attacks["fresh-eye"]] == ["retry timing"]

    before = cv.path().read_bytes()
    for agent in (R1, R2):
        assert "refuters and cutters are disjoint" in cv.cut("F002", 1, agent, code=2).stderr
    assert cv.path().read_bytes() == before
    cv.cut("F001", 1, CUTTER)
    cv.cut("F002", 1, CUTTER)


# -- reply and verdict -------------------------------------------------------


def test_reply_rules(cv: Converge) -> None:
    cv.ready()
    cv.batch_1(refuted=(BATCH_1[0],))
    assert ("reply: batch fresh-eye of F001 has no refuted attack"
            in _reply(cv, batch="fresh-eye"))
    assert "reply: only F001's finder finder may reply" in _reply(cv, agent=R1)
    assert "`stance` must be one of rebut, withdraw; got 'maybe'" in _reply(cv, stance="maybe")
    assert "`evidence` must be a non-empty string" in _reply(cv, evidence=None)
    problems = cv.append("reply", FINDER, claim="F001", batch=1, stance="rebut",
                         evidence="new evidence", evidence_sha256="0" * 64)
    assert any(("`evidence_sha256` does not match the evidence") in problem for problem in problems)
    assert "reply: withdraw carries no evidence" in _reply(cv, stance="withdraw")
    assert ("reply: `text` is given only with stance rebut"
            in _reply(cv, stance="withdraw", evidence=None, text="narrower"))
    assert "`text` must be a non-empty string" in _reply(cv, text=" ")
    cv.finish_checks()
    assert _reply(cv, text="x breaks y only for None") == []
    assert _claim(cv).text == "x breaks y only for None"
    assert _claim(cv).original == "claim 1"


def test_verdict_rules(cv: Converge) -> None:
    cv.ready()
    cv.batch_1(refuted=(BATCH_1[1], BATCH_1[3]))
    cv.finish_checks()
    assert _reply(cv) == []
    assert ("verdict: only r1, who recorded the first refuted attack of F001 batch 1, "
            "gives the verdict") in _verdict(cv, "accept-reply", agent=R2)
    assert ("`verdict` must be one of accept-reply, reject-reply; got 'maybe'"
            in _verdict(cv, "maybe"))
    assert "verdict: reject-reply needs `evidence`" in _verdict(cv, "reject-reply")
    assert ("verdict: batch fresh-eye of F001 has no refuted attack"
            in _verdict(cv, "accept-reply", batch="fresh-eye"))
    assert _verdict(cv, "reject-reply", evidence="b.py:3 still passes None") == []
