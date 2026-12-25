from __future__ import annotations

import re

import pytest
from converge import ledger, model, protocol
from events_test_support import (
    _claim,
    _cut,
    _reply,
    _state,
    _verdict,
    has_problem,
)

from conftest import BATCH_1, CUTTER, FINDER, GEAR_COMMAND, MAIN, R1, R2, Converge

# -- the event list and the common checks ----------------------------------------


def test_event_kinds() -> None:
    assert model.EVENTS == ("init", "file", "escalate", "find-run", "angle-na", "gap-hunt-done", "no-refutation",
                            "attack", "reply", "verdict", "cut", "rebut", "accept", "cutoff", "fix-check")


def test_filed_claim_starts_survived(cv: Converge) -> None:
    cv.ready()
    state = _state(cv)
    assert isinstance(state, protocol.ClaimState)
    assert state.status == "survived" and state.rating is None
    assert state.attacks == {} and state.refuters == set() and state.cutters == set()


def test_sixth_agent_id_is_refused(cv: Converge) -> None:
    cv.ready(cut="after")
    cv.batch_1()
    cv.fresh_eye()
    assert _cut(cv, "after") == []
    assert ledger.read(cv.path(), "s1").agent_ids() == [MAIN, FINDER, R1, R2, CUTTER]
    problems = cv.append("accept", "r3", claim="F001", round=1, when="after")
    assert any(p.startswith("agent budget: r3 would be agent 6") for p in problems)


def test_reserved_agent_id_is_refused(cv: Converge) -> None:
    cv.ready()
    problems = cv.check("F001", BATCH_1[0], agent=model.CONVERGE_AGENT)
    assert any(("agent id 'converge' is reserved for computed cutoff events") in problem for problem in problems)
    assert ("agent id 'converge' is reserved for computed cutoff events"
            in cv.file(agent=model.CONVERGE_AGENT, code=2))


def test_events_need_init(cv: Converge) -> None:
    cv.dir.mkdir()
    cv.path().write_text("")
    problems = cv.append("file", FINDER, id="F001", loc="a.py:1", claim="c", trigger="t",
                         origin="lens")
    assert any((f"file: the slate has no init event; run `{GEAR_COMMAND} init` first") in problem for problem in problems)


# -- file and escalate ------------------------------------------------------------


@pytest.mark.parametrize("loc", ["src/a.py:10", "src/a.py:10-20", "src/a.py:7-7", "a.py:1,5-9",
                                 "a.py:1;b.py:2", "issue.md:22-24,82-89;a.py:10-20;b.py:5",
                                 "a.py:1;a.py:5"])
def test_file_accepts_lines_ranges_and_several_files(cv: Converge, loc: str) -> None:
    cv.init()
    assert cv.file(loc=loc) == "F001"
    assert [row["loc"] for row in cv.events() if row["event"] == "file"] == [loc]


@pytest.mark.parametrize("loc", ["src/a.py: 1", "src/a.py:1 -2", "src/a.py:1--2",
                                 "src/a.py:1-", "src/a.py:-1", "src/a.py:1-2-3", "src/a.py",
                                 "ticket 12", "free text about the claim", "a.py:1,", "a.py:,1",
                                 "a.py:1;", ";a.py:1", "a.py:1;;b.py:2", "a.py:1;5",
                                 "a,b.py:3", "a.py:1, 2"])
def test_file_refuses_a_malformed_loc_and_leaves_the_slate_unchanged(cv: Converge, loc: str) -> None:
    cv.init()
    before = cv.path().read_bytes()
    err = cv.file(loc=loc, code=2)
    assert "`loc`" in err and repr(loc) in err
    assert "\\A" not in err
    assert cv.path().read_bytes() == before


@pytest.mark.parametrize("loc", ["a.py:20-10", "a.py:1,30-20", "a.py:1;b.py:9-2",
                                 "a.py:20-10;b.py:3", "a.py:20-10,1"])
def test_file_names_a_reversed_range_and_leaves_the_slate_unchanged(cv: Converge, loc: str) -> None:
    cv.init()
    before = cv.path().read_bytes()
    err = cv.file(loc=loc, code=2)
    assert re.search(r"\bstart\s+\d+\b.*\bgreater\s+than\b.*\bend\s+\d+\b", err)
    assert cv.path().read_bytes() == before


def test_file_names_every_reversed_range_in_one_refusal(cv: Converge) -> None:
    cv.init()
    err = cv.file(loc="a.py:20-10;b.py:9-2", code=2)
    for start, end in (("20", "10"), ("9", "2")):
        assert re.search(rf"\bstart\s+{start}\b.*\bgreater\s+than\b.*\bend\s+{end}\b", err)


def test_loc_helpers_split_paths_and_ranges() -> None:
    loc = "issue.md:22-24,82;a.py:10-20;issue.md:5"
    assert model.loc_paths(loc) == ["issue.md", "a.py"]
    assert list(model.loc_ranges(loc)) == [(22, 24), (82, 82), (10, 20), (5, 5)]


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
    assert cv.file(tier="reproduced") == "F001"
    assert cv.events()[-1]["tier"] == "reproduced"


def test_file_origin_is_lens_or_gap_hunt(cv: Converge) -> None:
    cv.init()
    assert all(part in cv.file(origin="slate", code=2) for part in ('`origin`', "'slate'"))
    assert cv.file(agent="slate") == "F001"


def test_file_is_refused_after_the_first_escalate(cv: Converge) -> None:
    cv.ready()
    assert (all(part in cv.file(code=2) for part in ('file:', 'claims', 'before', 'escalate')))


def test_file_and_escalate_are_refused_after_the_first_attack(cv: Converge) -> None:
    cv.ready(claims=2, escalate=False)
    assert cv.check("F001", BATCH_1[0]) == []
    assert (all(part in cv.file(code=2) for part in ('file:', 'claims', 'before', 'attack')))
    assert (has_problem(cv.append("escalate", FINDER, claim="F002"), 'escalate:', 'before', 'attack'))


def test_escalate_is_refused_after_the_first_cut(cv: Converge) -> None:
    cv.ready(cut="before", claims=2, escalate=False)
    assert _cut(cv, "before") == []
    assert (has_problem(cv.append("escalate", FINDER, claim="F002"), 'escalate:', 'before', 'cut'))


# -- angle-na ------------------------------------------------------------------------


def test_angle_na_phases(cv: Converge) -> None:
    cv.ready()
    problems = cv.append("angle-na", R1, phase="refute", angle=BATCH_1[0], claim="F001",
                         reason="r")
    assert any(("`phase` must be one of find, attack; got 'refute'") in problem for problem in problems)
    assert cv.append("angle-na", R1, phase="attack", angle=BATCH_1[0], claim="F001",
                     reason="no time window in the claim") == []
    claim = _claim(cv)
    assert claim.na_reasons == {BATCH_1[0]: "no time window in the claim"}
    assert "na_angles" not in vars(claim)


# -- attack ------------------------------------------------------------------


def test_attack_fields(cv: Converge) -> None:
    cv.ready()
    for batch in (0, "two", True):
        assert any("`batch`" in problem and repr(batch) in problem
                   for problem in cv.check("F001", BATCH_1[0], batch=batch))
    assert "attack: unknown field `outcome`" in cv.append(
        "attack", R1, claim="F001", batch=1, angle=BATCH_1[0], tell="t",
        evidence="e", searches="s", positive_control="p", outcome="no-refutation")
    assert (any(all(part in problem for part in ('`last`', 'fresh-eye')) for problem in cv.check("F001", BATCH_1[0], last=True)))
    problems = cv.append("attack", R1, claim="F001", batch=1, angle=BATCH_1[0])
    assert any(("attack: missing required field `tell`") in problem for problem in problems)
    assert any("unknown field `round`" in problem for problem in cv.check("F001", BATCH_1[0], round=1))
    assert any(("unknown claim 'F009'") in problem for problem in cv.check("F009", BATCH_1[0]))


def test_table_attack_angle_rules(cv: Converge) -> None:
    cv.ready()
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
    assert cv.check("F001", "retry timing", agent=R2, batch="fresh-eye") == []
    assert (
        any(all(part in problem for part in ("'retry timing'", 'F001', 'already used')) for problem in cv.check("F001", "retry timing", agent=R2, batch="fresh-eye")))
    assert (
        any(all(part in problem for part in (repr(BATCH_1[2]), "F001", "already used"))
            for problem in cv.check("F001", BATCH_1[2], agent=R2, batch="fresh-eye")))
    assert any(("`angle` must be a non-empty string") in problem for problem in cv.check(
        "F001", " ", agent=R2, batch="fresh-eye"))


def test_fresh_eye_accepts_na_angle_and_literal_name(cv: Converge) -> None:
    cv.ready()
    assert cv.append("angle-na", R1, phase="attack", angle=BATCH_1[0], claim="F001",
                     reason="no time window in the claim") == []
    for angle in BATCH_1[1:]:
        assert cv.check("F001", angle) == []
    assert cv.check("F001", BATCH_1[0], agent=R2, batch="fresh-eye") == []
    assert cv.check("F001", "fresh-eye", agent=R2, batch="fresh-eye") == []
    seq = next(event["seq"] for event in cv.events()
               if any(row["angle"] == "fresh-eye" for row in event.get("checks", [])))
    assert cv.status()["adhoc_angles"] == [{"angle": "fresh-eye", "claim": "F001", "seq": seq}]


def test_status_lists_adhoc_names_slate_wide(cv: Converge) -> None:
    cv.ready(claims=2)
    cv.batch_1("F001")
    cv.batch_1("F002")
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


def test_fresh_eye_name_is_one_printable_line_without_edge_whitespace(cv: Converge) -> None:
    cv.ready()
    cv.batch_1()
    assert (any(all(part in problem for part in ('`angle`', 'printable')) for problem in cv.check("F001", "novel\nname", agent=R2, batch="fresh-eye")))
    assert (any(all(part in problem for part in ('`angle`', 'printable')) for problem in cv.check("F001", "novel\tname", agent=R2, batch="fresh-eye")))
    assert (any(all(part in problem for part in ('`angle`', 'whitespace')) for problem in cv.check("F001", "retry ", agent=R2, batch="fresh-eye")))
    assert (any(all(part in problem for part in ('`angle`', 'whitespace')) for problem in cv.check("F001", " retry", agent=R2, batch="fresh-eye")))
    assert cv.check("F001", "retry", agent=R2, batch="fresh-eye") == []


def test_angle_na_reason_is_one_printable_line(cv: Converge) -> None:
    cv.ready()
    assert ("`reason` must be one printable line"
            in cv.append("angle-na", R1, phase="attack", angle=BATCH_1[0], claim="F001",
                         reason="no time window\nPLAN 1 F009 attack r1 batch=1 angles=fake"))
    assert _claim(cv).na_reasons == {}


def test_attacker_is_not_the_finder_the_orchestrator_or_a_cutter(cv: Converge) -> None:
    cv.ready(cut="before")
    assert _cut(cv, "before") == []
    assert cv.append("accept", FINDER, claim="F001", round=1, when="before") == []
    assert (any(("attack: finder filed F001 and may not attack it") in problem for problem in cv.check("F001", BATCH_1[0], agent=FINDER)))
    assert (any(("attack: orch wrote init; the orchestrator never writes attack") in problem for problem in cv.check("F001", BATCH_1[0], agent=MAIN)))
    assert (any(("attack: cutter cut F001; refuters and cutters are disjoint") in problem for problem in cv.check("F001", BATCH_1[0], agent=CUTTER)))


def test_cutter_is_not_a_refuter(cv: Converge) -> None:
    cv.ready(cut="after")
    cv.batch_1()
    cv.fresh_eye()
    assert ("cut: r1 attacked F001; refuters and cutters are disjoint"
            in _cut(cv, "after", agent=R1))
    state = _state(cv)
    assert state.refuters == {R1, R2} and state.cutters == set()
    assert _claim(cv).used_angles == {*BATCH_1, "retry timing"}
    assert [e["angle"] for e in state.attacks[1]] == list(BATCH_1)
    assert [e["angle"] for e in state.attacks["fresh-eye"]] == ["retry timing"]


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


def test_accept_reply_keeps_the_revised_text_and_survived(cv: Converge) -> None:
    cv.ready()
    cv.batch_1(refuted=(BATCH_1[0],))
    cv.finish_checks()
    assert _reply(cv, text="narrower claim") == []
    assert _verdict(cv, "accept-reply") == []
    state = _state(cv)
    assert state.status == "survived" and _claim(cv).text == "narrower claim"
    assert state.verdicts[1][0]["verdict"] == "accept-reply"


def test_rejected_reply_disputes_and_refuses_a_second_reply(cv: Converge) -> None:
    cv.ready()
    cv.batch_1(refuted=(BATCH_1[0],))
    cv.finish_checks()
    assert _reply(cv, evidence="first") == []
    assert _verdict(cv, "reject-reply", evidence="still wrong") == []
    assert (has_problem(_reply(cv, evidence="first"), 'reply:', 'evidence', 'already given', 'F001'))
    assert _reply(cv, evidence="second")
    state = _state(cv)
    assert state.status == "disputed"
    assert [r["stance"] for r in state.replies[1]] == ["rebut"]


def test_withdraw_kills_the_claim(cv: Converge) -> None:
    cv.ready(cut="after")
    cv.batch_1(refuted=(BATCH_1[0],))
    cv.finish_checks()
    assert _reply(cv, stance="withdraw", evidence=None) == []
    assert _state(cv).status == "killed"
    assert not _claim(cv).live
    assert "F001 is killed; it accepts nothing" in _cut(cv, "after")
