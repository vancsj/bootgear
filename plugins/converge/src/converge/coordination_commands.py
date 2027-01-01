"""Apply evidence to the current coordination assignment."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any, NoReturn

from bootgear_cli import (
    clikit,
    coordination,
    coordination_cli,
    coordination_delivery,
    coordination_store,
)

from . import (
    act_batch,
    ledger,
    native_profiles,
    plan,
    protocol,
    requirement_display,
    review_evidence,
    role_inputs,
    work,
)
from .cli_common import CATALOG, EXAMPLES, _refuse, _refuse_next, rereview_step
from .model import Slate

_ID_FORM = re.compile(r"a[1-9][0-9]*")

ACTIVE_ACT_CATALOG = replace(CATALOG, examples={"act": EXAMPLES["act"]}, frequent=())


def refuse_active_action(args: argparse.Namespace, message: str, problems: list[str]) -> NoReturn:
    _refuse_next(args, message, problems,
                 "refresh the current work: " + clikit.gear_command("cli", "coordination") + " poll",
                 catalog=ACTIVE_ACT_CATALOG)


def _read_input(args: argparse.Namespace) -> Any:
    try:
        return json.loads(sys.stdin.read() if args.input == "-" else clikit.caller_path(args.input).read_text())
    except (OSError, ValueError) as error:
        refuse_active_action(args, "invalid action", [str(error)])


def _assignment(store: coordination.Store, active: dict[str, Any], batch: act_batch.Batch,
                problems: list[act_batch.Problem]) -> tuple[dict[str, Any] | None, bool]:
    """The assignment that the batch may use, and whether the refusal is stale. Adds problems."""
    assignment_id = batch.assignment_id
    if not isinstance(assignment_id, str) or not _ID_FORM.fullmatch(assignment_id):
        return None, True
    assignment = store.state["assignments"].get(assignment_id)
    if not assignment or assignment["executor_seat"] != store.seat:
        problems.append(("input", f"assignment_id {assignment_id} does not belong to this seat"))
        return None, True
    if assignment.get("slate") != active["id"]:
        raise act_batch.BatchRefused(
            [*problems, ("input", f"assignment_id {assignment_id} does not hold work for the active slate"),
             *act_batch.kind_problems(batch)], stale=True)
    if assignment["status"] == "canceled":
        problems.append(("input", f"assignment_id {assignment_id} was canceled; poll for current work"))
        return None, True
    if batch.complete:
        try:
            coordination.check_completion(store, assignment_id, batch.reply)
        except clikit.Refusal as error:
            problems.append(("input", error.message))
            return assignment, True
    return assignment, False


def _transaction(store: coordination.Store, active: dict[str, Any] | None, batch: act_batch.Batch,
                 problems: list[act_batch.Problem]) -> tuple[act_batch.Applied, dict[str, Any]]:
    """Transaction 1: write the batch and close the assignment. Returns the result and the assignment."""
    if active is None:
        raise act_batch.BatchRefused([*problems, ("input", "no active coordination slate"),
                                      *act_batch.kind_problems(batch)], stale=True)
    assignment, stale = _assignment(store, active, batch, problems)
    role = store.state["seats"][store.seat]["role"]
    host = clikit.host() or "claude"
    offered = assignment or {}
    if assignment is not None:
        expanded = []
        for index, value in enumerate(batch.actions):
            if isinstance(value, dict) and "at" in value:
                try:
                    value = coordination_delivery.expand(assignment, value)
                except ValueError as error:
                    problems.append((f"actions[{index}]", str(error)))
            expanded.append(value)
        batch.actions = expanded

    def finish(slate: Slate, saved: Slate) -> list[dict[str, Any]]:
        return plan.completion_events(slate, store.seat, role, offered, host, saved)["workflow"]

    closing = assignment is not None and batch.complete and assignment["status"] == "open"
    completion: Callable[[Slate, Slate], list[dict[str, Any]]] | None = finish if closing else None

    path = ledger.slate_path(store.path / "slates", active["id"])
    applied = act_batch.execute(path, active["id"], batch, actor=store.seat, workflow=active["workflow"],
                                assignment=assignment, coordinated=True, completion=completion,
                                problems=problems, stale=stale,
                                guard=lambda slate: role_inputs.validate_request(slate, main=store.seat == "main"))
    assert assignment is not None
    if applied.wrote:
        active["claim_seq"] = applied.last_seq
        coordination_delivery.submitted(store, active, (row.event for row in applied.results if not row.saved))
        assignment["progress_at"] = time.time()
        if not batch.complete and (left := plan.fixed_angles(applied.slate, assignment["work"])):
            assignment["remaining_angles"] = left
    if batch.complete and assignment["status"] == "open":
        coordination.close_completion(store, assignment, batch.reply, applied.completion_events)
    return applied, assignment


def _next_work(caller: coordination.Caller) -> dict[str, Any]:
    """Step 2: what a non-waiting poll returns. A failure becomes a `retry` or `stopped` result."""
    try:
        return coordination_cli.poll(caller, None, 0, coordination.DEFAULT_TIMEOUT)
    except coordination.Stopped as error:
        return {"status": "stopped", "seat": error.seat}
    except clikit.Refusal as error:
        return {"status": "retry", "reason": error.message}
    except (OSError, ValueError) as error:
        return {"status": "retry", "reason": str(error)}


def cmd_act(args: argparse.Namespace) -> None:
    batch, problems = act_batch.parse(_read_input(args), coordinated=True)
    caller = coordination.Caller.from_environment()
    program = clikit.gear_command("cli", "coordination")
    poll_step = program + " poll"
    steps = {"act_step": clikit.gear_command("converge", "converge") + f" act --input {args.input}",
             "stale_step": "refresh the current work: " + poll_step, "catalog": ACTIVE_ACT_CATALOG}
    slate_id = "the active slate"
    try:
        if batch is None:
            raise act_batch.BatchRefused(problems)
        with coordination.transaction(caller) as store:
            active = coordination.active_slate(store)
            slate_id = active["id"] if active else slate_id
            applied, assignment = _transaction(store, active, batch, list(problems))
            seat = store.seat
            summary = {"assignment_id": assignment["assignment_id"], "status": assignment["status"],
                       "reply": assignment.get("reply")}
    except act_batch.BatchRefused as refusal:
        if batch is not None and any(item.startswith("action: stale inventory") for _, item in refusal.problems):
            steps["stale_step"] = f'close the stale comparison: {program} complete {batch.assignment_id} "inventory changed"; then {poll_step}'
        recorded = f"report the recorded mistake to main with source slate {slate_id}; wait for fresh review work"
        act_batch.refuse(args, refusal, recorded_step=recorded, **steps)
    except ledger.LedgerError as error:
        refuse_active_action(args, "refused", error.problems)
    except clikit.Refusal as error:
        refuse_active_action(args, "refused", [problem for _, problem in error.problems] or [error.message])
    data, lines = act_batch.report(applied)
    lines.append(f"{'COMPLETE' if summary['status'] == 'complete' else 'OPEN'} {summary['assignment_id']}")
    data["assignment"] = summary
    offer = None
    if summary["status"] != "complete":
        next_step: str | None = coordination_cli.act_step(caller, slate_id, summary["assignment_id"],
                                                          open_after=True, phase=assignment["work"]["phase"])
        if "remaining_angles" in assignment:
            next_step = poll_step
    elif seat == "main":
        _, _, next_step = coordination_cli.render(
            "complete", {"assignment_id": summary["assignment_id"], "status": "complete"}, caller, program)
    else:
        polled = _next_work(caller)
        if args.output_mode == "json" and "_presentation" in polled:
            offer = (polled["assignment_id"], polled["_presentation"])
        data["next_work"], work_lines, next_step = coordination_cli.render(
            "poll", polled, caller, program, prose=args.output_mode == "prose")
        lines = work_lines + lines
    data, lines, next_step = coordination_delivery.response(
        caller, summary["assignment_id"], {**data, "next": next_step}, lines, prose=args.output_mode == "prose", offer=offer)
    clikit.emit(args.output_mode, data, lines, next_step)


def _externally_covered(store: coordination.Store, active: dict[str, Any], seat: str) -> bool:
    return coordination.linked(store, seat) or any(
        item.get("slate") == active["id"] and item["executor_seat"] == seat and item.get("advisor_work")
        and item["status"] == "complete" for item in store.state["assignments"].values())


def uncovered_advisors(store: coordination.Store, active: dict[str, Any]) -> list[str]:
    """The advisor seats that lack required external coverage: each seat that got work, or
    every advisor seat when none is covered."""
    advisors = active.get("advisors", [])
    worked = {item["executor_seat"] for item in store.state["assignments"].values()
              if item.get("slate") == active["id"]}
    covered = {seat for seat in advisors if _externally_covered(store, active, seat)}
    missing = [seat for seat in advisors if seat in worked - covered]
    return missing if covered or missing else list(advisors)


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
        if active["advisor_required"] and not _externally_covered(store, active, args.seat):
            _refuse([f"this task requires an external advisor on: {args.seat}", diagnostic])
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
            reservation = coordination.rotate_reservation(store, args.seat, native=caller.host == "codex")
            store.state["seats"][args.seat]["mechanism"] = "native_subagent"
            gaps[args.seat] = diagnostic
        result = {**reservation, "mechanism": "native_subagent", "diagnostic": gaps[args.seat],
                  "profile": native_profiles.profiles(slate, native={args.seat}).get(args.seat)}
        from bootgear_cli.coordination_delivery import native_brief

        if "invitation" in reservation:
            result.update(native_brief(store, args.seat, reservation["invitation"]))
    if result["status"] == "staged":
        clikit.emit(args.output_mode, result, [f"ADVISOR GAP {args.seat} {result['diagnostic']}", "status: staged"],
                    result["recovery"] + ". Retry fallback when capacity returns.")
        return
    clikit.emit(args.output_mode, result,
                [*([result["prompt"]] if result.get("prompt") else []),
                 f"ADVISOR GAP {args.seat} {result['diagnostic']}", f"INVITATION {result['invitation']}",
                 f"join_command: {result['join_command']}"],
                "put join_command in the replacement's private brief. Ask it to run the command in a separate Bash call.")


def finish_problems(store: coordination.Store, active: dict[str, Any], slate: Slate, *, coverage: bool = True) -> list[str]:
    problems = []
    if protocol.slate_phase(slate) != "done":
        problems.append("finish claim work and run cutoff before finishing the slate")
    if active.get("advisor_required") and (missing := uncovered_advisors(store, active)):
        problems.append(f"this task requires an external advisor on: {', '.join(missing)}")
    if any(item.get("slate") == active["id"] for item in coordination_store.open_assignments(store.state)):
        problems.append("complete the active slate's assignments before finishing it")
    return [*problems, *(review_evidence.problems(slate) if coverage else [])]


def cmd_finish(args: argparse.Namespace) -> None:
    if args.force and (not args.reason or not args.reason.strip()):
        _refuse(["finish --force needs a nonempty --reason"])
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
        if problems := finish_problems(store, active, slate, coverage=False):
            _refuse_next(args, "not ready to finish", problems,
                         clikit.gear_command("cli", "coordination") + " poll")
        if not args.force and (missing := review_evidence.problems(slate)):
            _refuse_next(args, "original requirement coverage is incomplete", missing,
                         "resume the existing finder for checks or the existing r1 reader for inventory comparison through review-check; disclose unavailable checks")
        coverage = requirement_display.compact(review_evidence.report(slate)) if slate.request else None
        override = None
        if args.force:
            override = {"reason": args.reason.strip(), "bypassed": ["requirement coverage"], "requirements": coverage}
            active["requirement_override"] = override
        coordination.finish(store)
    data: dict[str, Any] = {"slate": slate_id, "status": "finished"}
    if coverage is not None:
        data["requirements"] = coverage
    if override:
        data["override"] = override
    finish_lines = [f"FINISHED {slate_id}", *requirement_display.lines(coverage)]
    if override:
        finish_lines.append(f"OVERRIDE requirement coverage; reason={override['reason']}")
    fix_now = [row.claim.id for row in protocol.compute_cutoff(slate) if row.result == "fix-now"]
    if not fix_now:
        next_step = None
        if slate.since:
            next_step = (f"record each source repair: {clikit.gear_command('converge', 'converge')} "
                         f"fix-check {slate.since['slate']} --claim <id> --review-slate {slate_id} "
                         '--outcome pass|fail --evidence "<checks run and their result>"')
        if coverage and (coverage["unchecked"] or coverage["open"] or not coverage["inventory_complete"]):
            next_step = "include each unchecked requirement quote and its reason in the final report" + (
                "; then " + next_step if next_step else "")
        clikit.emit(args.output_mode, data, finish_lines, next_step)
        return
    record = (f"{clikit.gear_command('converge', 'converge')} fix-check {slate_id} --claim <id> "
              '--outcome pass|fail --evidence "<checks run and their result>"')
    next_step = (f"return choices to the caller for separate decisions before repair. Test approved patches, then {rereview_step(slate)}. "
                 f"Then record the result for each claim: {record}")
    if coverage and (coverage["unchecked"] or coverage["open"] or not coverage["inventory_complete"]):
        next_step = "include each unchecked requirement quote and its reason in the final report; then " + next_step
    clikit.emit(args.output_mode, {**data, "fix_now": fix_now}, [*finish_lines, f"FIX-NOW {' '.join(fix_now)}"],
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
        older = False
        try:
            ledger.read(ledger.slate_path(store.path / "slates", slate_id), slate_id, workflow=record["workflow"])
        except ledger.OlderSlate:
            older = True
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
            from bootgear_cli.coordination_workflow import release_natives

            release_natives(store, record)
            store.state["active_slate"] = None
    next_step = ("open a fresh review with the normal init inputs: " + clikit.gear_command("converge", "converge")
                 + " init")
    if not older:
        next_step = ("open a fresh review with the normal init inputs; use --corrects " + slate_id
                     + ' --correction-reason "<recorded mistake>" when correcting a decision')
    clikit.emit(args.output_mode, result,
                [f"ABORTED {slate_id} destination={result['destination']} coverage=incomplete",
                 f"reason: {result['reason']}", "bypassed: " + ", ".join(result["bypassed"])],
                next_step)
