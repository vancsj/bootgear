#!/usr/bin/env python3
"""Keep paired advisors listening and report missing heartbeats."""

from __future__ import annotations

import json
import sys
import time

from bootgear_cli import clikit, coordination, participant_evidence


def main() -> None:
    if clikit.event_help("advisor", "hook", "stdin JSON from a native advisor host event.",
                         {"session_id": "example-host", "hook_event_name": "Stop"}):
        return
    event = json.load(sys.stdin)
    if not isinstance(event, dict) or event.get("agent_id"):
        return
    try:
        store = coordination.observe(coordination.Caller.from_host_event())
    except (clikit.Refusal, OSError, ValueError):
        return
    if store is None:
        return
    name = event.get("hook_event_name")
    is_advisor = coordination.linked(store, store.seat)
    paired = is_advisor or (store.seat == "main" and
                            any(coordination.linked(store, seat) for seat in store.state["seats"]))
    program = clikit.gear_command("cli", "coordination")
    poll = coordination.poll_how(clikit.host(), coordination.poll_command(program))
    if name == "Stop" and is_advisor:
        if event.get("stop_hook_active") is True:
            return
        poll_active, _diagnostic = participant_evidence.poll_valid(store, store.seat, reminder=True)
        if poll_active:
            return
        print(json.dumps({"decision": "block", "reason": f"Keep listening for work. {poll}"}))
    elif name == "SessionStart" and event.get("source") == "compact" and (
            paired or coordination.active_slate(store)):
        if participant_evidence.poll_valid(store, store.seat, reminder=True)[0]:
            return
        _hint(name, f"Continue work. {poll}")
    elif name in {"PostToolUse", "UserPromptSubmit"} and paired:
        status = participant_evidence.read_all(store)["participants"][store.seat]
        heartbeat_at = status.get("heartbeat_at")
        if (status.get("restart_at") is not None or heartbeat_at is None
                or time.time() - heartbeat_at > coordination.HEARTBEAT_TTL):
            _hint(name, f"Restart the required seat heartbeat in the background. Run {program} heartbeat --wait 6180")


def _hint(event: str, context: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}))


if __name__ == "__main__":
    main()
