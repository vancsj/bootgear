"""Test host status refreshes through participant evidence."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from bootgear_cli import (
    coordination,
    coordination_report,
    native_activity,
    participant_evidence,
)


@pytest.fixture(params=["claude", "codex"])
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
    tool = "ListAgents" if host == "claude" else "collaboration.list_agents"
    value: dict[str, object] = {"session_id": "root", "hook_event_name": event, "tool_name": tool,
                                "tool_use_id": "refresh-1"}
    if response is not None:
        value["tool_response"] = response
    return value


def test_status_refresh_uses_hook_ids_and_keeps_evidence_out_of_the_index(participants):
    root, host, _main, _child, store = participants
    index = (root / "root" / "store.json").read_bytes()
    native_activity.collect(store, host, _status_event(host, "PreToolUse"), time.monotonic() + 3)
    response = ({"sections": [{"kind": "subagents", "total": 1,
                                "rows": [{"id": "agent-1", "status": "running"}]}]}
                if host == "claude" else
                {"agents": [{"agent_id": "agent-1", "agent_status": "running"}]})
    native_activity.collect(store, host, _status_event(host, "PostToolUse", response), time.monotonic() + 3)

    status = participant_evidence.read_all(store)["participants"]["child"]
    assert status["liveness"] == "live"
    assert status["activeness"] == "active"
    assert (root / "root" / "store.json").read_bytes() == index


@pytest.mark.parametrize("reply_after_stop", [False, True], ids=["cached-before-stop", "query-crosses-stop"])
def test_stop_ends_native_running_observations(participants, monkeypatch, reply_after_stop):
    _root, host, _main, _child, store = participants
    now = 100.0
    monkeypatch.setattr(participant_evidence.time, "time", lambda: now)
    response = ({"sections": [{"kind": "subagents",
                               "rows": [{"id": "agent-1", "status": "running"}]}]}
                if host == "claude" else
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


def test_native_status_refresh_names_the_host_tool_and_root(participants):
    _root, host, main, _child, store = participants
    with coordination.transaction(main) as current:
        coordination._assign_from_plan(current, "child", "main", "Review the work",
                                       request_key="native-refresh-test")
    store = coordination.observe(main)
    assert store is not None

    result = coordination_report.compute(store, time.monotonic() + 3)

    assert result["status"] == "native-status-refresh"
    assert result["tool"] == ("ListAgents" if host == "claude" else "collaboration.list_agents")
    assert result["root_id"] == "root"


def test_unmatched_native_refresh_stays_unknown_after_one_check(participants):
    root, host, main, _child, store = participants
    with coordination.transaction(coordination.Caller(root, "root", host, None)) as current:
        coordination._assign_from_plan(current, "child", "main", "Review the work",
                                       request_key="native-unknown-test")
    store = coordination.observe(main)
    assert store is not None
    native_activity.collect(store, host, _status_event(host, "PreToolUse"), time.monotonic() + 3)
    response = ("{\"agents\":[{\"agent_name\":\"/root/agent-1\",\"agent_status\":\"running\"}]}"
                if host == "codex" else
                {"sections": [{"kind": "subagents", "total": 1,
                                "rows": [{"id": "different-agent", "status": "running"}]}]})
    native_activity.collect(store, host, _status_event(host, "PostToolUse", response), time.monotonic() + 3)

    result = coordination_report.compute(store, time.monotonic() + 3)

    assert result["status"] == "unknown"
    assert result["unknown"][0]["seat"] == "child"
    assert "did not identify" in result["unknown"][0]["diagnostic"]
    assert not result.get("refreshes")
