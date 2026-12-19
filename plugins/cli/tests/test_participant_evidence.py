from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from bootgear_cli import coordination, participant_evidence


@pytest.fixture(params=["claude", "codex", "pi"])
def participants(request, tmp_path):
    host = request.param
    root = tmp_path / "coordination"
    main = coordination.Caller(root, "root", host, None)
    coordination.initialize(main, coordination.DEFAULT_TIMEOUT)
    with coordination.transaction(main) as store:
        invitation = coordination.reserve(store, "child", "native_subagent")["invitation"]
    child = coordination.Caller(root, "root", host, "agent-1")
    coordination.join(child, invitation, coordination.DEFAULT_TIMEOUT)
    return root, main, child, coordination.observe(main)


def test_tool_activity_and_liveness_are_separate_and_scoped_to_agent_id(participants):
    _root, _main, _child, store = participants
    participant_evidence.record_hook_event(store, store.state["seats"]["main"]["occupant"]["host"], {
        "session_id": "root", "hook_event_name": "PreToolUse", "agent_id": "agent-1",
        "tool_name": "Read", "tool_use_id": "read-1",
    })

    status = participant_evidence.read_all(store)["participants"]
    assert status["child"]["activeness"] == "active"
    assert status["child"]["liveness"] == "live"
    assert status["main"]["activeness"] == "unknown"


def test_root_tool_activity_maps_by_session_id(participants):
    _root, _main, _child, store = participants
    host = store.state["seats"]["main"]["occupant"]["host"]
    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "hook_event_name": "PreToolUse", "tool_name": "Read",
        "tool_use_id": "root-read",
    })

    status = participant_evidence.read_all(store)["participants"]

    assert status["main"]["activeness"] == "active"
    assert status["main"]["liveness"] == "live"
    assert status["child"]["activeness"] == "unknown"


def test_recent_root_work_stays_active_for_120_seconds(participants, monkeypatch):
    _root, _main, _child, store = participants
    host = store.state["seats"]["main"]["occupant"]["host"]
    now = time.time()
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now)
    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "hook_event_name": "PostToolUse", "tool_name": "Read",
        "tool_use_id": "root-read-completed",
    })
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now + 119.5)
    status = participant_evidence.read_all(store)["participants"]["main"]
    assert status["activeness"] == "active"
    assert status["liveness"] == "live"
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now + 120)
    status = participant_evidence.read_all(store)["participants"]["main"]
    assert status["activeness"] == "inactive"
    assert status["liveness"] == "not-live"


def test_root_stop_ends_earlier_tool_activity(participants):
    _root, _main, _child, store = participants
    host = store.state["seats"]["main"]["occupant"]["host"]
    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "hook_event_name": "PreToolUse", "tool_name": "Bash",
        "tool_use_id": "root-long-tool",
    })
    assert participant_evidence.read_all(store)["participants"]["main"]["activeness"] == "active"

    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "hook_event_name": "Stop",
    })
    status = participant_evidence.read_all(store)["participants"]["main"]

    assert status["activeness"] == "inactive"
    assert status["liveness"] == "not-live"


def test_child_lifecycle_and_later_activity_use_agent_id(participants):
    _root, _main, _child, store = participants
    host = store.state["seats"]["main"]["occupant"]["host"]
    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "agent_id": "agent-1", "hook_event_name": "SubagentStart",
    })
    assert participant_evidence.read_all(store)["participants"]["child"]["activeness"] == "active"

    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "agent_id": "agent-1", "hook_event_name": "SubagentStop",
    })
    status = participant_evidence.read_all(store)["participants"]
    assert status["child"]["activeness"] == "inactive"
    assert status["main"]["activeness"] == "unknown"

    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "agent_id": "agent-1", "hook_event_name": "PreToolUse",
        "tool_name": "Read", "tool_use_id": "child-read-after-stop",
    })
    assert participant_evidence.read_all(store)["participants"]["child"]["activeness"] == "active"


def test_codex_model_request_events_count_as_child_activity(participants):
    _root, _main, _child, store = participants
    host = store.state["seats"]["main"]["occupant"]["host"]
    if host != "codex":
        pytest.skip("Codex exposes model-request hooks")

    for event in ("PreModelRequest", "PostModelRequest"):
        participant_evidence.record_hook_event(store, host, {
            "session_id": "root", "agent_id": "agent-1", "hook_event_name": event,
        })
        status = participant_evidence.read_all(store)["participants"]
        assert status["child"]["activeness"] == "active"
        assert status["main"]["activeness"] == "unknown"


def test_pending_stays_separate_from_liveness_and_activeness(participants):
    _root, main, _child, _store = participants
    with coordination.transaction(main) as store:
        coordination._assign_from_plan(store, "child", "main", "Start the review",
                                       request_key="pending-review")
    current = coordination.observe(main)
    assert current is not None

    status = participant_evidence.read_all(current)["participants"]["child"]

    assert status["pending"] is True
    assert status["liveness"] == "unknown"
    assert status["activeness"] == "unknown"


def test_model_request_stays_active_until_post_event(participants, monkeypatch):
    _root, _main, _child, store = participants
    host = store.state["seats"]["main"]["occupant"]["host"]
    if host != "codex":
        pytest.skip("Codex exposes model-request hooks")
    now = time.time()
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now)
    event = {"session_id": "root", "agent_id": "agent-1", "hook_event_name": "PreModelRequest",
             "request_id": "model-1"}
    participant_evidence.record_hook_event(store, host, event)
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now + 150)
    status = participant_evidence.read_all(store)["participants"]["child"]
    assert status["activeness"] == "active"
    assert status["liveness"] == "live"
    participant_evidence.record_hook_event(store, host, {**event, "hook_event_name": "PostModelRequest"})
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now + 300)
    assert participant_evidence.read_all(store)["participants"]["child"]["activeness"] == "inactive"


def test_child_tool_after_join_expires_until_native_refresh(participants, monkeypatch):
    _root, _main, _child, store = participants
    host = store.state["seats"]["main"]["occupant"]["host"]
    now = time.time()
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now)
    event = {"session_id": "root", "agent_id": "agent-1", "hook_event_name": "PostToolUse",
             "tool_name": "Bash", "tool_use_id": "join-command"}
    participant_evidence.record_hook_event(store, host, event)
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now + 150)
    assert participant_evidence.read_all(store)["participants"]["child"]["activeness"] == "unknown"
    participant_evidence.record_hook_event(store, host, {**event, "hook_event_name": "SubagentStop"})
    assert participant_evidence.read_all(store)["participants"]["child"]["activeness"] == "inactive"


def test_root_model_completion_keeps_another_request_active(participants, monkeypatch):
    _root, _main, _child, store = participants
    host = store.state["seats"]["main"]["occupant"]["host"]
    if host != "codex":
        pytest.skip("Codex exposes model-request hooks")
    now = time.time()
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now)
    event = {"session_id": "root", "hook_event_name": "PreModelRequest", "request_id": "model-1"}
    participant_evidence.record_hook_event(store, host, event)
    participant_evidence.record_hook_event(store, host, {**event, "request_id": "compaction"})
    participant_evidence.record_hook_event(store, host, {**event, "hook_event_name": "PostModelRequest"})
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now + 150)
    assert participant_evidence.read_all(store)["participants"]["main"]["activeness"] == "active"
    participant_evidence.record_hook_event(store, host, {**event, "hook_event_name": "Stop"})
    assert participant_evidence.read_all(store)["participants"]["main"]["activeness"] == "inactive"


def test_poll_lease_expires_at_one_second_without_changing_the_index(participants, monkeypatch):
    _root, _main, _child, store = participants
    index = store.path / "store.json"
    before = index.read_bytes()
    now = time.time()
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now)
    participant_evidence.start_poll(store, "lease-1")
    assert index.read_bytes() == before
    assert participant_evidence.read_all(store)["participants"]["main"]["activeness"] == "active"

    monkeypatch.setattr(participant_evidence.time, "time", lambda: now + 1)
    assert participant_evidence.read_all(store)["participants"]["main"]["activeness"] == "inactive"
    assert index.read_bytes() == before


def test_heartbeat_and_restart_grace_live_outside_the_index(participants, monkeypatch):
    _root, _main, _child, store = participants
    index = store.path / "store.json"
    before = index.read_bytes()
    now = time.time()
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now)
    participant_evidence.write_heartbeat(store, restarting=True)

    status = participant_evidence.read_all(store)["participants"]["main"]
    assert status["liveness"] == "not-live"
    assert status["restart_until"] == now + coordination.RESTART_GRACE
    assert index.read_bytes() == before


def test_heartbeat_command_does_not_mark_the_participant_active(participants):
    _root, _main, _child, store = participants
    host = store.state["seats"]["main"]["occupant"]["host"]
    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "hook_event_name": "PreToolUse", "agent_id": None,
        "tool_name": "Bash",
        "tool_input": {"command": "gear --host claude cli coordination heartbeat --wait 6180"},
        "tool_use_id": "heartbeat-1",
    })

    assert participant_evidence.read_all(store)["participants"]["main"]["activeness"] == "unknown"


def test_subagent_lifecycle_event_without_agent_id_does_not_mark_root_active(participants):
    _root, _main, _child, store = participants
    host = store.state["seats"]["main"]["occupant"]["host"]
    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "hook_event_name": "SubagentStart",
    })

    assert participant_evidence.read_all(store)["participants"]["main"]["activeness"] == "unknown"
    assert participant_evidence.read_all(store)["participants"]["child"]["activeness"] == "unknown"


def test_stale_generation_evidence_does_not_mark_replacement_live(participants):
    _root, _main, child, store = participants
    participant_evidence.record_hook_event(store, child.host, {
        "session_id": "root", "hook_event_name": "PreToolUse", "agent_id": "agent-1",
        "tool_name": "Read", "tool_use_id": "read-1",
    })
    with coordination.transaction(_main) as main_store:
        main_store.state["seats"]["child"]["generation"] += 1
    replaced = coordination.observe(_main)

    assert participant_evidence.read_all(replaced)["participants"]["child"]["liveness"] == "unknown"


def test_unreadable_main_evidence_keeps_other_participant_statuses(participants, monkeypatch):
    _root, _main, _child, store = participants
    host = store.state["seats"]["main"]["occupant"]["host"]
    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "hook_event_name": "PostToolUse", "agent_id": "agent-1",
        "tool_name": "Read", "tool_use_id": "child-read",
    })
    main_identity = store.state["seats"]["main"]["occupant"]
    original_load = participant_evidence._load

    def unreadable(path, identity, generation):
        if identity == main_identity:
            raise PermissionError("participant evidence is unreadable")
        return original_load(path, identity, generation)

    monkeypatch.setattr(participant_evidence, "_load", unreadable)

    status = participant_evidence.read_all(store)["participants"]

    assert status["main"]["liveness"] == "unknown"
    assert "unreadable" in status["main"]["diagnostic"]
    assert status["child"]["activeness"] == "active"
