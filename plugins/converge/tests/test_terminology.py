"""Public decision names preserve state and refusal controls (test-standard R004, R006)."""
from __future__ import annotations

import json

import pytest
from converge import ledger, protocol

from conftest import BATCH_1, FINDER, R1, Converge


def test_no_refutation_command_saves_checks_and_replays_each_row(cv: Converge) -> None:
    cv.ready()
    checks = [{"angle": angle, "tell": "The caller exists", "evidence": "The caller returns the value",
               "searches": "Read the caller", "positive_control": "Read the control"} for angle in BATCH_1]
    value = {"slate": "s1", "source_seq": len(cv.events()), "role": R1, "action": "no-refutation",
             "claim": "F001", "batch": 1, "checks": checks}
    path = cv.root / "no-refutation.json"
    path.write_text(json.dumps({"actions": [value]}))
    result = cv.ok("no-refutation", "s1", "--as", R1, "--input", str(path), "--json")
    data = json.loads(result.stdout)
    assert data["events"][0]["event"] == "no-refutation"
    assert data["claims"][0]["batch_state"] == "done"
    assert cv.events()[-1]["event"] == "no-refutation"
    replayed = ledger.read(cv.path(), "s1")
    assert [row["outcome"] for row in replayed.claims["F001"].state.attacks[1]] == ["no-refutation"] * len(checks)
    assert protocol.next_batch(replayed, replayed.claims["F001"]) == "fresh-eye"
    assert "outcome=no-refutation" in cv.ok("render", "s1").stdout


def test_withdraw_replays_whole_claim_withdrawal(cv: Converge) -> None:
    cv.ready()
    cv.batch_1(refuted=(BATCH_1[0],))
    result = cv.ok("reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1",
                   "--stance", "withdraw", "--json")
    assert json.loads(result.stdout)["claim_state"]["status"] == "killed"
    assert cv.events()[-1]["stance"] == "withdraw"
    assert not ledger.read(cv.path(), "s1").claims["F001"].live
    assert cv.status()["plan"] == []
    assert "killed by" in cv.ok("render", "s1").stdout


@pytest.mark.parametrize("verdict,state", [("accept-reply", "done"), ("reject-reply", "awaiting-reply-2")])
def test_explicit_reply_verdicts_replay_the_existing_batch_states(cv: Converge, verdict: str, state: str) -> None:
    cv.ready()
    cv.batch_1(refuted=(BATCH_1[0],))
    cv.ok("reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1", "--stance", "rebut",
          "--evidence", "A second caller returns the value")
    evidence = ("--evidence", "The caller ignores the return value") if verdict == "reject-reply" else ()
    result = cv.ok("verdict", "s1", "--as", R1, "--claim", "F001", "--batch", "1",
                   "--verdict", verdict, *evidence, "--json")
    assert json.loads(result.stdout)["claim_state"]["batch_state"] == state
    replayed = ledger.read(cv.path(), "s1")
    assert replayed.claims["F001"].state.verdicts[1][0]["verdict"] == verdict
    assert protocol.batch_state(replayed, replayed.claims["F001"], 1) == state
    if verdict == "reject-reply":
        cv.ok("reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1", "--stance", "rebut",
              "--evidence", "A third caller proves the result")
        assert cv.status()["by_id"]["F001"]["status"] == "disputed"


@pytest.mark.parametrize("legacy", ["clean", "decline", "agree", "disagree"])
def test_removed_protocol_names_refuse_without_changing_the_ledger(cv: Converge, legacy: str) -> None:
    cv.ready()
    if legacy == "clean":
        before = cv.path().read_bytes()
        result = cv.ok("clean", "s1", "--as", R1, "--input", "-", code=2)
        assert "invalid choice" in result.stderr
    else:
        cv.batch_1(refuted=(BATCH_1[0],))
        if legacy != "decline":
            cv.ok("reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1", "--stance", "rebut",
                  "--evidence", "The caller returns the value")
        before = cv.path().read_bytes()
        route, option, actor = ("reply", "--stance", FINDER) if legacy == "decline" else ("verdict", "--verdict", R1)
        result = cv.ok(route, "s1", "--as", actor, "--claim", "F001", "--batch", "1", option, legacy, code=2)
        assert "must be one of" in result.stderr
    assert cv.path().read_bytes() == before


def test_no_refutation_keeps_grouped_validation_and_role_refusals_atomic(cv: Converge) -> None:
    cv.ready()
    value = {"slate": "s1", "source_seq": len(cv.events()), "role": FINDER, "action": "no-refutation",
             "claim": "F001", "batch": 1, "checks": [
                 {"angle": BATCH_1[0], "tell": "The caller exists", "evidence": "", "searches": "Read caller", "positive_control": ""},
                 {"angle": BATCH_1[0], "tell": "The caller exists", "evidence": "Read return", "searches": "", "positive_control": "Read control"}]}
    path = cv.root / "invalid-no-refutation.json"
    path.write_text(json.dumps({"actions": [value]}))
    before = cv.path().read_bytes()
    result = cv.ok("no-refutation", "s1", "--as", FINDER, "--input", str(path), code=2)
    for problem in ("checks[0]", "evidence", "positive_control", "checks[1]", "duplicate", "searches", "finder filed"):
        assert problem in result.stderr
    assert cv.path().read_bytes() == before
