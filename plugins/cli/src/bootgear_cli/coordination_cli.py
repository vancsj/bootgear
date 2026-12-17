"""Gear commands for coordinating participants through their default store."""

from __future__ import annotations

import argparse
import math
import os
import sys
import time

from bootgear_cli import clikit, coordination, coordination_poll

CATALOG = clikit.Catalog(
    clikit.current_program("cli", "coordination"),
    {"init": "init", "reserve": "reserve advisor advisor", "join": "join <invitation>",
     "replace": "replace advisor", "release": "release advisor", "heartbeat": "heartbeat --wait 6180",
     "send": 'send advisor "The draft is ready"', "poll": "poll --wait 300",
     "complete": 'complete <assignment-id> "Review complete"',
     "blocked": 'blocked "The draft cannot be read"'},
    ("send", "poll", "complete"),
    restricted=coordination.MAIN_COORDINATION_COMMANDS,
    invalid_command_hints={"act": f"use {clikit.gear_command('converge', 'converge')} act --input FILE"},
)


def _duration(value: str) -> float:
    try:
        duration = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected seconds") from None
    if not math.isfinite(duration) or duration < 0:
        raise argparse.ArgumentTypeError("expected a nonnegative number of seconds")
    return duration


def _parser() -> argparse.ArgumentParser:
    parser = clikit.parser_class(CATALOG)(prog=CATALOG.display_prog(),
                                          description="Coordinate seats through the current host.")
    commands = parser.add_subparsers(dest="command", required=True)
    descriptions = {
        "init": "Initialize the store for the current host.",
        "reserve": "Reserve a seat and return an invitation.",
        "join": "Join the seat named by an invitation.",
        "replace": "Rotate the invitation of a seat. An occupant must be not live, have a known status, and be past restart grace.",
        "release": "Stop a participant and keep its unfinished work on the seat.",
        "heartbeat": "Refresh the liveness of the current participant.",
        "send": "Send a message that its recipient can acknowledge.",
        "poll": "Read a message or resume open work.",
        "complete": "Complete an assignment with an optional reply.",
        "blocked": "Report a blocker to main without completing work.",
    }
    for name, description in descriptions.items():
        command = commands.add_parser(name, description=description)
        command.add_argument("--json", action="store_true", help="emit structured JSON")
        command.add_argument("--prose", action="store_true", help="emit key and value lines")
        command.add_argument("--timeout", type=_duration, default=coordination.DEFAULT_TIMEOUT,
                             help=("total computation budget in seconds" if name == "poll"
                                   else "time to acquire the store lock in seconds"))
        if name in {"reserve", "replace", "release", "send"}:
            command.add_argument("seat")
        if name == "reserve":
            command.add_argument("role")
        if name == "join":
            command.add_argument("invitation")
        if name == "send":
            command.add_argument("message", help="message body or '-' to read stdin")
        if name == "poll":
            command.add_argument("--ack", help="acknowledge a message ID such as m1")
            command.add_argument("--wait", type=_duration, default=0,
                                 help="time to wait for work in seconds")
        if name == "heartbeat":
            command.add_argument("--restart", action="store_true", help="start the restart grace")
            command.add_argument("--wait", type=_duration, default=0, help="keep the seat live for this many seconds")
        if name == "blocked":
            command.add_argument("message", help="blocker description or '-' to read stdin")
        if name == "complete":
            command.add_argument("assignment")
            command.add_argument("message", nargs="?", help="reply or '-' to read stdin")
    return parser


def _message(message: str | None) -> str | None:
    return sys.stdin.read().rstrip() if message == "-" else message


def _poll(caller: coordination.Caller, args: argparse.Namespace) -> coordination.Record:
    coordination.validate_ack(caller, args.ack)
    # The Pi extension owns the waiting lease. A foreground read or ack is a single transaction.
    if (caller.host == "pi" and caller.participant is None
            and os.environ.get("BOOTGEAR_PI_MANAGED") == "1" and not os.environ.get("BOOTGEAR_PI_LISTENER")):
        result = coordination.poll(caller, args.ack, args.timeout)
        return {key: value for key, value in result.items() if key not in {"progress_at", "batch"}}
    deadline = time.monotonic() + args.wait
    acknowledgement = args.ack
    with coordination_poll.Pulse(caller, args.wait, args.timeout) as pulse:
        while True:
            pulse.check()
            result = coordination.poll(caller, acknowledgement, args.timeout)
            pulse.check()
            if (result.get("status") not in {"idle", "retry"} or caller.participant is not None
                    or (remaining := deadline - time.monotonic()) <= 0):
                return {key: value for key, value in result.items() if key not in {"progress_at", "batch"}}
            acknowledgement = None
            time.sleep(min(remaining, 0.25))


def _beat(caller: coordination.Caller, args: argparse.Namespace) -> coordination.Record:
    deadline = time.monotonic() + min(args.wait, 6180)
    while True:
        remaining = deadline - time.monotonic()
        restarting = args.restart or (args.wait > 0 and remaining <= 0)
        store = coordination.observe(caller)
        if store is None:
            coordination._raise_if_stopped(
                coordination._read(coordination._state_path(caller)), caller)
            clikit.refuse("participant has no seat in this coordination store")
        coordination.heartbeat(store, restarting=restarting, background=args.wait > 0)
        if restarting or remaining <= 0:
            return {"status": "restarting" if restarting else "live", "seat": store.seat}
        time.sleep(min(remaining, 3))


def _transaction(caller: coordination.Caller, args: argparse.Namespace) -> coordination.Record:
    message = _message(getattr(args, "message", None))
    if args.command == "complete":
        return coordination.complete(caller, args.assignment, message, args.timeout)
    if args.command == "replace":
        return coordination.replace(caller, args.seat, args.timeout)
    with coordination.transaction(caller, args.timeout) as store:
        match args.command:
            case "reserve":
                return coordination.reserve(store, args.seat, args.role)
            case "send":
                return coordination.send(store, args.seat, message or "")
            case "blocked":
                return coordination.blocked(store, message or "")
            case _:
                raise AssertionError(args.command)


def _next(command: str, result: coordination.Record, caller: coordination.Caller) -> str | None:
    program = CATALOG.display_prog()
    managed = caller.host == "pi" and os.environ.get("BOOTGEAR_PI_MANAGED") == "1"
    if managed and command == "init":
        return "Pi runs the heartbeat and main poll. Reserve a seat or open a Converge slate."
    if managed and caller.participant and result.get("kind") == "assignment" and result.get("work"):
        return (f"Use bootgear_gear with argv [\"converge\",\"converge\",\"act\",\"--input\",\"-\"] "
                f"and input from work.actions with assignment_id {result['assignment_id']} and your evidence. "
                f"Then complete {result['assignment_id']} and poll again.")
    poll = program + " poll" if caller.participant is not None else program + " poll --wait 300"
    if managed and caller.participant is None and result.get("kind") == "assignment":
        return f"Do the assigned work, then {program} complete {result['assignment_id']}"
    if managed and caller.participant is None and command == "poll" and result.get("message_id"):
        return f"{program} poll --ack {result['message_id']}"
    if managed and caller.participant is None and command in {"poll", "complete", "send"} and result.get("kind") != "launch" and result.get("status") != "stopped":
        return "Pi maintains the main poll. Handle pending work or resume the named owners."
    if result.get("status") == "retry":
        return poll
    if result.get("status") == "stopped":
        return None
    if result.get("kind") == "launch":
        return result["launch"]
    if command == "poll" and result.get("status") == "blocked":
        return "start or resume each exact blocked owner, then restore " + poll
    if command == "poll" and result.get("status") in {"native-status-refresh", "unknown", "unavailable"}:
        return "restore " + poll + "; collect the named native status or resume the exact saved owner if status is unavailable"
    if command == "poll" and result.get("status") == "idle" and caller.participant is not None:
        return "end this idle turn; main resumes this exact participant when work becomes ready"
    if command == "replace" and "join_command" in result:
        return "put join_command in the replacement's private brief. Ask it to run the command in a separate Bash call."
    if command in {"reserve", "replace"}:
        return "give the invitation to the participant assigned to this seat"
    if command == "init":
        return (f"start {program} heartbeat --wait 6180 in the background, then reserve a seat "
                "or open a Converge slate")
    if command == "join" and caller.participant is None:
        return f"start {program} heartbeat --wait 6180 in the background, then {poll}"
    if command == "heartbeat":
        return program + " heartbeat --wait 6180" if result["status"] == "restarting" else None
    if command == "poll" and "message_id" in result:
        poll += f" --ack {result['message_id']}"
        if result["kind"] == "assignment":
            finish = f"{program} complete {result['assignment_id']}"
            if result.get("work"):
                filename = caller.path / f"action-{result['slate']}-{result['assignment_id']}.json"
                act = clikit.gear_command("converge", "converge") + f" act --input {filename}"
                return (f"save the polled action input with assignment_id {result['assignment_id']} "
                        f"and your evidence to {filename}. Run {act} in a separate Bash call, then {finish}")
            return f"do the assigned work, then {finish}"
    if command in {"join", "send", "poll", "blocked", "complete"}:
        return poll
    return None


def _dispatch(args: argparse.Namespace) -> None:
    caller = coordination.Caller.from_environment()
    try:
        match args.command:
            case "init":
                result = coordination.initialize(caller, args.timeout)
            case "join":
                result = coordination.join(caller, args.invitation, args.timeout)
            case "release":
                result = coordination.release(caller, args.seat, args.timeout)
            case "heartbeat":
                result = _beat(caller, args)
            case "poll":
                result = _poll(caller, args)
            case _:
                result = _transaction(caller, args)
    except coordination.Stopped as error:
        result = {"status": "stopped", "seat": error.seat}
    except (OSError, ValueError) as error:
        clikit.refuse(f"cannot access coordination store: {error}")
    next_step = _next(args.command, result, caller)
    if result.get("kind") == "launch":
        result = {key: value for key, value in result.items() if key != "launch"}
    if "participants" in result:
        from bootgear_cli import coordination_report

        lines = coordination_report.lines(result)
    else:
        lines = [f"{key}: {value}" for key, value in result.items()]
    clikit.emit(args.output_mode, result, lines, next_step)


def main() -> None:
    clikit.run(_parser(), CATALOG, lambda args: args.command, dispatch=_dispatch)


if __name__ == "__main__":
    main()
