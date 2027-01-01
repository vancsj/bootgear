"""Assignment planning, delivery routing, and slate lifecycle."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from bootgear_cli import clikit, coordination

PLANNER_REFUSAL_CODE = 3

coordination_store = coordination.coordination_store

Record = coordination.Record
Store = coordination.Store
Caller = coordination.Caller
DEFAULT_TIMEOUT = coordination.DEFAULT_TIMEOUT
RESTART_GRACE = coordination.RESTART_GRACE
NAME = coordination.NAME
_name = coordination._name
_key = coordination._key
_identity_key = coordination._identity_key
transaction = coordination.transaction
observe = coordination.observe
_read = coordination._read
_lock = coordination._lock
_state_path = coordination._state_path
_raise_if_stopped = coordination._raise_if_stopped
_idle_exit = coordination._idle_exit
linked = coordination.linked


def activate(store: Store, slate_id: str, plugin: str, command: str) -> Record:
    store.require_main()
    _name(slate_id, "slate ID")
    _name(plugin, "planner plugin")
    _name(command, "planner command")
    if store.state["active_slate"] is not None:
        clikit.refuse("finish the active slate or abort it before opening another")
    if slate_id in store.state["slates"]:
        clikit.refuse(f"slate ID is already in use: {slate_id}")
    participants = {_identity_key(value["occupant"]): seat for seat, value in store.state["seats"].items()
                    if value["occupant"]}
    record = {"id": slate_id, "planner": [plugin, command], "workflow": [], "participants": participants}
    store.state["slates"][slate_id] = record
    store.state["active_slate"] = slate_id
    return record


def active_slate(store: Store) -> Record | None:
    return store.state["slates"].get(store.state["active_slate"])


def workflow_for(slate_path: Path, slate_id: str) -> list[Record]:
    if slate_path.parent.name != "slates":
        return []
    with saved_store(slate_path) as store:
        return store.state["slates"].get(slate_id, {}).get("workflow", []) if store else []


@contextmanager
def saved_store(slate_path: Path) -> Iterator[Store | None]:
    path = slate_path.parent.parent
    record = path / "store.json"
    if slate_path.parent.name == "slates" and record.is_file():
        with _lock(path / ".lock", DEFAULT_TIMEOUT):
            index = coordination_store.read_index(record, path.name)
            yield Store(path, coordination_store.load_state(path, index), "")
    else:
        yield None


@contextmanager
def saved_workflow(slate_path: Path, slate_id: str) -> Iterator[list[Record]]:
    with saved_store(slate_path) as store:
        yield store.state["slates"].get(slate_id, {}).get("workflow", []) if store else []


def finish(store: Store) -> None:
    store.require_main()
    slate = active_slate(store)
    if slate is None:
        clikit.refuse("no active coordination slate")
    if any(item.get("slate") == slate["id"]
           for item in coordination_store.open_assignments(store.state)):
        clikit.refuse("complete the active slate's assignments before finishing it")
    release_natives(store, slate)
    store.state["active_slate"] = None


def release_natives(store: Store, slate: Record) -> None:
    """Wake slate workers through stopped bindings and preserve outer seats."""
    for seat in slate.get("roster", {}):
        entry = store.state["seats"].get(seat)
        if not entry or entry.get("mechanism") == "advisor":
            continue
        if entry.get("occupant") and entry["occupant"].get("participant"):
            coordination._stop(store, seat)
        elif entry["occupant"] is None:
            entry.update(invitation=None, generation=entry["generation"] + 1)
        else:
            continue
        for name in ("invited", "launched_at", "staged"):
            entry.pop(name, None)


def advisor_launch(store: Store, seat: str) -> Record | None:
    active = active_slate(store)
    if active is None or seat not in active.get("advisors", ()):
        return None
    record = store.state["seats"][seat]
    token = record["invitation"]
    if record.get("mechanism") != "advisor" or record["occupant"] or not token or record.get("launched_at") is not None:
        return None
    argv: list[str] | None = active.get("advisor_launches", {}).get(seat)
    if not argv:
        return None
    invitation = f"{store.path.name}/{token}"
    values = {"{seat}": seat, "{invitation}": invitation}
    command = shlex.join([values.get(word, word) for word in argv])
    return {"kind": "launch", "status": "ready", "seat": seat, "invitation": invitation, "launch": command}


def _planner_request(store: Store, completion: Record | None = None) -> Record:
    slate = active_slate(store)
    assert slate is not None
    request = {"slate": planner_slate(slate), "store": str(store.path), "seat": store.seat,
               "role": store.state["seats"][store.seat]["role"]}
    if completion is not None:
        request["complete"] = {key: value for key, value in completion.items()
                               if key not in {"presentations", "responses"}}
    elif store.seat == "main":
        request["pending_advisors"] = [seat for seat in slate.get("advisors", ()) if advisor_launch(store, seat)]
    return request


def planner_slate(slate: Record | None) -> Record | None:
    """Keep delivery bookkeeping out of the provider's planning inputs."""
    return ({key: value for key, value in slate.items() if key not in {"delivery_history", "reports"}}
            if slate is not None else None)


def _planner(request: Record, timeout: float) -> Record | None:
    argv = clikit.gear_argv(*request["slate"]["planner"])
    try:
        result = subprocess.run(argv, input=json.dumps(request), text=True, capture_output=True,
                                check=False, timeout=timeout)
        if result.returncode == PLANNER_REFUSAL_CODE:
            step = clikit.gear_command("cli", "coordination") + " poll" if request.get("complete") else None
            raise clikit.Refusal(result.stderr.strip() or f"coordination planner refused with code {result.returncode}",
                                 next_step=step)
        if result.returncode:
            clikit.refuse(f"coordination planner failed: {result.stderr.strip() or result.returncode}")
        plan = json.loads(result.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        clikit.refuse(f"coordination planner failed: {error}")
    return plan


def _admit_plan(store: Store, slate: Record, plan: Record | None) -> Record | None:
    if plan is None:
        return None
    if isinstance(plan, dict) and set(plan) == {"launch"}:
        seat = plan["launch"]
        launch = advisor_launch(store, seat) if store.seat == "main" and isinstance(seat, str) else None
        if launch is None:
            clikit.refuse("coordination planner failed: invalid advisor launch")
        return launch
    if (not isinstance(plan, dict) or set(plan) != {"batch", "receiver", "message", "work"}
            or not isinstance(plan["batch"], str) or not plan["batch"]
            or not isinstance(plan["receiver"], str) or plan["receiver"] not in store.state["seats"]
            or not isinstance(plan["message"], str) or not plan["message"].strip()
            or not _valid_work(plan["work"])):
        clikit.refuse("coordination planner failed: invalid work")
    batch = _key(slate["id"], store.seat, plan["batch"])
    if batch in store.state["requests"]:
        return None
    summary = _assign_from_plan(store, store.seat, plan["receiver"], plan["message"],
                                request_key=batch, slate=slate["id"], work=plan["work"], batch=plan["batch"])
    return store.state["assignments"][summary["assignment_id"]]


def _valid_work(work: object) -> bool:
    if not isinstance(work, dict) or not isinstance(work.get("phase"), str):
        return False
    actions = work.get("actions")
    return isinstance(actions, list) and bool(actions) and all(
        isinstance(action, dict) and isinstance(action.get("input"), dict)
        and isinstance(action["input"].get("action"), str) for action in actions
    )


def _check_message(store: Store, seat: str, message: str) -> None:
    if seat not in store.state["seats"] or seat == store.seat:
        clikit.refuse(f"unknown or invalid recipient seat: {seat}")
    entry = store.state["seats"][seat]
    if entry.get("writer") and not (entry["occupant"] or entry["invitation"] or entry.get("staged")
                                    or entry.get("bound_invitation") or store.open_assignment(seat)):
        clikit.refuse("This writer has finished. Main must reserve it again before anyone sends a message.")
    if not message.strip():
        clikit.refuse("provide message text")


def send(store: Store, seat: str, message: str, *, approval_for: str | None = None) -> Record:
    _check_message(store, seat, message)
    body = {"sender_seat": store.seat, "message": message}
    if approval_for:
        body["approval_for"] = approval_for
    item = store.delivery(seat, "message", body)
    return {"message_id": item["message_id"], "status": "sent"}


def _assign_from_plan(store: Store, executor: str, receiver: str, message: str, *,
                      request_key: str | None = None, **attributes: Any) -> Record:
    if not isinstance(message, str) or not message.strip():
        clikit.refuse("coordination planner failed: assignment description is required")
    if executor not in store.state["seats"] or receiver not in store.state["seats"]:
        clikit.refuse("coordination planner failed: unknown assignment seat")
    if request_key and request_key in store.state["requests"]:
        existing = store.state["requests"][request_key]
        assignment = store.state["assignments"][existing]
        if (assignment["executor_seat"] != executor or assignment["receiver_seat"] != receiver
                or assignment["message"] != message):
            clikit.refuse("coordination planner failed: request key identifies different work")
        return {"assignment_id": existing, "status": assignment["status"]}
    assignment_id = f"a{store.next_number('next_assignment')}"
    summary = {"assignment_id": assignment_id, "status": "open"}
    item = store.delivery(executor, "assignment",
                          {**summary, "executor_seat": executor, "receiver_seat": receiver,
                           "message": message, **attributes})
    store.state["assignments"][assignment_id] = {**item, "progress_at": time.time()}
    if request_key:
        store.state["requests"][request_key] = assignment_id
    return summary


class _PlanNeeded(Exception):
    def __init__(self, request: Record):
        self.request = request


_PlanResult = Record | clikit.Refusal | None


def _checked_plan(current: Record, request: Record | None, result: _PlanResult) -> Record | None:
    if request != current:
        raise _PlanNeeded(current)
    if isinstance(result, clikit.Refusal):
        raise result
    return result


def _pending(store: Store, acknowledge: str | None = None) -> Record | None:
    from bootgear_cli import coordination_delivery

    deliveries = [row for row in store.state["deliveries"] if row["recipient"] == store.seat]
    if acknowledge:
        if not re.fullmatch(r"m[1-9][0-9]*(?:,m[1-9][0-9]*)*", acknowledge):
            clikit.refuse("poll --ack takes a message ID or comma-separated IDs such as m1,m2")
        identifiers = set(acknowledge.split(","))
        items = [row for row in deliveries if row["message_id"] in identifiers]
        if len(items) != len(identifiers):
            clikit.refuse("message does not belong to the polling seat")
        for item in items:
            item["ack"] = True
    if store.state["seats"][store.seat].get("writer") and (store.open_assignment() or {}).get("paused"):
        return {"status": "paused"}
    unread = [row["body"] for row in deliveries if not row["ack"]
              and row["body"]["kind"] in coordination_delivery.COMMUNICATION]
    if unread:
        return coordination_delivery.communication_batch(unread)
    return next((row["body"] for row in deliveries if not row["ack"]
                 and row["body"]["kind"] == "assignment"), None) or store.open_assignment()


def validate_ack(caller: Caller, acknowledge: str | None) -> None:
    if acknowledge is None:
        return
    store = observe(caller)
    if store is None:
        _raise_if_stopped(_read(_state_path(caller)), caller)
        clikit.refuse(coordination.NO_SEAT)
    _pending(store, acknowledge)


def _poll(store: Store, acknowledge: str | None, request: Record | None, result: _PlanResult,
          idle_token: str | None = None) -> Record:
    if work := _pending(store, acknowledge):
        return work
    slate = active_slate(store)
    if slate is not None and (store.seat == "main" or store.seat in slate.get("roster", {})):
        current = _planner_request(store)
        if work := _admit_plan(store, slate, _checked_plan(current, request, result)):
            return work
    if progress := coordination.joining(store):
        return progress
    if result := _idle_exit(store):
        return result
    if idle_token:
        from bootgear_cli import coordination_wait

        if coordination_wait.yield_idle(store, idle_token):
            return {"status": "idle", "yielded": True}
    return {"status": "idle"}


def _planned_transaction(caller: Caller, timeout: float,
                         apply: Callable[[Store, Record | None, _PlanResult], Record], *,
                         accept_stopped: bool = False, deadline: float | None = None,
                         retry_changed: bool = False) -> Record:
    deadline = time.monotonic() + timeout if deadline is None else deadline
    request: Record | None = None
    result: _PlanResult = None
    while True:
        try:
            with transaction(caller, max(0, deadline - time.monotonic()), accept_stopped=accept_stopped) as store:
                try:
                    from bootgear_cli import coordination_delivery

                    return coordination_delivery.project(store, apply(store, request, result))
                except _PlanNeeded:
                    if retry_changed and request is not None:
                        return {"status": "retry", "reason": "planning inputs changed; poll again"}
                    raise
        except _PlanNeeded as needed:
            # Leave the lock before running Gear. Recheck work and slate state before committing.
            request = needed.request
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                clikit.refuse("coordination computation timed out")
            try:
                result = coordination._planner(request, remaining)
            except clikit.Refusal as error:
                result = error


def poll(caller: Caller, acknowledge: str | None, timeout: float = DEFAULT_TIMEOUT,
         idle_token: str | None = None, *, recheck: Store | None = None) -> Record:
    from bootgear_cli import coordination_discovery, coordination_report

    def read(store, request, plan):
        if recheck is not None and (store.seat != recheck.seat or
                store.state["seats"][store.seat]["generation"] != recheck.state["seats"][recheck.seat]["generation"]):
            raise coordination.Stopped(recheck.seat)
        result = _poll(store, acknowledge, request, plan, idle_token)
        if recheck is not None and result.get("kind"):
            from bootgear_cli import participant_evidence

            participant_evidence.record_delivery(store)
        return result

    deadline = time.monotonic() + timeout
    result = _planned_transaction(caller, timeout, read, accept_stopped=True, deadline=deadline, retry_changed=True)
    if result.get("status") != "idle" or (caller.host == "codex" and caller.participant):
        return result
    snapshot = observe(caller)
    if snapshot is None:
        clikit.refuse(coordination.NO_SEAT)
    if snapshot.seat != "main":
        return result
    report = coordination_report.compute(snapshot, deadline, publish=True)
    with transaction(caller, max(0, deadline - time.monotonic()), accept_stopped=True) as store:
        if work := _pending(store):
            from bootgear_cli import coordination_delivery

            return coordination_delivery.project(store, work)
        if coordination_discovery.snapshot_key(store) == coordination_discovery.snapshot_key(snapshot):
            from bootgear_cli import coordination_wait

            for row in report.get("blocked", []):
                seat = row["seat"]
                entry = store.state["seats"][seat]
                if (entry.get("staged") and not entry.get("writer") and entry["occupant"] is None
                        and coordination_wait.available(store, caller.host, seat)):
                    reservation = coordination.reserve(store, seat, entry["role"])
                    from bootgear_cli.coordination_delivery import native_brief

                    brief = native_brief(store, seat, reservation["invitation"])
                    return {**reservation, **brief, "kind": "launch", "mechanism": "native_subagent",
                            "launch": f"start the native {entry['role']} participant; its first command is {brief['join_command']}"}
            return report
        return {"status": "retry", "reason": "report inputs changed; poll again"}


def complete(caller: Caller, assignment_id: str, message: str | None,
             timeout: float = DEFAULT_TIMEOUT) -> Record:
    return _planned_transaction(caller, timeout,
                                lambda store, request, plan: _complete(store, assignment_id, message, request, plan))


def _complete(store: Store, assignment_id: str, message: str | None,
              request: Record | None, result: _PlanResult) -> Record:
    assignment, summary = check_completion(store, assignment_id, message)
    if summary is not None:
        return summary
    workflow: list[Record] = []
    if "slate" in assignment:
        plan = _checked_plan(_planner_request(store, assignment), request, result)
        if not isinstance(plan, dict) or set(plan) != {"workflow"} or not isinstance(plan["workflow"], list):
            clikit.refuse("coordination planner failed: invalid completion")
        workflow = plan["workflow"]
    return close_completion(store, assignment, message, workflow)


def check_completion(store: Store, assignment_id: str, message: str | None) -> tuple[Record, Record | None]:
    """Refuse a completion that the seat cannot make. Return the assignment, and the summary of a repeated completion."""
    if not re.fullmatch(r"a[1-9][0-9]*", assignment_id):
        clikit.refuse("complete takes an assignment ID such as a1; acknowledge messages with poll --ack")
    assignment = store.state["assignments"].get(assignment_id)
    if assignment is None or assignment["executor_seat"] != store.seat:
        clikit.refuse("assignment can only be completed by its executor seat")
    if assignment["status"] == "canceled":
        clikit.refuse("assignment was canceled; poll for current work")
    if assignment.get("paused"):
        clikit.refuse("main must approve the paused task first")
    if assignment.get("writer") and (not message or not message.strip()):
        clikit.refuse("supply a nonempty writer handback")
    summary = {"assignment_id": assignment_id, "status": "complete"}
    if assignment["status"] == "complete":
        if assignment["reply"] != message:
            clikit.refuse("assignment already completed with a different reply")
        return assignment, summary
    if "slate" in assignment:
        active = active_slate(store)
        if active is None or active["id"] != assignment["slate"]:
            clikit.refuse("assignment does not belong to the active slate")
    return assignment, None


def close_completion(store: Store, assignment: Record, message: str | None, workflow: list[Record]) -> Record:
    """Close an open assignment: add the workflow events, then send the reply to the receiver."""
    summary = {"assignment_id": assignment["assignment_id"], "status": "complete"}
    if "slate" in assignment:
        active = active_slate(store)
        assert active is not None
        active["workflow"].extend(workflow)
        assignment["advisor_work"] = linked(store, store.seat)
    assignment.update(status="complete", reply=message)
    for delivery in store.state["deliveries"]:
        if delivery["message_id"] == assignment["message_id"]:
            delivery["ack"] = True
            break
    if "slate" not in assignment or assignment["receiver_seat"] != "main" or message:
        store.delivery(assignment["receiver_seat"], "result", {**summary, "message": message})
    return summary


def blocked(store: Store, message: str) -> Record:
    if store.seat == "main":
        clikit.refuse("main already owns the workflow")
    if not message.strip():
        clikit.refuse("blocked requires a description")
    assignment = store.open_assignment()
    if assignment and assignment.get("writer"):
        assignment["paused"] = True
    return store.delivery("main", "blocked", {"seat": store.seat, "message": message,
                                               **({"paused": True} if assignment and assignment.get("paused") else {}),
                                               "assignment_id": assignment["assignment_id"]
                                               if assignment else None})
