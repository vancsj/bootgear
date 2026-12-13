"""Run only enabled providers and check their Pi event decisions."""
from __future__ import annotations

import json
import os
import subprocess
import tomllib

from bootgear_cli import clikit, gear


def decision(text: str) -> dict:
    """Normalize a checked provider decision. Empty stdout means observation."""
    if not text.strip():
        return {"kind": "observe"}
    if len(text.encode()) > 1024 * 1024:
        raise ValueError("Pi provider output exceeds one megabyte")
    value = json.loads(text)
    if not isinstance(value, dict):
        raise TypeError("Pi provider decision must be an object")
    if "kind" in value:
        if value["kind"] not in {"observe", "add_context", "deny", "continue", "error"}:
            raise ValueError("Pi provider returned an unknown decision")
        if value["kind"] == "error":
            raise ValueError(f"Pi provider failed: {value.get('error') or value.get('reason')}")
        if value["kind"] != "observe" and not isinstance(value.get("content") or value.get("reason"), str):
            raise ValueError("Pi provider decision needs text")
        return value
    if value.get("decision") == "block" and isinstance(value.get("reason"), str):
        return {"kind": "continue", "content": value["reason"]}
    details = value.get("hookSpecificOutput")
    if isinstance(details, dict):
        if details.get("permissionDecision") == "deny":
            return {"kind": "deny", "content": details.get("permissionDecisionReason", "Refused by provider")}
        result = {"kind": "observe"}
        if isinstance(details.get("additionalContext"), str):
            result = {"kind": "add_context", "content": details["additionalContext"]}
        if isinstance(details.get("updatedInput"), dict):
            result["updatedInput"] = details["updatedInput"]
        return result
    if isinstance(value.get("systemMessage"), str):
        return {"kind": "add_context", "content": value["systemMessage"]}
    raise ValueError("Pi provider returned a malformed decision")


def dispatch(payload: dict) -> dict:
    event = payload.get("hook_event_name")
    if not isinstance(event, str) or not event:
        raise ValueError("Pi event needs hook_event_name")
    selected = gear.reconcile(gear.DEFAULT_ROOT).plugins
    decisions = []
    for name, plugin in selected.items():
        with (plugin.root / "gear.toml").open("rb") as handle:
            config = tomllib.load(handle).get("pi", {})
        matcher = config.get("matchers", {}).get(event)
        if matcher is not None and payload.get("tool_name") != matcher:
            continue
        for route in config.get("events", {}).get(event, []):
            if not isinstance(route, list) or not route or not all(isinstance(arg, str) for arg in route):
                raise ValueError(f"{name}: invalid Pi event route")
            command = clikit.gear_argv(name, route[0], host="pi") + route[1:]
            forwarded = dict(payload)
            if name in {"cli", "advisor"}:
                forwarded["session_id"] = os.environ.get("BOOTGEAR_COORDINATION_ROOT_SESSION_ID") or payload["session_id"]
            result = subprocess.run(command, input=json.dumps(forwarded), capture_output=True, text=True,
                                    timeout=40, check=False, env=os.environ.copy())
            if result.returncode:
                raise ValueError(f"{name} Pi event failed ({result.returncode}): {result.stderr.strip() or result.stdout.strip()}")
            entry = decision(result.stdout)
            entry["provider"] = name
            decisions.append(entry)
    response = {"decisions": decisions}
    for item in decisions:
        if item["provider"] == "cli" and "coordination" in item:
            response["coordination"] = item.pop("coordination")
    return response
