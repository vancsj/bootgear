"""Test host status refreshes through participant evidence."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from bootgear_cli import (
    coordination,
    coordination_discovery,
    coordination_report,
    native_activity,
    participant_evidence,
)

STATUS_TOOLS = {"claude": "ListAgents", "codex": "collaboration.list_agents", "pi": "bootgear_worker_status"}


@pytest.fixture(params=list(STATUS_TOOLS))
def participants(request, tmp_path):
    host = request.param
    root = tmp_path / "coordination"
    main = coordination.Caller(root, "root", host, None)
    coordination.initialize(main, coordination.DEFAULT_TIMEOUT)
    with coordination.transaction(main) as store:
        invitation = coordination.reserve(store, "child", "native_subagent")["invitation"]
    child = coordination.Caller(root, "root", host, "agent-1")
    coordination.join(child, invitation, coordination.DEFAULT_TIMEOUT)
    main_store = coordination.observe(main)
    assert main_store is not None
    return root, host, main, child, main_store


def _status_event(host: str, event: str, response: object | None = None) -> dict:
    tool = STATUS_TOOLS[host]
    value: dict[str, object] = {"session_id": "root", "hook_event_name": event, "tool_name": tool,
                                "tool_use_id": "refresh-1"}
    if response is not None:
        value["tool_response"] = response
    return value


@pytest.mark.parametrize("participants,state", [
    ("claude", "running"), ("pi", "running"), ("codex", "running"),
    ("codex", {"completed": None}), ("codex", {"errored": "failed"}),
    ("codex", "shutdown"), ("codex", "not_found"), ("codex", "interrupted"),
], indirect=["participants"])
def test_status_refresh_uses_hook_ids_and_keeps_evidence_out_of_the_index(participants, state):
    root, host, _main, _child, store = participants
    index = (root / "root" / "store.json").read_bytes()
    if host == "codex":
        key = store.state["seats"]["child"]["bound_invitation"]
        native_activity.collect(store, host, {
            "session_id": "root", "hook_event_name": "PostToolUse", "tool_name": "spawn_agent",
            "tool_input": {"message": f"First run gear cli coordination join root/{key}\nThen poll."},
            "tool_response": '{"task_name":"/root/reviewer"}'}, time.monotonic() + 3)
    native_activity.collect(store, host, _status_event(host, "PreToolUse"), time.monotonic() + 3)
    row = {"id": "agent-1", "status": state}
    response = ({"sections": [{"kind": "subagents", "total": 1, "rows": [row]}]} if host == "claude" else
                {"workers": [row]} if host == "pi" else
                {"agents": [{"agent_name": "/root/reviewer", "agent_status": state}]})
    native_activity.collect(store, host, _status_event(host, "PostToolUse", response), time.monotonic() + 3)
    status = participant_evidence.read_all(store)["participants"]["child"]
    assert status["native_status"] == ("running" if state == "running" else "ended")
    assert status["liveness"] == ("live" if state == "running" else "not-live")
    assert status["activeness"] == ("active" if state == "running" else "inactive")
    assert (root / "root" / "store.json").read_bytes() == index


@pytest.mark.parametrize("reply_after_stop", [False, True], ids=["cached-before-stop", "query-crosses-stop"])
def test_stop_ends_native_running_observations(participants, monkeypatch, reply_after_stop):
    _root, host, _main, _child, store = participants
    now = 100.0
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now)
    response = ({"sections": [{"kind": "subagents",
                               "rows": [{"id": "agent-1", "status": "running"}]}]}
                if host == "claude" else
                {"workers": [{"id": "agent-1", "status": "running"}]} if host == "pi" else
                {"agents": [{"agent_id": "agent-1", "agent_status": "running"}]})
    native_activity.collect(store, host, _status_event(host, "PreToolUse"), time.monotonic() + 3)
    if not reply_after_stop:
        now = 101.0
        native_activity.collect(store, host, _status_event(host, "PostToolUse", response), time.monotonic() + 3)
        assert participant_evidence.read_all(store)["participants"]["child"]["activeness"] == "active"

    now = 102.0
    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "agent_id": "agent-1", "hook_event_name": "SubagentStop",
    })
    if reply_after_stop:
        now = 103.0
        native_activity.collect(store, host, _status_event(host, "PostToolUse", response), time.monotonic() + 3)

    status = participant_evidence.read_all(store)["participants"]["child"]
    assert status["activeness"] == "inactive"
    assert status["liveness"] == "not-live"

    now = 104.0
    native_activity.collect(store, host, _status_event(host, "PreToolUse"), time.monotonic() + 3)
    now = 105.0
    native_activity.collect(store, host, _status_event(host, "PostToolUse", response), time.monotonic() + 3)
    status = participant_evidence.read_all(store)["participants"]["child"]
    assert status["activeness"] == "active"
    assert status["liveness"] == "live"


def test_native_status_uses_lifecycle_or_names_the_host_tool_and_root(participants):
    _root, host, main, _child, store = participants
    with coordination.transaction(main) as current:
        coordination._assign_from_plan(current, "child", "main", "Review the work",
                                       request_key="native-refresh-test")
    store = coordination.observe(main)
    assert store is not None

    result = coordination_report.compute(store, time.monotonic() + 3)

    assert result["status"] == "native-status-refresh"
    assert result["tool"] == STATUS_TOOLS[host]
    assert result["root_id"] == "root"


def test_pi_single_worker_lookup_preserves_other_workers(tmp_path):
    root = tmp_path / "coordination"
    main = coordination.Caller(root, "root", "pi", None)
    coordination.initialize(main, coordination.DEFAULT_TIMEOUT)
    for name in ("r1", "r2"):
        with coordination.transaction(main) as current:
            invitation = coordination.reserve(current, name, "native_subagent")["invitation"]
        coordination.join(coordination.Caller(root, "root", "pi", name), invitation, coordination.DEFAULT_TIMEOUT)
    store = coordination.observe(main)
    assert store is not None
    for names in (["r1", "r2"], ["r2"]):
        response = {"workers": [{"id": name, "status": "running"} for name in names]}
        native_activity.collect(store, "pi", _status_event("pi", "PreToolUse"), time.monotonic() + 3)
        event = _status_event("pi", "PostToolUse", response)
        event["tool_input"] = {"id": "r2"} if len(names) == 1 else {}
        native_activity.collect(store, "pi", event, time.monotonic() + 3)
    assert participant_evidence.read_all(store)["participants"]["r1"]["activeness"] == "active"
@pytest.mark.parametrize("completion", ["PostToolUse", "PostToolUseFailure", "PostModelRequest"])
def test_late_child_completion_does_not_hide_ready_work(participants, monkeypatch, completion):
    _, host, _, _, store = participants
    monkeypatch.setattr(coordination_discovery, "read", lambda *a, **kw: {
        "state": "working", "ready": [{"seat": "child", "subjects": ["cut claim F026"]}]})

    def record(name):
        participant_evidence.record_hook_event(store, host, {
            "session_id": "root", "agent_id": "agent-1", "hook_event_name": name,
            "tool_name": "SubagentHandback", "tool_use_id": "t", "request_id": "r"})

    record("PreModelRequest" if completion == "PostModelRequest" else "PreToolUse")
    record("SubagentStop")
    record(completion)
    report = coordination_report.compute(store, time.monotonic() + 5)
    assert report["status"] == "blocked"
    assert report["blocked"][0]["seat"] == "child"
    record("SubagentStart")
    assert coordination_report.compute(store, time.monotonic() + 5)["status"] == "idle"


def test_expiry_refreshes_unassigned_owner(participants, monkeypatch):
    _, host, _, _, store = participants
    start = time.time()
    monkeypatch.setattr(time, "time", lambda: start)
    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "agent_id": "agent-1", "hook_event_name": "SubagentStart"})
    start += 900
    sample = participant_evidence.read_all(store, pending_seats={"child"})
    assert sample["participants"]["child"]["activeness"] == "unknown"
    assert sample["refreshes"][0]["seats"] == ["child"]
    for status, expected in [("running", "active"), ("ended", "inactive")]:
        participant_evidence.begin_status_refresh(store, "query")
        participant_evidence.finish_status_refresh(store, "query", {"agent-1": status})
        assert participant_evidence.read_all(store)["participants"]["child"]["activeness"] == expected
        start += 900
        if status == "running":
            assert participant_evidence.read_all(store, pending_seats={"child"})["refreshes"]


@pytest.mark.parametrize("status", ["running", None])
def test_stop_supersedes_native_observations_and_cooldown(participants, monkeypatch, status):
    # Test standard R004, R006: Stop closes activity on every host.
    _, host, _, _, store = participants
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    participant_evidence.begin_status_refresh(store, "query")
    participant_evidence.finish_status_refresh(store, "query", {"agent-1": status} if status else {}, "unavailable")
    now += 1
    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "agent_id": "agent-1", "hook_event_name": "SubagentStop"})
    sample = participant_evidence.read_all(store, pending_seats={"child"})
    assert sample["participants"]["child"]["activeness"] == "inactive"
    assert not sample["refreshes"]


@pytest.mark.parametrize("event", ["SubagentStart", "PreToolUse", "PreModelRequest"])
def test_new_turn_invalidates_old_native_result(participants, monkeypatch, event):
    # Test standard R004, R006: old status cannot end a newer turn.
    _, host, _, _, store = participants
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    participant_evidence.begin_status_refresh(store, "query")
    now += 1
    participant_evidence.record_hook_event(store, host, {
        "session_id": "root", "agent_id": "agent-1", "hook_event_name": event,
        "tool_use_id": "work", "request_id": "request"})
    now += 1
    participant_evidence.finish_status_refresh(store, "query", {"agent-1": "ended"})
    assert participant_evidence.read_all(store)["participants"]["child"]["activeness"] == "active"


@pytest.mark.parametrize("refresh", ["failed", "unmatched"])
def test_failed_refresh_respects_cooldown_for_unassigned_work(participants, monkeypatch, refresh):
    # Test standard R004, R006: failure stays unknown without repeated checks.
    if refresh == "unmatched":
        root, host, main, _child, store = participants
        with coordination.transaction(coordination.Caller(root, "root", host, None)) as current:
            coordination._assign_from_plan(current, "child", "main", "Review the work",
                                           request_key="native-unknown-test")
        store = coordination.observe(main)
        assert store is not None
        native_activity.collect(store, host, _status_event(host, "PreToolUse"), time.monotonic() + 3)
        response = ("{\"agents\":[{\"agent_name\":\"/root/agent-1\",\"agent_status\":\"running\"}]}"
                    if host == "codex" else {"workers": [{"id": "other", "status": "running"}]} if host == "pi" else
                    {"sections": [{"kind": "subagents", "total": 1,
                                    "rows": [{"id": "different-agent", "status": "running"}]}]})
        native_activity.collect(store, host, _status_event(host, "PostToolUse", response), time.monotonic() + 3)

        result = coordination_report.compute(store, time.monotonic() + 3)

        assert result["status"] == "unknown"
        assert result["unknown"][0]["seat"] == "child"
        assert "did not identify" in result["unknown"][0]["diagnostic"]
        assert not result.get("refreshes")
        return
    _, host, _, _, store = participants
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    participant_evidence.begin_status_refresh(store, "query")
    participant_evidence.finish_status_refresh(store, "query", {}, "status unavailable")
    now += 299
    sample = participant_evidence.read_all(store, pending_seats={"child"})
    assert sample["participants"]["child"]["activeness"] == "unknown"
    assert "unavailable" in sample["participants"]["child"]["diagnostic"]
    assert not sample["refreshes"]
    now += 1
    refreshes = participant_evidence.read_all(store, pending_seats={"child"})["refreshes"]
    assert refreshes[0]["tool"] == STATUS_TOOLS[host]
