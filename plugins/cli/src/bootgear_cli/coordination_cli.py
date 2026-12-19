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
     "replace": "replace advisor", "launched": "launched <invitation>", "release": "release advisor", "heartbeat": "heartbeat --wait 6180",
     "send": 'send advisor "The draft is ready"', "poll": f"poll --wait {coordination.POLL_WAIT}",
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
        "launched": "Confirm a successful spawn or advisor launch with its current invitation. Main only; repeats keep the first deadline.",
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
        if name in {"join", "launched"}:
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


def _managed(caller: coordination.Caller) -> bool:
    return caller.host == "pi" and os.environ.get("BOOTGEAR_PI_MANAGED") == "1"


def _managed_main(caller: coordination.Caller) -> bool:
    return _managed(caller) and caller.participant is None


def _message(message: str | None) -> str | None:
    return sys.stdin.read().rstrip() if message == "-" else message


def poll(caller: coordination.Caller, ack: str | None, wait: float, timeout: float) -> coordination.Record:
    """Read a message or resume open work; wait up to `wait` seconds for work."""
    coordination.validate_ack(caller, ack)
    # The Pi extension owns the waiting lease. A foreground read or ack is a single transaction.
    if _managed_main(caller) and not os.environ.get("BOOTGEAR_PI_LISTENER"):
        result = coordination.poll(caller, ack, timeout)
        return {key: value for key, value in result.items() if key not in {"progress_at", "batch"}}
    deadline = time.monotonic() + wait
    acknowledgement = ack
    with coordination_poll.Pulse(caller, wait, timeout) as pulse:
        while True:
            pulse.check()
            result = coordination.poll(caller, acknowledgement, timeout)
            pulse.check()
            if (result.get("status") not in {"idle", "retry", "joining"} or caller.participant is not None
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
            case "launched":
                return coordination.launched(store, args.invitation)
            case "reserve":
                return coordination.reserve(store, args.seat, args.role)
            case "send":
                return coordination.send(store, args.seat, message or "")
            case "blocked":
                return coordination.blocked(store, message or "")
            case _:
                raise AssertionError(args.command)


def act_step(caller: coordination.Caller, slate: str, assignment_id: str, *, open_after: bool = False) -> str:
    """The instruction that sends all actions of one assignment in one `act` call."""
    done = f"It completes {assignment_id} and returns your next work"
    prefix = f"{assignment_id} stays open. " if open_after else ""
    if _managed(caller) and caller.participant:
        return (f"{prefix}Use bootgear_gear with argv [\"converge\",\"converge\",\"act\",\"--input\",\"-\"] "
                f"and input {{\"assignment_id\":\"{assignment_id}\",\"actions\":[...]}} "
                f"with each work action input and your evidence. {done}.")
    filename = caller.path / f"action-{slate}-{assignment_id}.json"
    act = clikit.gear_command("converge", "converge") + f" act --input {filename}"
    return (f"{prefix}save {{\"assignment_id\":\"{assignment_id}\",\"actions\":[...]}} "
            f"with each work action input and your evidence to {filename}. "
            f"Run {act} in a separate Bash call. {done}")


def _next(command: str, result: coordination.Record, caller: coordination.Caller,
          program: str | None = None) -> str | None:
    """The next step, with the host's way to run the waiting poll when the step names it."""
    program = program or CATALOG.display_prog()
    step = _step(command, result, caller, program)
    if step and caller.participant is None and coordination.poll_command(program) in step:
        how = coordination.poll_how(caller.host)
        return f"{step}. {how}" if how else step
    return step


def _step(command: str, result: coordination.Record, caller: coordination.Caller, program: str) -> str | None:
    if command == "poll" and result.get("status") == "done":
        from bootgear_cli import coordination_report

        return coordination_report.finish_step()
    managed = _managed(caller)
    if managed and command == "init":
        return "Pi runs the heartbeat and main poll. Reserve a seat or open a Converge slate."
    has_work = result.get("kind") == "assignment" and result.get("work")
    if managed and has_work:
        return act_step(caller, result["slate"], result["assignment_id"])
    poll = program + " poll" if caller.participant is not None else coordination.poll_command(program)
    if result.get("status") == "join-overdue":
        return "check the original agent and its launch output; preserve its seat; restore " + poll
    if result.get("status") == "joining":
        return "wait for the original agent to join; restore " + poll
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
        return (result["launch"] + "; after success run " + program + " launched " + result["invitation"])
    if command == "poll" and result.get("status") == "blocked":
        return "start or resume each exact blocked owner, then restore " + poll
    if command == "poll" and result.get("status") in {"native-status-refresh", "unknown", "unavailable"}:
        return "restore " + poll + "; collect the named native status; preserve saved owners while status is unknown"
    if command == "poll" and result.get("status") == "idle" and caller.participant is not None:
        return "end this idle turn; main resumes this exact participant when work becomes ready"
    if command == "replace" and "join_command" in result:
        return ("put join_command in the replacement's private brief. Ask it to run the command in a separate Bash call. "
                "After successful spawn run " + program + " launched " + result["invitation"])
    if command in {"reserve", "replace"}:
        return ("give the invitation to the participant assigned to this seat; after successful launch run "
                + program + " launched " + result["invitation"])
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
            if result.get("work"):
                return act_step(caller, result["slate"], result["assignment_id"])
            return f"do the assigned work, then {program} complete {result['assignment_id']}"
    if command in {"join", "launched", "send", "poll", "blocked", "complete"}:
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
                result = poll(caller, args.ack, args.wait, args.timeout)
            case _:
                result = _transaction(caller, args)
    except coordination.Stopped as error:
        result = {"status": "stopped", "seat": error.seat}
    except (OSError, ValueError) as error:
        clikit.refuse(f"cannot access coordination store: {error}")
    data, lines, next_step = render(args.command, result, caller)
    clikit.emit(args.output_mode, data, lines, next_step)


def render(command: str, result: coordination.Record, caller: coordination.Caller,
           program: str | None = None) -> tuple[coordination.Record, list[str], str | None]:
    """The data, the prose lines, and the `next` step of a coordination result.

    `program` names the coordination command in the `next` step, for a caller that is another command.
    """
    next_step = _next(command, result, caller, program)
    if result.get("kind") == "launch":
        result = {key: value for key, value in result.items() if key != "launch"}
    if "participants" in result:
        from bootgear_cli import coordination_report

        lines = coordination_report.lines(result, include_next=False)
    else:
        lines = [f"{key}: {value}" for key, value in result.items()]
    return result, lines, next_step


def main() -> None:
    clikit.run(_parser(), CATALOG, lambda args: args.command, dispatch=_dispatch)


if __name__ == "__main__":
    main()
