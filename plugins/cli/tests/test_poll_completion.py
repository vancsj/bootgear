"""Terminal reports and host polling controls (test-standard R004, R006)."""
from __future__ import annotations

import fcntl
import sys
from pathlib import Path

import pytest

from .gear_test_support import assignment_actions

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bootgear_cli import clikit, coordination_discovery, participant_evidence
from bootgear_cli import coordination as store_api

from .gear_test_support import batch_body
from .test_converge_decisions import CONVERGE, Review
from .test_coordination import _coordination_event, coordination, include_pi

__all__ = ["coordination"]


def _close_empty(call):
    first = call("main-a", "poll")
    call("main-a", "act", "--input", "-", route=CONVERGE,
         body=batch_body(first, [assignment_actions(first)[0]["input"]]))
    result = call("main-a", "poll")
    return call("main-a", "poll", "--ack", result["message_id"])


@include_pi
def test_disputed_done_wakes_main_and_reopening_restores_work(coordination):
    root, call, host = coordination
    review = Review(coordination)
    review.file()
    review.attack()
    assignment = review.poll("finder")
    replies = [row["input"] for row in assignment_actions(assignment)
               if row["input"]["action"] == "reply" and row["input"]["stance"] == "rebut"]
    review.act("finder", assignment, *[{**value, "evidence": f"Read independent route {value['batch']}"} for value in replies])
    assignment = review.poll("r1")
    verdicts = [row["input"] for row in assignment_actions(assignment)
                if row["input"]["action"] == "verdict" and row["input"]["verdict"] == "reject-reply"]
    review.act("r1", assignment, *[{**value, "evidence": "The caller ignores the value"} for value in verdicts])
    work = call("main-a", "poll")
    while work.get("kind") == "result":
        work = call("main-a", "poll", "--ack", work["message_id"])
    assert work["work"]["phase"] == "cutoff"
    done = _close_empty(call)
    assert done["status"] == "done"
    assert "converged" in done["next"]
    call("main-a", "converged", route=CONVERGE, error="disputed")
    hook = _coordination_event(root, host, "Stop", stop_hook_active=False)
    assert "converged" in str(hook) and "Required main poll" not in str(hook)
    call("main-a", "finish", route=CONVERGE)
    review.open()
    assert call("main-a", "poll")["status"] != "done"


@include_pi
@pytest.mark.parametrize("participant", [None, "finder"])
@pytest.mark.real_gear
def test_stop_reentry_collects_evidence_without_waiting_for_store_lock(coordination, participant):
    root, call, host = coordination
    call("main-a", "init")
    opened = call("main-a", "init", "--refuters", "1", "--lenses", "example", route=CONVERGE)
    finder = next(row for row in opened["participants"] if row["seat"] == "finder")
    call("main-a", "join", finder["invitation"], participant="finder")
    store = store_api.observe(store_api.Caller(root, "main-a", host, None))
    payload = {"session_id": "main-a", "agent_id": participant, "hook_event_name": "PreToolUse",
               "tool_use_id": "request", "tool_name": "Read"}
    participant_evidence.record_hook_event(store, host, payload)
    seat = participant or "main"
    assert participant_evidence.read_all(store)["participants"][seat]["activeness"] == "active"
    with (root / "main-a" / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        assert _coordination_event(root, host, "Stop", stop_hook_active=True, agent_id=participant) == {}
    assert participant_evidence.read_all(store)["participants"][seat]["activeness"] == "inactive"


@pytest.mark.parametrize("coordination", [("pi", "claude")], indirect=True)
def test_managed_pi_stops_at_done_and_resumes_for_delivery(coordination, monkeypatch):
    root, call, host = coordination
    monkeypatch.setenv("BOOTGEAR_PI_MANAGED", "1")
    call("main-a", "init")
    opened = call("main-a", "init", "--refuters", "1", "--no-gap-hunt", "--lenses", "example", route=CONVERGE)
    finder = next(row for row in opened["participants"] if row["seat"] == "finder")
    call("main-a", "join", finder["invitation"], participant="finder")
    assert _close_empty(call)["status"] == "done"
    result = _coordination_event(root, host, "UserPromptSubmit")
    assert result["coordination"]["heartbeat"] is True
    assert result["coordination"]["poll"] is False
    assert "converged" in result["content"]
    call("main-a", "send", "main", "One more check", participant="finder")
    assert _coordination_event(root, host, "UserPromptSubmit")["coordination"]["poll"] is True
    message = call("main-a", "poll")
    assert message["kind"] == "message"
    assert call("main-a", "poll", "--ack", message["message_id"])["status"] == "done"
    call("main-a", "finish", route=CONVERGE)
    call("main-a", "init", "--refuters", "1", "--no-gap-hunt", "--lenses", "example", route=CONVERGE)
    assert _coordination_event(root, host, "UserPromptSubmit")["coordination"]["poll"] is True


@pytest.mark.parametrize("value", [None, [], {}, "unexpected"])
def test_discovery_refuses_invalid_state_without_writes(coordination, value):
    root, call, host = coordination
    call("main-a", "init")
    store = store_api.observe(store_api.Caller(root, "main-a", host, None))
    assert store is not None
    before = (store.path / "store.json").read_bytes()
    with pytest.raises(clikit.Refusal) as invalid:
        coordination_discovery._validate(store, {"state": value, "ready": [], "dependencies": []})
    assert "state" in invalid.value.message
    with pytest.raises(clikit.Refusal) as missing:
        coordination_discovery._validate(store, {"ready": [], "dependencies": []})
    assert "expected state" in missing.value.message
    with pytest.raises(clikit.Refusal) as contradictory:
        coordination_discovery._validate(store, {"state": "done", "ready": [{"seat": "main", "subjects": ["work"]}], "dependencies": []})
    assert "done state" in contradictory.value.message
    assert (store.path / "store.json").read_bytes() == before
