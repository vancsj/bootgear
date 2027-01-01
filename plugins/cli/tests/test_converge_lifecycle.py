"""Abort and fresh correction through public Gear."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from .gear_test_support import assignment_actions

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bootgear_cli import coordination as store_api

from .gear_test_support import batch_body
from .test_converge_decisions import CONVERGE, Review
from .test_coordination import coordination

__all__ = ["coordination"]


def state(review):
    store = store_api.observe(store_api.Caller(review.root, "main-a", review.host, None))
    assert store is not None
    return store.state


def files(review):
    directory = review.root / "main-a"
    return {str(path.relative_to(directory)): path.read_bytes() for path in directory.rglob("*")
            if path.is_file() and (path.name == "store.json" or "records" in path.parts or "slates" in path.parts)}


def test_abort_cancels_only_named_slate_work_and_releases_its_workers(coordination):
    review = Review(coordination)
    assignment = review.poll("finder")
    original = (review.root / "main-a" / "slates" / f"{review.slate}.jsonl").read_bytes()
    unrelated = review.call.plan("r1", "Read an unrelated caller")
    message = review.call("main-a", "send", "finder", "Keep this context")
    review.call("main-a", "blocked", "Need missing evidence", participant="finder")
    before = state(review)
    aborted = review.call("main-a", "abort", review.slate, "--reason", "Stop this incomplete visit", route=CONVERGE)
    assert aborted["status"] == "aborted"
    assert aborted["destination"] == review.slate
    assert aborted["reason"] == "Stop this incomplete visit"
    assert aborted["coverage"] == "incomplete"
    assert set(aborted["bypassed"]) == {"claim work", "cutoff", "assignment completion", "external advisor coverage"}
    after = state(review)
    assert after["active_slate"] is None
    assert after["seats"]["main"] == before["seats"]["main"]
    for name in set(after["seats"]) - {"main"}:
        assert after["seats"][name]["role"] == before["seats"][name]["role"]
        assert after["seats"][name]["occupant"] is None
        assert after["seats"][name]["generation"] > before["seats"][name]["generation"]
    assert after["assignments"][assignment["assignment_id"]]["status"] == "canceled"
    assert after["assignments"][unrelated["assignment_id"]]["status"] == "open"
    assert all(row["ack"] for row in after["deliveries"]
               if row["body"].get("assignment_id") == assignment["assignment_id"])
    assert not next(row for row in after["deliveries"] if row["body"]["message_id"] == message["message_id"])["ack"]
    assert (review.root / "main-a" / "slates" / f"{review.slate}.jsonl").read_bytes() == original
    rendered = review.call("main-a", "render", review.slate, "--dir", str(review.root / "main-a" / "slates"), route=CONVERGE)
    assert rendered["cancellation"] == {key: value for key, value in aborted.items() if key != "next"}
    assert "coverage: incomplete" in rendered["markdown"]
    review.call("main-a", "gate", review.slate, "--dir", str(review.root / "main-a" / "slates"),
                route=CONVERGE, error="aborted")
    newer = review.open()
    assert newer["slate"] != review.slate
    snapshot = files(review)
    assert review.call("main-a", "abort", review.slate, "--reason", "Retry", route=CONVERGE) == aborted
    review.call("main-a", "act", "--input", "-", participant="finder", route=CONVERGE,
                body=batch_body(assignment, [review.action(assignment, "find-run")]),
                error="active slate")
    review.call("main-a", "complete", assignment["assignment_id"], participant="finder", error="canceled")
    assert files(review) == snapshot
    assert state(review)["active_slate"] == newer["slate"]
    assert review.poll("finder")["message_id"] == message["message_id"]


@pytest.mark.parametrize("failure", ["wrong-seat", "blank", "invalid-ledger"])
def test_abort_refusals_leave_workflow_files_unchanged(coordination, failure):
    review = Review(coordination)
    review.poll("finder")
    kwargs = {}
    reason = "Stop the visit"
    if failure == "wrong-seat":
        kwargs["participant"] = "finder"
        error = "main"
    elif failure == "blank":
        reason, error = "  ", "nonempty reason"
    else:
        path = review.root / "main-a" / "slates" / f"{review.slate}.jsonl"
        path.write_text(path.read_text() + '{"event":"not-an-event"}\n')
        error = "event"
    before = files(review)
    review.call("main-a", "abort", review.slate, "--reason", reason, route=CONVERGE, error=error, **kwargs)
    assert files(review) == before


def test_ordinary_finish_keeps_coverage_and_assignment_checks(coordination):
    review = Review(coordination)
    review.poll("finder")
    before = files(review)
    review.call("main-a", "finish", route=CONVERGE, error="finish claim work")
    assert files(review) == before


def finish_visit(review):
    result = review.call("main-a", "poll")
    while result.get("kind") in {"result", "message", "blocked"}:
        result = review.call("main-a", "poll", "--ack", result["message_id"])
    assert result["work"]["phase"] == "cutoff", result
    review.act(None, result, review.action(result, "cutoff"))
    review.call("main-a", "finish", route=CONVERGE)


@pytest.mark.parametrize("decision", ["withdrawal", "verdict"])
@pytest.mark.parametrize("completed", [False, True])
def test_correction_starts_fresh_checks_and_preserves_recorded_decision(coordination, decision, completed):
    from .test_converge_decisions import CHECK

    review = Review(coordination, mode="claim")
    review.file()
    review.attack()
    assignment = review.poll("finder")
    if decision == "withdrawal":
        review.act("finder", assignment, review.action(assignment, "reply", stance="withdraw"))
        owner = "finder"
    else:
        review.reply("rebut")
        assignment = review.poll("r1")
        review.act("r1", assignment, review.action(assignment, "verdict", verdict="accept-reply"))
        owner = "r1"
    if decision == "verdict":
        changed = {**review.action(assignment, "verdict", verdict="accept-reply"), "verdict": "reject-reply",
                   "evidence": "The saved verdict was a mistake"}
        refusal = review.call("main-a", "act", "--input", "-", participant=owner, route=CONVERGE,
                              body=batch_body(assignment, [changed]), error="report the recorded mistake to main")
        next_step = json.loads(refusal)["error"]["next"]
        assert next_step.startswith("report the recorded mistake")
        assert review.slate in next_step and "main" in next_step
    recovery = review.call("main-a", "status", "--full", route=CONVERGE)["decision_recovery"]
    assert "--corrects " + review.slate in recovery["command"]
    assert recovery["inputs"]["mode"] == "claim"
    assert recovery["inputs"]["lenses"] == ["claims"]
    # An active source must first finish or abort. Refusal must not write a new ledger.
    before = files(review)
    review.open("--corrects", review.slate, "--correction-reason", "The recorded decision was mistaken",
                error="finish")
    assert files(review) == before
    if completed:
        finish_visit(review)
    else:
        review.call("main-a", "abort", review.slate, "--reason", "Replace the mistaken visit", route=CONVERGE)
    source_path = review.root / "main-a" / "slates" / f"{review.slate}.jsonl"
    source_bytes = source_path.read_bytes()
    source_record = state(review)["slates"][review.slate]
    source_assignments = {key for key, row in state(review)["assignments"].items() if row.get("slate") == review.slate}
    correction = review.open("--corrects", review.slate, "--correction-reason", "The recorded decision was mistaken")
    link = {"slate": review.slate, "reason": "The recorded decision was mistaken"}
    assert correction["correction"] == link
    assert correction["slate"] != review.slate
    fresh_path = review.root / "main-a" / "slates" / f"{correction['slate']}.jsonl"
    assert len(fresh_path.read_text().splitlines()) == 1
    assert json.loads(fresh_path.read_text())["correction"] == link
    assignment = review.poll("finder")
    assert assignment["slate"] == correction["slate"]
    assert assignment["work"]["correction"] == link
    assert assignment["assignment_id"] not in source_assignments
    review.file()
    if decision == "withdrawal":
        for fresh_eye in (False, True):
            work = review.poll("r1")
            batch = []
            for row in assignment_actions(work):
                if row["input"]["action"] == "no-refutation":
                    checks = [{**item, **CHECK, **({"angle": "return ownership"} if fresh_eye else {})}
                              for item in row["input"]["checks"]]
                    batch.append({**row["input"], "checks": checks, **({"last": True} if fresh_eye else {})})
            review.act("r1", work, *batch)
        expected = "upheld"
    else:
        review.attack()
        corrected = review.reply("withdraw")
        assert corrected["claims"][0]["status"] == "killed"
        expected = "refuted"
    finish_visit(review)
    corrected_status = review.call("main-a", "status", correction["slate"],
                                   "--dir", str(review.root / "main-a" / "slates"), route=CONVERGE)
    assert corrected_status["claims"][0]["result"] == expected
    assert review.call("main-a", "gate", correction["slate"], "--dir", str(review.root / "main-a" / "slates"),
                       route=CONVERGE)["ok"]
    rendered = review.call("main-a", "render", correction["slate"], "--dir", str(review.root / "main-a" / "slates"),
                           route=CONVERGE)
    assert review.slate in rendered["markdown"]
    assert "The recorded decision was mistaken" in rendered["markdown"]
    assert source_path.read_bytes() == source_bytes
    assert state(review)["slates"][review.slate] == source_record


@pytest.mark.parametrize("failure", ["blank", "mode", "lenses", "wrong-seat", "invalid-ledger"])
def test_correction_refusals_preserve_workflow_files(coordination, failure):
    review = Review(coordination)
    review.file()
    review.call("main-a", "abort", review.slate, "--reason", "Stop this visit", route=CONVERGE)
    reason = "Correct the decision"
    kwargs = {}
    if failure == "blank":
        reason, error = "  ", "nonempty"
    elif failure == "mode":
        review.mode, error = "claim", "mode"
    elif failure == "lenses":
        error = "lenses"
    elif failure == "wrong-seat":
        kwargs["participant"], error = "finder", "participant has no seat"
    else:
        source = review.root / "main-a" / "slates" / f"{review.slate}.jsonl"
        source.write_text(source.read_text() + '{"event":"not-an-event"}\n')
        error = "event"
    before = files(review)
    if failure == "lenses":
        review.call("main-a", "init", "--lenses", "another", "--corrects", review.slate,
                    "--correction-reason", reason, route=CONVERGE, error=error)
    else:
        review.open("--corrects", review.slate, "--correction-reason", reason, error=error, **kwargs)
    assert files(review) == before


def test_abort_retires_unread_results_from_completed_source_assignments(coordination):
    review = Review(coordination)
    review.file(reply="Check the caller before closing")
    pending = review.poll("r1")
    before = state(review)
    [completed] = [row for row in before["assignments"].values() if row["status"] == "complete"]
    [result] = [row for row in before["deliveries"] if row["body"].get("kind") == "result"]
    assert not result["ack"]
    review.call("main-a", "abort", review.slate, "--reason", "End the source visit", route=CONVERGE)
    after = state(review)
    assert after["assignments"][completed["assignment_id"]] == completed
    assert after["assignments"][pending["assignment_id"]]["status"] == "canceled"
    assert next(row for row in after["deliveries"] if row["body"]["message_id"] == result["body"]["message_id"])["ack"]


def test_coordinated_status_has_no_plan_in_json_or_prose(coordination):
    review = Review(coordination)
    review.file()
    directory = str(review.root / "main-a" / "slates")
    status = review.call("main-a", "status", review.slate, "--dir", directory, route=CONVERGE)
    assert status["phase"] == "attack"
    assert "plan" not in status
    prose = review.call("main-a", "status", review.slate, "--dir", directory, route=CONVERGE, prose=True)
    assert prose.startswith("SLATE ")
    assert not [line for line in prose.splitlines() if line.startswith("PLAN")]


@pytest.mark.parametrize("with_claim", [False, True])
def test_aborted_status_has_no_old_work_and_late_main_writes_refuse(coordination, with_claim):
    review = Review(coordination)
    if with_claim:
        review.file()
    else:
        assignment = review.poll("finder")
        review.act("finder", assignment, *[
            {**row["input"], "tell": "Read the empty fixture", "searches": "Read the fixture",
             "positive_control": "The assignment exists", "result": "none"}
            for row in assignment_actions(assignment) if row["input"]["action"] == "find-run"])
    review.call("main-a", "abort", review.slate, "--reason", "End the incomplete visit", route=CONVERGE)
    directory = str(review.root / "main-a" / "slates")
    before = files(review)
    status = review.call("main-a", "status", review.slate, "--dir", directory, route=CONVERGE)
    assert status["cancellation"]["status"] == "aborted"
    assert status["phase"] == "aborted"
    assert "plan" not in status
    assert status.get("ready", []) == []
    assert " init " in status["next"] and "--corrects " + review.slate in status["next"]
    gate = review.call("main-a", "gate", review.slate, "--dir", directory, route=CONVERGE, error="aborted")
    assert " init " in json.loads(gate)["next"]
    for extra in ((), ("--dir", directory)):
        refused = review.call("main-a", "cutoff", review.slate, *extra, route=CONVERGE, error="aborted")
        assert "--corrects " + review.slate in json.loads(refused)["error"]["next"]
        assert files(review) == before
    refused = review.call("main-a", "fix-check", review.slate, "--claim", "F001", "--outcome", "fail",
                          "--evidence", "The source was canceled", route=CONVERGE, error="aborted")
    assert "--corrects " + review.slate in json.loads(refused)["error"]["next"]
    assert files(review) == before
    review.open()
    review.call("main-a", "cutoff", review.slate, route=CONVERGE, error="aborted")
    assert (review.root / "main-a" / "slates" / f"{review.slate}.jsonl").read_bytes() == next(
        value for path, value in before.items() if path == f"slates/{review.slate}.jsonl")


def test_recorded_mistake_and_stale_input_refusals_keep_distinct_next_steps(coordination):
    review = Review(coordination)
    review.file()
    review.attack()
    review.reply("rebut")
    assignment = review.poll("r1")
    action = review.action(assignment, "verdict", verdict="accept-reply")
    review.act("r1", assignment, action)
    before = files(review)
    changed = {**action, "verdict": "reject-reply", "evidence": "The verdict was mistaken"}
    recorded = review.call("main-a", "act", "--input", "-", participant="r1", route=CONVERGE,
                           body=batch_body(assignment, [changed]), error="report the recorded mistake")
    assert json.loads(recorded)["error"]["next"].startswith("report the recorded mistake to main")
    assert review.slate in json.loads(recorded)["error"]["next"]
    assert files(review) == before
    stale = review.call("main-a", "act", "--input", "-", participant="r1", route=CONVERGE,
                        body=batch_body(assignment, [{**changed, "context": {"phase": "find"}}]), error="expects")
    assert json.loads(stale)["error"]["next"].startswith("refresh the current work:")
    assert files(review) == before


@pytest.mark.parametrize("decision", ["withdrawal", "verdict"])
def test_status_recovery_needs_a_recorded_decision_and_stays_conditional(coordination, decision):
    review = Review(coordination)
    fresh = review.call("main-a", "status", route=CONVERGE)
    assert "decision_recovery" not in fresh
    prose = review.call("main-a", "status", route=CONVERGE, prose=True)
    assert "DECISION RECOVERY:" not in prose
    review.file()
    review.attack()
    assert "decision_recovery" not in review.call("main-a", "status", route=CONVERGE)
    if decision == "withdrawal":
        review.reply("withdraw")
    else:
        review.reply("rebut")
        review.verdict("accept-reply")
    status = review.call("main-a", "status", route=CONVERGE)
    recovery = status["decision_recovery"]
    assert "inputs" not in recovery
    assert recovery["before"].startswith("if ")
    for value in ("recorded", "reply", "verdict", "mistaken"):
        assert value in recovery["before"]
    assert "--corrects " + review.slate in recovery["command"]
    prose = review.call("main-a", "status", route=CONVERGE, prose=True)
    assert "DECISION RECOVERY: " + recovery["before"] in prose
    assert prose.rstrip().endswith("next: " + status["next"])


def test_completed_source_cutoff_uses_main_authority_without_assignment(coordination):
    review = Review(coordination)
    assignment = review.poll("finder")
    review.act("finder", assignment, *[
        {**row["input"], "tell": "Read the caller", "searches": "Read the source",
         "positive_control": "Read the control", "result": "none"}
        for row in assignment_actions(assignment) if row["input"]["action"] == "find-run"])
    finish_visit(review)
    before = state(review)
    assert before["active_slate"] is None
    result = review.call("main-a", "cutoff", review.slate, route=CONVERGE)
    assert "seq" in result
    after = state(review)
    assert after["assignments"] == before["assignments"]
    assert after["active_slate"] is None
