"""Supply the native participant ID carried by a host tool event."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from bootgear_cli import (
    clikit,
    coordination,
    coordination_report,
    native_activity,
    participant_evidence,
)
from bootgear_cli.coordination import (
    HOST_CALLER,
    MAIN_COORDINATION_COMMANDS,
    PARTICIPANT_ENV,
)
from bootgear_cli.gear import DEFAULT_ROOT, command_parser

COORDINATION = ("cli", "coordination")
CONVERGE = ("converge", "converge")
ENGINE = ("engine", "task")
REVIEW_COMMANDS = {"init", "act", "finish", "abort", "status", "coverage", "cutoff", "converged", "gate",
                   "render", "fix-check", "review-check", "fallback"}
HELP_FLAGS = {"-h", "--help"}
DIRECTORY_CHANGE = re.compile(
    r"^[ \t]*cd[ \t]+(?:--[ \t]+)?"
    r"""(?P<path>'[^'\n]+'|"[^"$\x60\\\n]+"|[^\s;&|<>()'"$\x60\\*?\[\]{}~]+)[ \t]+&&[ \t]*"""
)


def _command_options(tokens: list[str], cwd: Path, gear: list[str]) -> argparse.Namespace | None:
    if not tokens or Path(tokens[0]).name != "gear":
        return None
    if (cwd / tokens[0]).resolve() != Path(gear[0]).resolve():
        return None
    parser = command_parser(add_help=False, exit_on_error=False)
    parser.set_defaults(root=None)
    try:
        options, unknown = parser.parse_known_args(tokens[1:])
    except argparse.ArgumentError:
        return None
    if unknown or options.host not in {None, clikit.host()}:
        return None
    trusted_root = Path(os.environ.get("GEAR_ROOT") or DEFAULT_ROOT).resolve()
    if options.root is not None and (cwd / options.root).resolve() != trusted_root:
        return None
    return options


def _requests_help(args: list[str]) -> bool:
    for arg in args:
        if arg == "--":
            break
        if arg in HELP_FLAGS:
            return True
    return False


def _details(payload: dict[str, Any]) -> dict[str, Any] | None:
    participant = payload.get("agent_id")
    tool_input = payload.get("tool_input", {})
    if not isinstance(tool_input, dict):
        return None
    if participant is not None and (not isinstance(participant, str) or not participant):
        return None
    command = tool_input.get("command")
    if not isinstance(command, str):
        return None
    directory_change = DIRECTORY_CHANGE.match(command)
    try:
        tokens = shlex.split(command[directory_change.end():] if directory_change else command)
        directory = shlex.split(directory_change["path"])[0] if directory_change else None
    except ValueError:
        return None
    gear = clikit.gear_argv(*COORDINATION)
    options = _command_options(tokens, clikit.caller_path(directory or "."), gear)
    if options is None:
        return None
    if len(options.route) >= 2 and options.route[0] == "converge" and options.route[1] in REVIEW_COMMANDS:
        options.route = [*CONVERGE, *options.route[1:]]
    route = tuple(options.route[:2])
    if route not in {COORDINATION, CONVERGE, ENGINE}:
        return None
    verb = options.route[2] if len(options.route) > 2 else ""
    if route == ENGINE and (verb != "reading" or len(options.route) < 4
                             or options.route[3] not in {"record", "compare", "status"}):
        return None
    if route == CONVERGE and verb not in REVIEW_COMMANDS | HELP_FLAGS:
        return None
    if route == COORDINATION and verb == "join" and any("$(" in arg or "`" in arg for arg in options.route[3:]):
        return {
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "Gear join rejects shell substitution. Read the invitation value first. "
                f"Run {clikit.gear_command(*COORDINATION)} join <owner>/<key> in a separate Bash call, "
                "with the invitation value in place of <owner>/<key>."
            ),
        }
    main_only = verb in MAIN_COORDINATION_COMMANDS if route == COORDINATION else verb not in {"act", "review-check"}
    if route == COORDINATION and verb == "send":
        main_only = any(arg.split("=")[0] in {"--task-key", "--resume-task"} for arg in options.route[3:])
    if route == ENGINE:
        main_only = options.route[3] != "record"
    if participant is not None and main_only and not _requests_help(options.route[2:]):
        return {"permissionDecision": "deny",
                "permissionDecisionReason": "This command requires the main coordination seat."}
    output = [flag for flag, enabled in (("--json", options.json), ("--prose", options.prose)) if enabled]
    bound_command = shlex.join(["/usr/bin/env", f"{PARTICIPANT_ENV}={participant or HOST_CALLER}",
                                *gear[:-2], *output, *options.route])
    if directory is not None:
        bound_command = f"{shlex.join(['cd', '--', directory])} && {bound_command}"
    return {"permissionDecision": "allow", "updatedInput": {**tool_input, "command": bound_command}}


def main() -> None:
    if clikit.event_help("cli", "coordination-hook", "stdin JSON from native tool and lifecycle events. "
                         "Tool events carry tool_name, tool_use_id, and tool_input; child events carry agent_id.",
                         {"session_id": "example-host", "hook_event_name": "Stop", "stop_hook_active": False}):
        return
    payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        return
    if payload.get("hook_event_name") == "Stop" and payload.get("stop_hook_active") is True:
        _handle(payload)
        return
    if clikit.host() == "pi" and payload.get("hook_event_name") in {"PreCompact", "NativeStatus"}:
        caller = coordination.Caller.from_host_event(payload.get("agent_id"))
        try:
            coordination._state_path(caller)
        except clikit.Refusal as error:
            if "no coordination store" not in error.message:
                raise
        else:
            try:
                with coordination.transaction(caller):
                    _handle(payload)
            except clikit.Refusal as error:
                print(f"coordination hook: {error.message}", file=sys.stderr)
                raise SystemExit(error.code) from error
            return
    _handle(payload)


def _handle(payload: dict) -> None:
    name = payload.get("hook_event_name")
    output = _details(payload) if name == "PreToolUse" and payload.get("tool_name") == "Bash" else None
    deadline = time.monotonic() + coordination.DEFAULT_TIMEOUT
    notes = []
    managed = clikit.host() == "pi" and os.environ.get("BOOTGEAR_PI_MANAGED") == "1"
    report = None
    missing_poll = False
    try:
        store = coordination.observe(coordination.Caller.from_host_event(
            payload.get("agent_id") if clikit.host() == "pi" else None))
    except clikit.Refusal as error:
        if "no coordination store" not in error.message:
            notes.append(f"coordination report unavailable: {error.message}")
        store = None
    except (OSError, ValueError) as error:
        notes.append(f"coordination report unavailable: {error}")
        store = None
    if store is not None:
        try:
            native_activity.collect(store, clikit.host() or "", payload, deadline)
        except (clikit.Refusal, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            diagnostic = error.message if isinstance(error, clikit.Refusal) else str(error)
            notes.append(f"native activity collection failed: {diagnostic}")
        if (store.seat == "main" and not payload.get("agent_id") and coordination_report.active(store)
                and (name == "Stop" or (not managed and name in {"PostToolUse", "UserPromptSubmit"}))):
            if name == "Stop" and payload.get("stop_hook_active") is True:
                return
            report = coordination_report.compute(store, deadline)
            live, diagnostic = participant_evidence.poll_valid(store, reminder=report["status"] == "idle")
            missing_poll = not live and not managed and report["status"] != "done"
            if missing_poll:
                from bootgear_cli import coordination_wait

                duration = coordination_wait.seconds(store, clikit.host() or "")
                tool = payload.get("tool_input")
                if (duration and name == "PostToolUse" and payload.get("tool_name") == "Bash"
                        and isinstance(tool, dict) and participant_evidence._gear_verb(tool.get("command")) == "poll"):
                    # The foreground result already tells main what to do next.
                    return
                command = coordination.poll_command(clikit.gear_command("cli", "coordination"))
                how = coordination.poll_how(clikit.host(), command)
                if duration:
                    command = clikit.gear_command("cli", "coordination") + f" poll --wait {duration}"
                    how = f"Run {command} in the foreground with timeout {duration * 1000 + 50000}."
                notes.append(f"Required main poll is missing ({diagnostic}). {how}")
            if report["status"] != "idle":
                notes.extend(coordination_report.lines(report))
    if (managed and not payload.get("agent_id")
            and name in {"SessionStart", "PostToolUse", "UserPromptSubmit", "NativeStatus"}):
        main = store is not None and store.seat == "main"
        if store is not None and main and coordination_report.active(store) and report is None:
            report = coordination_report.compute(store, deadline)
            if report["status"] == "done":
                notes.extend(coordination_report.lines(report))
        if store is not None and main:
            _reminders(store, payload, report, missing_poll, notes)
        value = {"kind": "add_context", "content": "\n".join(notes)} if notes else {"kind": "observe"}
        unread = [row["body"]["message_id"] for row in store.state["deliveries"]
                  if not row["ack"] and row["recipient"] == "main"] if store is not None else []
        print(json.dumps({**value, "coordination": {
            "heartbeat": main, "poll": main and store is not None and coordination_report.active(store)
            and (report is None or report["status"] != "done"),
            "unread": unread}}))
        return
    if store is not None and store.seat == "main" and not payload.get("agent_id"):
        _reminders(store, payload, report, missing_poll, notes)
    if output is not None:
        if notes:
            output["additionalContext"] = "\n".join(notes)
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **output}}))
    elif notes:
        context = "\n".join(notes)
        if name == "Stop":
            if payload.get("stop_hook_active") is True:
                return
            print(json.dumps({"decision": "block", "reason": context}))
        elif name in {"PostToolUse", "UserPromptSubmit"}:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": name, "additionalContext": context}}))
        else:
            print(context, file=sys.stderr)


def _reminders(store, payload, report, missing_poll, notes):
    name = payload.get("hook_event_name")
    if ((name == "SessionStart" and payload.get("source") == "clear")
            or not coordination_report.active(store)):
        participant_evidence.reminder_changed(store, None, False, reset=True)
    elif report is not None and not participant_evidence.reminder_changed(store, report, missing_poll):
        blocked = name == "Stop" and bool(notes)
        notes.clear()
        if blocked:
            notes.append("Coordination remains open. Complete pending work." if report["status"] != "done"
                         else "Coordination is done. Finish the slate.")


if __name__ == "__main__":
    main()
