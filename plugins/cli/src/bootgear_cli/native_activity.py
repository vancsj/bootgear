"""Collect host hook evidence and refresh native participant status."""

from __future__ import annotations

import json
import re
import time

from bootgear_cli import participant_evidence

STATUS_TOOLS = {
    "claude": {"ListAgents"},
    "codex": {"list_agents", "collaboration.list_agents", "collaborationlist_agents"},
    "pi": {"bootgear_worker_status"},
}
RUNNING = {"running", "active", "working"}
ENDED = {"completed", "failed", "killed", "ended", "stopped"}


def _record_spawn(store, event: dict) -> None:
    """Match the path returned by Codex to the single invitation in the spawn brief."""
    inputs = event.get("tool_input")
    message = inputs.get("message") if isinstance(inputs, dict) else None
    response = event.get("tool_response")
    if isinstance(response, str):
        try:
            response = json.loads(response)
        except ValueError:
            return
    path = response.get("task_name") if isinstance(response, dict) else None
    if not isinstance(message, str) or not isinstance(path, str) or not path.startswith("/"):
        return
    keys = set(re.findall(rf"\bcoordination\s+join\s+{re.escape(store.path.name)}/([a-f0-9]{{8}})\b", message))
    if len(keys) != 1:
        return
    key = keys.pop()
    if not any(key in {row.get("invitation"), row.get("bound_invitation")} for row in store.state["seats"].values()):
        return
    identity, generation = participant_evidence._binding(store, "main")

    def update(value, _now):
        paths = value.setdefault("native_paths", {})
        # Different launches with the same invitation cannot identify the winner.
        if paths.setdefault(key, path) != path:
            paths[key] = None

    participant_evidence._update(store.path, identity, generation, update)


def _decode(host: str, response: object) -> dict[str, str]:
    if isinstance(response, str):
        response = json.loads(response)
    if not isinstance(response, dict):
        raise TypeError("native status result is not an object")
    if host == "pi":
        rows = response.get("workers")
        if not isinstance(rows, list):
            raise ValueError("Pi worker status lacks workers")
        state_key = "status"
    elif host == "claude":
        sections = response.get("sections")
        if not isinstance(sections, list):
            raise ValueError("ListAgents result lacks structured sections")
        matching = [section for section in sections if isinstance(section, dict)
                    and section.get("kind") == "subagents"]
        if not matching:
            raise ValueError("ListAgents result lacks a subagents section")
        rows = []
        for section in matching:
            values = section.get("rows")
            if not isinstance(values, list):
                raise TypeError("ListAgents subagents result lacks rows")
            rows.extend(values)
        state_key = "status"
    else:
        rows = response.get("agents")
        if not isinstance(rows, list):
            raise ValueError("Codex list_agents result lacks agents")
        state_key = "agent_status"

    statuses = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        participant = row.get("agent_id") or row.get("id") or row.get("thread_id")
        if host == "codex" and not participant:
            participant = row.get("agent_name")
        state = row.get(state_key)
        if host == "codex" and isinstance(state, dict) and len(state) == 1:
            state = next(iter(state))
            if state not in {"completed", "errored"}:
                continue
        if not isinstance(participant, str) or not participant or not isinstance(state, str):
            continue
        normalized = state.lower()
        # The Pi pool reports idle only while role obligations remain open.
        if normalized in RUNNING or host == "pi" and normalized in {"waiting", "idle"}:
            statuses[participant] = "running"
        elif (normalized in ENDED or host == "pi" and normalized == "aborted"
              or host == "codex" and normalized in {"errored", "shutdown", "not_found", "interrupted"}):
            statuses[participant] = "ended"
    return statuses


def collect(store, host: str, event: dict, deadline: float) -> None:
    if time.monotonic() >= deadline:
        raise TimeoutError("participant evidence deadline expired")
    participant_evidence.record_hook_event(store, host, event)
    if host == "pi" and event.get("hook_event_name") == "NativeStatus":
        participant_evidence.begin_status_refresh(store, "pi-lifecycle")
        statuses = _decode(host, event.get("tool_response"))
        participant_evidence.finish_status_refresh(store, "pi-lifecycle", statuses, "")
        for participant, status in statuses.items():
            participant_evidence.record_hook_event(store, host, {
                "session_id": event.get("session_id"), "agent_id": participant,
                "hook_event_name": "SubagentStart" if status == "running" else "SubagentStop"})
        return
    tool = event.get("tool_name")
    if (host == "codex" and store.seat == "main" and not event.get("agent_id")
            and event.get("hook_event_name") == "PostToolUse"
            and tool in {"spawn_agent", "collaboration.spawn_agent", "collaborationspawn_agent"}):
        _record_spawn(store, event)
        return
    if tool not in STATUS_TOOLS.get(host, set()) or event.get("agent_id"):
        return
    event_name = event.get("hook_event_name")
    tool_use_id = event.get("tool_use_id")
    if event_name == "PreToolUse":
        participant_evidence.begin_status_refresh(store, tool_use_id)
    elif event_name in {"PostToolUse", "PostToolUseFailure"}:
        diagnostic = event.get("error") or ""
        statuses = {}
        if event_name == "PostToolUse":
            try:
                statuses = _decode(host, event.get("tool_response"))
                if not statuses:
                    diagnostic = "native status result did not identify participants"
            except (TypeError, ValueError) as error:
                diagnostic = str(error)
        inputs = event.get("tool_input")
        target = inputs.get("id") if host == "pi" and isinstance(inputs, dict) else None
        participant_evidence.finish_status_refresh(store, tool_use_id, statuses, diagnostic,
                                                   participant=target if isinstance(target, str) else None)


def read_all(store, deadline: float | None = None, *, pending_seats: set[str] | None = None) -> dict:
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("participant evidence deadline expired")
    return participant_evidence.read_all(store, pending_seats=pending_seats)
