"""Gear commands for coordinating participants through their default store."""

from __future__ import annotations

import argparse
import math
import os
import sys
import time

from bootgear_cli import (
    clikit,
    coordination,
    coordination_delivery,
    coordination_poll,
    coordination_prose,
    coordination_wait,
)

CATALOG = clikit.Catalog(
    clikit.current_program("cli", "coordination"),
    {"init": "init", "status": "status", "reserve": "reserve advisor advisor --advisor", "join": "join <invitation>",
     "replace": "replace advisor", "launched": "launched <invitation>", "release": "release advisor", "heartbeat": "heartbeat --wait 6180",
     "send": 'send advisor "The draft is ready"', "poll": coordination.poll_command("").strip(),
     "complete": 'complete <assignment-id> "Review complete"', "capacity": "capacity --yield",
     "lookup": "lookup angle <id> --offset 0",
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
        "status": "Read the current seats and work without acknowledging messages or changing assignments.",
        "reserve": "Reserve a seat and return an invitation.",
        "capacity": "Codex main only. Set the native worker limit or ask one idle worker to end its turn.",
        "join": "Join the seat named by an invitation.",
        "launched": "Confirm a successful spawn or advisor launch with its current invitation. Main only; repeats keep the first deadline.",
        "replace": "Rotate the invitation of a seat. An occupant must be not live, have a known status, and be past restart grace.",
        "release": "Stop a participant and keep its unfinished work on the seat.",
        "heartbeat": "Refresh the liveness of the current participant.",
        "send": "Send a message that its recipient can acknowledge.",
        "poll": "Read a message or resume open work.",
        "complete": "Complete an assignment with an optional reply.",
        "blocked": "Report a blocker to main without completing work.",
        "lookup": ("Recover your role with lookup brief <seat>, or read delivered angle, claim, work, result, report or delivery text. "
                   "Delivery lookup requires a page shown to this occupant."),
    }
    for name, description in descriptions.items():
        command = commands.add_parser(name, description=description)
        command.add_argument("--json", action="store_true", help="emit structured JSON")
        command.add_argument("--prose", action="store_true", help="emit short prose")
        command.add_argument("--timeout", type=_duration, default=coordination.DEFAULT_TIMEOUT,
                             help=("total computation budget in seconds" if name == "poll"
                                   else "time to acquire the store lock in seconds"))
        if name in {"reserve", "replace", "release", "send"}:
            command.add_argument("seat")
        if name == "reserve":
            command.add_argument("role")
            mechanism = command.add_mutually_exclusive_group()
            mechanism.add_argument("--writer", action="store_true", help="Codex main only. Reserve impl or spec-author.")
            mechanism.add_argument("--advisor", action="store_true", help="reserve an external advisor outside a slate")
        if name == "release":
            match = command.add_mutually_exclusive_group()
            match.add_argument("--finish-writer", metavar="INVITATION", help="end the exact Codex writer reservation")
            match.add_argument("--staged-generation", type=int, help="end an unissued Codex writer reservation")
            command.add_argument("--cancel", metavar="ID", help="cancel this open assignment when ending a writer")
        if name == "capacity":
            action = command.add_mutually_exclusive_group(required=True)
            action.add_argument("--limit", help="number of Gear workers excluding main, or unknown")
            action.add_argument("--yield", action="store_true", help="request one idle turn end")
        if name in {"join", "launched"}:
            command.add_argument("invitation", help="complete <store>/<key> from reserve. The key has eight lowercase hex digits.")
        if name == "send":
            command.add_argument("message", help="message body or '-' to read stdin")
            task = command.add_mutually_exclusive_group()
            task.add_argument("--task-key", help="Codex main only. Dispatch a writer task with a stable run and task key")
            task.add_argument("--resume-task", metavar="ID", help="Codex main only. Approve a paused writer assignment")
        if name == "lookup":
            command.add_argument("kind", choices=("angle", "claim", "work", "result", "report", "delivery", "brief"))
            command.add_argument("id", help="your seat for brief, or delivered angle, claim, assignment, message or report ID")
            command.add_argument("--offset", type=int, default=0, help="UTF-8 byte offset from the preceding page")
            command.add_argument("--presentation", type=int, default=0, help="work presentation number returned by poll")
        if name == "poll":
            command.add_argument("--ack", help="acknowledge the returned message IDs, such as m1,m2")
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
    try:
        snapshot = coordination.observe(caller)
    except clikit.Refusal:
        snapshot = None
    native_wait = (coordination_wait.seconds(snapshot, caller.host, native=True)
                   if snapshot is not None and caller.participant else None)
    waiting = {"idle", "retry", "joining"}
    pending_input = None
    if caller.participant and (native_wait is None or caller.host == "codex" and ack):
        wait = 0
        deadline = time.monotonic()
    else:
        limit = native_wait if caller.participant else (coordination_wait.seconds(snapshot, caller.host)
                                                       if snapshot is not None else None)
        if limit is not None:
            if not caller.participant:
                pending_input = coordination_wait.input_watch(snapshot)
            wait = min(wait, limit)
            deadline = time.monotonic() + wait
    with coordination_poll.Pulse(caller, wait, timeout) as pulse:
        while True:
            pulse.check()
            baseline = coordination_poll.wait_key(caller) if wait else None
            idle_token = pulse.token if wait and caller.participant and caller.host == "codex" else None
            result = coordination.poll(caller, acknowledgement, timeout, idle_token)
            pulse.check()
            if result.get("yielded"):
                break
            keep_waiting = result.get("wait", True) and (pulse.repeated_status(result) or result.get("status") in waiting)
            if (pending_input and keep_waiting and not result.get("main_work")
                    and not result.get("diagnostics") and (message := pending_input())):
                return {"status": message}
            if (not keep_waiting or result.get("main_work") or result.get("diagnostics")
                    or (remaining := deadline - time.monotonic()) <= 0):
                if caller.participant:
                    if result.get("kind"):
                        pulse.empty = False
                    elif result.get("status") == "idle" and native_wait is not None and wait >= native_wait:
                        pulse.empty = True
                if (caller.host == "codex" and not caller.participant and wait > 0
                        and keep_waiting and result.get("status") == "idle"
                        and not result.get("main_work") and not result.get("diagnostics")):
                    if wait == coordination.CODEX_WAIT:
                        pulse.report = {"idle_at": time.time()}
                    result["_timed_out"] = True
                break
            acknowledgement = None
            # A planner can depend on files that this seat has never discovered.
            interval = 1 if baseline and baseline.active_slate else 3
            refresh = min(deadline, time.monotonic() + interval)
            while True:
                time.sleep(min(remaining, 0.25))
                pulse.check()
                if (time.monotonic() >= refresh or result.get("status") == "retry"
                        or coordination_poll.wait_key(caller) != baseline):
                    break
                if pending_input and (message := pending_input()):
                    return {"status": message}
                remaining = max(0, refresh - time.monotonic())
    if caller.host == "codex" and caller.participant and result.get("status") == "idle":
        result = pulse.confirm_idle(result)
    return {key: value for key, value in result.items() if key not in {"progress_at", "batch"}}


def _beat(caller: coordination.Caller, args: argparse.Namespace) -> coordination.Record:
    deadline = time.monotonic() + min(args.wait, 6180)
    while True:
        remaining = deadline - time.monotonic()
        restarting = args.restart or (args.wait > 0 and remaining <= 0)
        store = coordination.observe(caller)
        if store is None:
            coordination._raise_if_stopped(
                coordination._read(coordination._state_path(caller)), caller)
            clikit.refuse(coordination.NO_SEAT)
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
            case "capacity":
                return coordination_wait.control(store, args.limit)
            case "launched":
                return coordination.launched(store, args.invitation)
            case "reserve":
                return coordination.reserve(store, args.seat, args.role, writer=args.writer, advisor=args.advisor)
            case "send":
                if args.task_key is not None or args.resume_task is not None:
                    from bootgear_cli import coordination_writer

                    return coordination_writer.send(store, args.seat, message or "", args.task_key, args.resume_task)
                return coordination.send(store, args.seat, message or "")
            case "blocked":
                return coordination.blocked(store, message or "")
            case _:
                raise AssertionError(args.command)


ACTION_FIELDS = 'Replace ... with your actions. For each action, set "at" to its number above and add the template answers.'


def _action_fields(phase: str) -> str:
    fields = ACTION_FIELDS
    if phase == "attack":
        fields += " Put evidence text in each attack or in each no-refutation checks entry."
    elif phase in {"cut-before", "cut-after"}:
        fields += " In each cut action, fill evidence with text for each key in evidence_keys_by_claim[claim]. Omit evidence_keys."
    return fields


def act_step(caller: coordination.Caller, slate: str, assignment_id: str, *, open_after: bool = False,
             phase: str = "", finish_only: bool = False) -> str:
    """The instruction that sends all actions of one assignment in one `act` call."""
    done = f"It completes {assignment_id} and returns your next work"
    fields = "All checks are recorded." if finish_only else _action_fields(phase)
    actions = "[]" if finish_only else "[...]"
    body = f'{{"assignment_id":"{assignment_id}","actions":{actions}}}'
    prefix = f"{assignment_id} stays open. " if open_after else ""
    if _managed(caller) and caller.participant:
        return (f"{prefix}Use bootgear_gear with argv [\"converge\",\"converge\",\"act\",\"--input\",\"-\"] "
                f"and input {body} "
                f"{fields} {done}.")
    filename = caller.path / f"action-{slate}-{assignment_id}.json"
    act = clikit.gear_command("converge", "converge") + f" act --input {filename}"
    return (f"{prefix}Save this JSON to {filename}\n{body}\n{fields}\n"
            f"Then run this command separately to submit {assignment_id} and get your next work.\n{act}")


def _next(command: str, result: coordination.Record, caller: coordination.Caller,
          program: str | None = None) -> str | None:
    """The next step, with the host's way to run the waiting poll when the step names it."""
    program = program or CATALOG.display_prog()
    try:
        snapshot = coordination.observe(caller)
    except clikit.Refusal:
        snapshot = None
    duration = (coordination_wait.seconds(snapshot, caller.host, native=bool(caller.participant))
                if snapshot is not None else None)
    if result.get("writer") and result.get("kind") == "assignment":
        current = snapshot.open_assignment() if snapshot else None
        if not current or current["assignment_id"] != result["assignment_id"]:
            result = {"status": "retry"}
        elif current.get("paused"):
            return _step("poll", {"status": "paused"}, caller, program)
    step = _step(command, result, caller, program)
    bare_poll = program + " poll"
    if (step and snapshot is not None and not _managed_main(caller)
            and bare_poll in step and coordination_poll.valid(snapshot, time.monotonic())[0]):
        return (step.partition(bare_poll)[0].removesuffix("restore ").removesuffix("resume ")
                + "collect the existing poll task's completion before another poll or acknowledgement")
    poll = coordination.poll_command(program, caller.host)
    if duration and step:
        if caller.host == "codex":
            if command == "complete" or (command == "poll" and result.get("status") == "idle" and not result.get("yielded")):
                return coordination.poll_how(caller.host, f"{program} poll --wait {duration}")
            return step
        if caller.participant and result.get("status") == "idle":
            step = f"{program} poll --wait {duration}"
        elif poll in step:
            step = step.replace(poll, f"{program} poll --wait {duration}")
        elif caller.participant and step == bare_poll:
            step = f"{program} poll --wait {duration}"
        if f"{program} poll --wait {duration}" in step:
            return (f"{step}. Run it in the foreground with timeout {duration * 1000 + 50000}. "
                "If user input moves it to the background, collect that task's completion once. "
                "After it completes, acknowledge its exact message IDs with the next poll.")
    if step and caller.participant is None and poll in step:
        prefix, _, flags = step.partition(poll)
        if caller.host == "codex":
            prefix = prefix.removesuffix("restore ").removesuffix("resume ")
        return prefix + coordination.poll_how(caller.host, poll + flags)
    return step


def _step(command: str, result: coordination.Record, caller: coordination.Caller, program: str) -> str | None:
    if command == "capacity":
        if result["status"] == "yielding":
            return "Confirm turn end before retrying admission. If work arrived first, check for another idle owner."
        if result["status"] == "no-idle-poll":
            return f"Retry {program} capacity --yield until a vacancy or the dispatch deadline. Preserve working owners."
        return "Use the current limit for native spawns and resumes."
    if result.get("status") == "staged":
        if "generation" in result:
            return (f"{result['recovery']}. Then repeat {program} reserve {result['seat']} {result['role']} --writer.")
        return (result.get("recovery", "keep this seat reserved; end idle native turns to free capacity")
                + "; then " + coordination.poll_command(program, caller.host))
    if result.get("kind") in {"report", "delivery"} and command != "lookup":
        lookup = f"{program} lookup {result['kind']} {result['id']} --offset {result['next_offset']} --json"
        return (f"Read the next page. Acknowledge the message ID only after the last page.\n{lookup}"
                if result["kind"] == "delivery" else lookup)
    if result.get("work_page"):
        return (f"Read the next page.\n{program} {result['retrieve']} --json\nAfter the last page: "
                + act_step(caller, result["slate"], result["assignment_id"], phase=result["phase"]))
    if command == "lookup":
        if result["kind"] == "work" and result.get("next_offset") is None:
            return _action_fields(result["phase"])
        return (f"{program} lookup {result['kind']} {result['id']} --offset {result['next_offset']}"
                + (f" --presentation {result['presentation']}" if "presentation" in result else "") + " --json"
                if result.get("next_offset") is not None else "use the recovered content for the current assignment")
    if result.get("commands"):
        return "; then ".join(result["commands"])
    if result.get("status") == "idle" and result.get("wait") is False:
        return "no pending work; return to the calling workflow"
    if command == "poll" and result.get("status") == "done":
        from bootgear_cli import coordination_report

        return coordination_report.finish_step()
    if result.get("status") == "ready" and not result.get("kind") and command in {"poll", "status"}:
        return clikit.gear_command("converge", "converge") + " init --lenses <lenses>"
    if command == "poll" and result.get("status") == "user-input":
        return "answer the queued user message first, then resume " + coordination.poll_command(program, caller.host)
    if command == "poll" and result.get("status") == "agent-message":
        return "handle the queued agent message, then resume " + coordination.poll_command(program, caller.host)
    managed = _managed(caller)
    if managed and command == "init":
        return "Pi runs the heartbeat and main poll. Reserve a seat or open a Converge slate."
    has_work = result.get("kind") == "assignment" and result.get("work")
    if has_work and (managed or command == "poll"):
        work = result["work"]
        return act_step(caller, result["slate"], result["assignment_id"], phase=work["phase"],
                        finish_only=work["phase"] == "attack" and not work.get("coordinates"))
    poll = program + " poll" if caller.participant is not None else coordination.poll_command(program, caller.host)
    if result.get("status") == "join-overdue":
        retries = "; ".join(row.get("join_command", "retry the original launch with invitation " + row["invitation"])
                            for row in result["joining"] if row["remaining"] == 0)
        return ("check the original agent and its launch output. Preserve its seat. "
                "If vacant, resume the original agent or retry with the supplied prompt and unused invitation: "
                + retries + "; then " + poll)
    if result.get("status") == "joining":
        return "Wait for the original agent to join. " + poll
    if managed and caller.participant is None and result.get("kind") == "assignment":
        return f"Do the assigned work, then {program} complete {result['assignment_id']}"
    if managed and caller.participant is None and command == "poll" and result.get("message_id"):
        return f"{program} poll --ack {result['message_id']}"
    if command == "poll" and result.get("status") == "native-status-refresh":
        after = "Pi maintains the main poll" if managed else "Then restore " + poll
        return f"call {result['tool']} without filters. Follow each owner's recovery step. {after}"
    if managed and caller.participant is None and command in {"poll", "complete", "send"} and result.get("kind") != "launch" and result.get("status") != "stopped":
        return "Pi maintains the main poll. Handle pending work or resume the named owners."
    if result.get("status") == "retry":
        return poll
    if result.get("status") == "stopped":
        return None
    if result.get("status") == "paused":
        return "End this turn until main approves the task." if caller.participant else "Resolve the reported stop first."
    if command == "blocked" and result.get("paused"):
        return "End this turn until main approves the task."
    if command == "send" and result.get("assignment_id"):
        if result["status"] != "open":
            return "The task is closed. Continue the calling workflow."
        return "Start the invited writer once. Keep a running writer. Resume a confirmed ended writer to poll."
    if result.get("kind") == "launch":
        return (result["launch"] + "; after success run " + program + " launched " + result["invitation"])
    if command == "poll" and result.get("status") == "blocked":
        if caller.host == "codex" and not caller.participant:
            return poll
        return "start or resume each exact blocked owner, then restore " + poll
    if command == "poll" and result.get("status") in {"unknown", "unavailable"}:
        return "Keep each seat whose status is unknown. Follow its recovery instructions. " + poll
    if command == "poll" and result.get("status") == "idle" and caller.participant is not None:
        return "end this idle turn; main resumes this exact participant when work becomes ready"
    if command == "replace" and "join_command" in result:
        return ("put join_command in the replacement's private brief. Ask it to run the command in a separate Bash call. "
                "After successful spawn run " + program + " launched " + result["invitation"])
    if command in {"reserve", "replace"} and result.get("writer"):
        return (f'Keep any existing task. Before launch, record new work with '
                f'{program} send --task-key=<key> -- {result["seat"]} "<task>"')
    if command in {"reserve", "replace"}:
        return ("give the invitation to the participant assigned to this seat; after successful launch run "
                + program + " launched " + result["invitation"])
    if command == "init":
        return (f"start {program} heartbeat --wait 6180 in the background, then reserve a seat "
                "or open a Converge slate")
    if command == "join" and caller.participant is None:
        return f"Start {program} heartbeat --wait 6180 in the background. {poll}"
    if command == "heartbeat":
        return program + " heartbeat --wait 6180" if result["status"] == "restarting" else None
    if command == "poll" and "message_id" in result:
        poll += f" --ack {result['message_id']}"
        if result["kind"] == "assignment":
            reply = ' "<handback>"' if result.get("writer") else ""
            return f"do the assigned work, then {program} complete {result['assignment_id']}{reply}"
    if command in {"join", "launched", "send", "poll", "blocked", "complete"}:
        return poll
    return None


def _dispatch(args: argparse.Namespace) -> None:
    caller = coordination.Caller.from_environment()
    if args.command in {"heartbeat", "poll"} and args.wait > 0:
        from bootgear_cli import runtime_holders
        runtime_holders.register(caller.host, caller.shared_host_id, args.command)
    try:
        match args.command:
            case "init":
                result = coordination.initialize(caller, args.timeout)
            case "join":
                result = coordination.join(caller, args.invitation, args.timeout)
            case "release":
                result = coordination.release(caller, args.seat, args.timeout, finish_writer=args.finish_writer,
                                              staged_generation=args.staged_generation, cancel=args.cancel)
            case "heartbeat":
                result = _beat(caller, args)
            case "poll":
                result = poll(caller, args.ack, args.wait, args.timeout)
            case "status":
                from bootgear_cli import coordination_report

                snapshot = coordination.observe(caller)
                if snapshot is None:
                    clikit.refuse(coordination.NO_SEAT)
                snapshot.require_main()
                result = coordination_report.compute(snapshot, time.monotonic() + args.timeout)
            case "lookup":
                result = coordination_delivery.lookup(caller, args.kind, args.id, args.offset, args.presentation,
                                                      prose=args.output_mode == "prose")
            case _:
                result = _transaction(caller, args)
    except coordination.Stopped as error:
        result = {"status": "stopped", "seat": error.seat}
    except (OSError, ValueError) as error:
        clikit.refuse(f"cannot access coordination store: {error}")
    data, lines, next_step = render(args.command, result, caller, prose=args.output_mode == "prose")
    clikit.emit(args.output_mode, data, lines, next_step)


def render(command: str, result: coordination.Record, caller: coordination.Caller,
           program: str | None = None, *, prose: bool = True) -> tuple[coordination.Record, list[str], str | None]:
    """Select the public format before paging direct, embedded or recovered work."""
    if result.pop("_timed_out", False):
        return result, ["No new work yet. Run the same code again."], None if prose else "Run the same code again."
    presentation = result.pop("_presentation", None)
    own = result.pop("_submitted", {})
    if not prose and presentation is not None:
        result = coordination_delivery.structured_work(result, presentation)
    lookup = command == "lookup" and prose
    value = result.pop("_value") if lookup else result
    kind = result.get("kind") if lookup else None
    if final_delivery := result.pop("_delivery", None):
        return result, [], _next("poll", final_delivery, caller, program)
    if command == "lookup" and not prose and "next" in result:
        return result, [], result["next"]
    if kind in {"report", "result"}:
        step = value["next"]
        if kind == "report":
            value = value["data"]
    elif kind in {"claim", "angle", "brief"}:
        step = "use the recovered content for the current assignment"
    else:
        step = _next("poll" if lookup else command, value, caller, program)
    if not prose:
        if command != "lookup" and presentation is None:
            page = coordination_delivery.bounded_report(caller, value, step)
            if page is not value:
                return page, [], _next(command, page, caller, program)
        if value.get("kind") == "launch":
            value = {key: item for key, item in value.items() if key != "launch"}
        return value, [], step
    if command == "poll" and caller.host == "codex" and not caller.participant and value.get("status") == "blocked":
        from bootgear_cli import coordination_report

        blocks = coordination_report.lines(value, poll_program=program or CATALOG.display_prog())
        final = f"{len(value['blocked']) + 1}. {step}"
        if coordination_prose.size(blocks, final) <= coordination_prose.LIMIT:
            return value, [*blocks, final], None
        blocks = coordination_prose.lines(value)
    elif kind == "result":
        blocks = value["lines"]
    elif kind == "brief":
        blocks = list(coordination_prose.paragraphs((value["opening"] + "\n\n" + value["instructions"]).splitlines()))
    elif kind == "claim":
        blocks = ["\n".join(coordination_prose.claim_lines(value, {}))]
    elif value.get("work"):
        blocks = coordination_prose.work_lines(value, own)
    else:
        if command == "blocked":
            value = {key: item for key, item in value.items() if key != "message"}
        blocks = coordination_prose.lines(value)
    if not lookup and coordination_prose.size(blocks, step) <= coordination_prose.LIMIT:
        return value, blocks, step
    if lookup:
        ref = result
    elif presentation is not None:
        ref = {"kind": "work", "id": result["assignment_id"], "presentation": presentation}
    else:
        ref = coordination_delivery.bounded_report(caller, value, step, prose=True)
        if ref is value:
            return value, blocks, step
    retrieve = f"{program or CATALOG.display_prog()} lookup {ref['kind']} {ref['id']}"
    if "presentation" in ref:
        retrieve += f" --presentation {ref['presentation']}"
    chunk, step = coordination_prose.page(blocks, ref.get("offset", 0), retrieve, step)
    if lookup:
        result.update(chunk)
    elif presentation is not None:
        result.update(work_page=chunk, presentation=presentation)
    return result, [chunk["text"]], step


def main() -> None:
    clikit.run(_parser(), CATALOG, lambda args: args.command, dispatch=_dispatch)


if __name__ == "__main__":
    main()
