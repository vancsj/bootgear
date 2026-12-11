"""Apply evidence to the current coordination assignment."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from dataclasses import replace
from typing import Any, NoReturn

from bootgear_cli import clikit, coordination

from . import decisions, ledger, native_profiles, protocol, work
from .cli_common import CATALOG, EXAMPLES, _refuse, _refuse_next, rereview_step

ACTIVE_ACT_CATALOG = replace(CATALOG, examples={"act": EXAMPLES["act"]}, frequent=())


def refuse_active_action(args: argparse.Namespace, message: str, problems: list[str]) -> NoReturn:
    _refuse_next(args, message, problems,
                 "refresh the current work: " + clikit.gear_command("cli", "coordination") + " poll",
                 catalog=ACTIVE_ACT_CATALOG)


class _RecordedDecision(ledger.LedgerError):
    def __init__(self, slate_id: str):
        self.slate_id = slate_id
        super().__init__([("the action already exists with different evidence; report the recorded mistake to main "
                           f"with source slate {slate_id}. Main must start a linked fresh review")])


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _work_action(store: coordination.Store, value: dict[str, Any]) -> dict[str, Any]:
    active = coordination.active_slate(store)
    if active is None:
        _refuse(["no active coordination slate"])
    slate_id = active["id"]
    path = ledger.slate_path(store.path / "slates", slate_id)
    slate = ledger.read(path, slate_id, workflow=active["workflow"])
    assignment_id = value.get("assignment_id")
    if not isinstance(assignment_id, str) or not re.fullmatch(r"a[1-9][0-9]*", assignment_id):
        _refuse(["provide assignment_id from the poll result, such as a1"])
    assignment = store.state["assignments"].get(assignment_id)
    if not assignment or assignment["executor_seat"] != store.seat:
        _refuse([f"assignment_id {assignment_id} does not belong to this seat"])
    if assignment.get("slate") != slate_id:
        _refuse([f"assignment_id {assignment_id} does not hold work for the active slate"])
    suggestions = [suggestion["input"] for suggestion in assignment["work"]["actions"]]
    if not any(_matches(suggestion, value) for suggestion in suggestions):
        _refuse([_stale(assignment_id, suggestions, value)])
    action_hash = _digest(value)
    kind = value["action"]
    focus = {key: value[key] for key in ("claim", "lens", "angle", "batch", "when", "context")
             if key in value}
    if kind == "file":
        focus.update({key: value.get(key) for key in ("loc", "trigger")})
    elif kind == "no-refutation":
        checks = value.get("checks")
        if isinstance(checks, list):
            focus["angles"] = [row.get("angle") for row in checks if isinstance(row, dict)]
    action_id = _digest([assignment["assignment_id"], kind, focus])
    for saved in slate.events:
        if saved.get("action_id") == action_id:
            if saved.get("action_hash") != action_hash:
                if saved["event"] in {"reply", "verdict"}:
                    raise _RecordedDecision(slate_id)
                _refuse(["the action already exists with different evidence"])
            return saved
    if assignment["status"] != "open":
        _refuse(["this assignment is complete"])
    data = {key: field for key, field in value.items() if key != "assignment_id"}
    data.update(slate=slate_id, role=store.seat)

    def event(current):
        return {**work.event(current, data, store.seat), "action_id": action_id, "action_hash": action_hash}

    workflow_event = kind in {"find-run", "gap-hunt-done"} or (kind == "angle-na" and value.get("phase") == "find")
    written = ledger.append(path, slate_id, {}, build=event, workflow=active["workflow"],
                            workflow_event=workflow_event)
    active["claim_seq"] = written["seq"]
    assignment["progress_at"] = time.time()
    return written


_MATCH_FIELDS = ("action", "context", "lens", "angle", "claim", "batch", "when", "round")


def _differs(suggestion: dict[str, Any], value: dict[str, Any]) -> list[str]:
    return [field for field in _MATCH_FIELDS
            if suggestion.get(field) and value.get(field) != suggestion[field]]


def _matches(suggestion: dict[str, Any], value: dict[str, Any]) -> bool:
    return not _differs(suggestion, value)


def _shown(item: Any) -> str:
    return item if isinstance(item, str) else json.dumps(item, sort_keys=True)


def _stale(assignment_id: str, suggestions: list[dict[str, Any]], value: dict[str, Any]) -> str:
    """The cause of a refusal when no suggestion of the assignment matches `value`."""
    kind = value.get("action")
    same = [suggestion for suggestion in suggestions if suggestion.get("action") == kind]
    if not same:
        held = ", ".join(dict.fromkeys(str(suggestion.get("action")) for suggestion in suggestions))
        return f"assignment_id {assignment_id} holds no action {kind}; it holds: {held}"
    closest = min(same, key=lambda suggestion: len(_differs(suggestion, value)))
    field = _differs(closest, value)[0]
    return (f"{field} is {_shown(value.get(field))}; assignment_id {assignment_id} "
            f"expects {_shown(closest[field])}")


def cmd_act(args: argparse.Namespace) -> None:
    try:
        value = json.loads(sys.stdin.read() if args.input == "-" else clikit.caller_path(args.input).read_text())
    except (OSError, ValueError) as error:
        refuse_active_action(args, "invalid action", [str(error)])
    if not isinstance(value, dict):
        refuse_active_action(args, "invalid action", ["input must be one JSON object"])
    try:
        with coordination.transaction(coordination.Caller.from_environment()) as store:
            event = _work_action(store, value)
            active = coordination.active_slate(store)
            assert active is not None
            slate = ledger.read(ledger.slate_path(store.path / "slates", active["id"]),
                                active["id"], workflow=active["workflow"])
            state = decisions.result(slate, event)
    except _RecordedDecision as error:
        _refuse_next(args, "refused", error.problems,
                     f"report the recorded mistake to main with source slate {error.slate_id}; wait for fresh review work",
                     catalog=ACTIVE_ACT_CATALOG)
    except ledger.LedgerError as error:
        refuse_active_action(args, "refused", error.problems)
    except clikit.Refusal as error:
        refuse_active_action(args, "refused", [problem for _, problem in error.problems] or [error.message])
    data = {key: value for key, value in event.items()
            if key not in ("ts", "as", "action_id", "action_hash", "evidence_sha256")}
    data.update(state)
    clikit.emit(args.output_mode, data, [f"{event['event'].upper()} seq={event['seq']}", *decisions.lines(data)],
                clikit.gear_command("cli", "coordination") + " poll")


def advisor_covered(store: coordination.Store, active: dict[str, Any]) -> bool:
    return (any(coordination.linked(store, seat) for seat in active.get("advisors", ()))
            or any(item.get("slate") == active["id"] and item.get("advisor_work")
                   and item["status"] == "complete" for item in store.state["assignments"].values()))


def cmd_fallback(args: argparse.Namespace) -> None:
    diagnostic = args.diagnostic.strip()
    if not diagnostic:
        _refuse(["provide the launch diagnostic"])
    caller = coordination.Caller.from_environment()
    with coordination.transaction(caller) as store:
        store.require_main()
        active = coordination.active_slate(store)
        if not active or args.seat not in active.get("advisors", ()):
            _refuse(["this seat is not an advisor seat on the active slate"])
        if active["advisor_required"] and not advisor_covered(store, active):
            _refuse(["this task requires an external advisor", diagnostic])
        gaps = active["advisor_gaps"]
        entry = store.state["seats"][args.seat]
        slate_id = active["id"]
        path = ledger.slate_path(store.path / "slates", slate_id)
        try:
            slate = ledger.read(path, slate_id, workflow=active["workflow"])
            ready = work.package(slate, args.seat, clikit.host() or "claude", requested=entry["role"])["actions"]
        except ledger.LedgerError as error:
            _refuse(error.problems)
        if args.seat in gaps:
            if entry["occupant"]:
                clikit.emit(args.output_mode, {"seat": args.seat, "status": "joined", "diagnostic": gaps[args.seat]},
                            f"NATIVE {args.seat} joined")
                return
            reservation = coordination.reserve(store, args.seat, entry["role"])
        else:
            if entry["occupant"] or not ready:
                _refuse(["fallback needs an unoccupied advisor seat with ready work"])
            reservation = coordination.rotate_reservation(store, args.seat)
            store.state["seats"][args.seat]["mechanism"] = "native_subagent"
            gaps[args.seat] = diagnostic
        result = {**reservation, "mechanism": "native_subagent", "diagnostic": gaps[args.seat],
                  "join_command": coordination.native_join_command(reservation["invitation"], caller.host),
                  "profile": native_profiles.profiles(slate, native={args.seat}).get(args.seat)}
    clikit.emit(args.output_mode, result,
                [f"ADVISOR GAP {args.seat} {result['diagnostic']}", f"INVITATION {result['invitation']}",
                 f"join_command: {result['join_command']}"],
                "put join_command in the replacement's private brief. Ask it to run the command in a separate Bash call.")


def cmd_finish(args: argparse.Namespace) -> None:
    with coordination.transaction(coordination.Caller.from_environment()) as store:
        store.require_main()
        active = coordination.active_slate(store)
        if active is None:
            _refuse(["no active coordination slate"])
        slate_id = active["id"]
        path = ledger.slate_path(store.path / "slates", slate_id)
        try:
            slate = ledger.read(path, slate_id, workflow=active["workflow"])
        except ledger.LedgerError as error:
            _refuse(error.problems)
        if protocol.slate_phase(slate) != "done":
            _refuse(["finish claim work and run cutoff before finishing the slate"])
        if active.get("advisor_required") and not advisor_covered(store, active):
            _refuse(["this task requires an external advisor"])
        coordination.finish(store)
    data: dict[str, Any] = {"slate": slate_id, "status": "finished"}
    fix_now = [row.claim.id for row in protocol.compute_cutoff(slate) if row.result == "fix-now"]
    if not fix_now:
        clikit.emit(args.output_mode, data, f"FINISHED {slate_id}")
        return
    record = (f"{clikit.gear_command('converge', 'converge')} fix-check {slate_id} --claim <id> "
              '--outcome pass|fail --evidence "<checks run and their result>"')
    next_step = (f"apply and test the patches, then {rereview_step(slate)}. "
                 f"Then record the result for each claim: {record}")
    clikit.emit(args.output_mode, {**data, "fix_now": fix_now}, [f"FINISHED {slate_id}", f"FIX-NOW {' '.join(fix_now)}"],
                next_step)


def cmd_abort(args: argparse.Namespace) -> None:
    with coordination.transaction(coordination.Caller.from_environment()) as store:
        store.require_main()
        if not args.reason.strip():
            _refuse(["abort requires a nonempty reason"])
        slate_id = args.slate or store.state["active_slate"]
        record = store.state["slates"].get(slate_id)
        if record is None:
            _refuse(["name an active or previously aborted slate in this coordination store"])
        try:
            ledger.read(ledger.slate_path(store.path / "slates", slate_id), slate_id, workflow=record["workflow"])
        except ledger.LedgerError as error:
            _refuse(error.problems)
        if "cancellation" in record:
            result = record["cancellation"]
        else:
            if store.state["active_slate"] != slate_id:
                _refuse(["abort requires the active slate or a previously aborted slate"])
            linked_ids = {key for key, assignment in store.state["assignments"].items()
                          if assignment.get("slate") == slate_id}
            canceled = []
            for assignment_id, assignment in store.state["assignments"].items():
                if assignment.get("slate") == slate_id and assignment["status"] == "open":
                    assignment["status"] = "canceled"
                    canceled.append(assignment_id)
            for delivery in store.state["deliveries"]:
                if delivery["body"].get("assignment_id") in linked_ids:
                    delivery["ack"] = True
            result = {"slate": slate_id, "status": "aborted", "actor": store.seat,
                      "reason": args.reason.strip(), "destination": slate_id, "coverage": "incomplete",
                      "bypassed": ["claim work", "cutoff", "assignment completion", "external advisor coverage"],
                      "canceled_assignments": canceled}
            record["cancellation"] = result
            store.state["active_slate"] = None
    clikit.emit(args.output_mode, result,
                [f"ABORTED {slate_id} destination={result['destination']} coverage=incomplete",
                 f"reason: {result['reason']}", "bypassed: " + ", ".join(result["bypassed"])],
                "open a fresh review with the normal init inputs; use --corrects " + slate_id
                + ' --correction-reason "<recorded mistake>" when correcting a decision')
