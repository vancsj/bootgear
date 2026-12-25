"""Verified input changes yield retry; stable failures stay visible (test-standard R004, R006)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pytest

from .gear_test_support import assignment_actions

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bootgear_cli import clikit, coordination_cli, coordination_report
from bootgear_cli import coordination as store_api

from .gear_test_support import REPO
from .test_converge_decisions import CHECK, Review
from .test_coordination import coordination

__all__ = ["coordination"]


def setup(fixture, monkeypatch):
    review = Review(fixture)
    assignment = review.poll("finder")
    caller = store_api.Caller(review.root, "main-a", review.host, None)
    monkeypatch.setenv("GEAR_ROOT", str(REPO))
    monkeypatch.setenv("BOOTGEAR_HOST", review.host)
    return review, assignment, caller


def update(review, assignment, number):
    action = {**review.action(assignment, "file"), "loc": f"example.py:{number}",
              "claim": f"Caller {number} returns its value", "trigger": f"Call public route {number}",
              "evidence": "Read the return statement", "tier": "traced"}
    return review.act("finder", assignment, action, complete=False)


@pytest.mark.parametrize("boundary", ["planning", "discovery", "report"])
def test_each_verified_change_yields_retry_then_drives_successive_assignments(coordination, monkeypatch, boundary):
    review, assignment, caller = setup(coordination, monkeypatch)
    real_plan, real_report = store_api._planner, coordination_report.compute
    updates = []

    def change():
        if len(updates) < 2:
            updates.append(update(review, assignment, len(updates) + 1)["claims"][0]["claim"])

    def planner(request, timeout):
        result = real_plan(request, timeout)
        if (boundary == "discovery") == bool(request.get("discover")) and boundary != "report":
            change()
        return result

    def report(*args, **kwargs):
        result = real_report(*args, **kwargs)
        change()
        return result

    monkeypatch.setattr(store_api, "_planner", planner)
    if boundary == "report":
        monkeypatch.setattr(coordination_report, "compute", report)
    for count in (1, 2):
        result = store_api.poll(caller, None)
        assert result["status"] == "retry", result
        assert len(updates) == count
    assert store_api.poll(caller, None)["status"] == "blocked"
    monkeypatch.setattr(store_api, "_planner", real_plan)
    monkeypatch.setattr(coordination_report, "compute", real_report)
    find = review.action(assignment, "find-run")
    review.act("finder", assignment, {**find, **{key: val for key, val in CHECK.items() if key != "evidence"},
                                      "result": updates})
    for fresh in (False, True):
        work = review.poll("r1")
        assert work["kind"] == "assignment"
        batch = []
        for row in assignment_actions(work):
            if row["input"]["action"] == "no-refutation":
                checks = [{**item, **CHECK, **({"angle": "return ownership"} if fresh else {})}
                          for item in row["input"]["checks"]]
                batch.append({**row["input"], "checks": checks, **({"last": True} if fresh else {})})
        review.act("r1", work, *batch)
    cutoff = review.call("main-a", "poll")
    while cutoff.get("kind") == "result":
        cutoff = review.call("main-a", "poll", "--ack", cutoff["message_id"])
    assert "work" in cutoff, cutoff
    assert cutoff["work"]["phase"] == "cutoff"


@pytest.mark.parametrize("new_message", [False, True])
def test_stale_retry_commits_last_ack_and_preserves_new_message_priority(coordination, monkeypatch, new_message):
    review, assignment, caller = setup(coordination, monkeypatch)
    sent = review.call("main-a", "send", "main", "The last message", participant="finder")
    assert review.call("main-a", "poll")["message_id"] == sent["message_id"]
    real_plan = store_api._planner
    newer = []

    def planner(request, timeout):
        result = real_plan(request, timeout)
        if not newer:
            update(review, assignment, 1)
            newer.append(review.call("main-a", "send", "main", "A newer message", participant="finder")
                         if new_message else None)
        return result

    monkeypatch.setattr(store_api, "_planner", planner)
    result = store_api.poll(caller, sent["message_id"])
    if new_message:
        assert result["message_id"] == newer[0]["message_id"]
    else:
        assert result["status"] == "retry"
    store = store_api.observe(caller)
    assert store is not None
    assert next(row for row in store.state["deliveries"] if row["body"]["message_id"] == sent["message_id"])["ack"]


@pytest.mark.parametrize("boundary", ["planning", "discovery"])
@pytest.mark.parametrize("changed", [False, True])
def test_planner_failure_is_retry_only_when_inputs_changed(coordination, monkeypatch, boundary, changed):
    review, assignment, caller = setup(coordination, monkeypatch)
    real_plan = store_api._planner
    calls = []

    def planner(request, timeout):
        if bool(request.get("discover")) == (boundary == "discovery"):
            calls.append(request)
            if changed and len(calls) == 1:
                update(review, assignment, 1)
            raise clikit.Refusal("stable planner diagnostic")
        return real_plan(request, timeout)

    monkeypatch.setattr(store_api, "_planner", planner)
    if changed:
        assert store_api.poll(caller, None)["status"] == "retry"
        assert len(calls) == 1
    elif boundary == "planning":
        with pytest.raises(clikit.Refusal) as failure:
            store_api.poll(caller, None)
        assert failure.value.message == "stable planner diagnostic"
    else:
        result = store_api.poll(caller, None)
        assert "stable planner diagnostic" in result["diagnostics"]


def test_public_wait_and_next_step_handle_retry_for_each_receiving_role(coordination, monkeypatch):
    review, _, caller = setup(coordination, monkeypatch)
    replies = iter([{"status": "retry", "reason": "planning inputs changed"}, {"status": "current-work"}])
    monkeypatch.setattr(store_api, "poll", lambda *_: next(replies))
    args = argparse.Namespace(ack=None, wait=1, timeout=5)
    assert coordination_cli.poll(caller, args.ack, args.wait, args.timeout)["status"] == "current-work"
    retry = {"status": "retry", "reason": "planning inputs changed"}
    monkeypatch.setattr(store_api, "poll", lambda *_: retry)
    args.wait = 0
    assert coordination_cli.poll(caller, args.ack, args.wait, args.timeout) == retry
    native = store_api.Caller(review.root, "main-a", review.host, "finder")
    args.wait = 1
    assert coordination_cli.poll(native, args.ack, args.wait, args.timeout) == retry
    next_step = coordination_cli._next("poll", retry, native)
    assert next_step is not None and "poll" in next_step
    assert "end this idle turn" not in next_step
