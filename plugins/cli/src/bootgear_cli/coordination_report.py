"""Combine open work with calculated participant liveness and activeness."""

from __future__ import annotations

import re
import time

from bootgear_cli import (
    clikit,
    coordination,
    coordination_discovery,
    coordination_store,
    participant_evidence,
)


def active(store: coordination.Store) -> bool:
    return bool(coordination.joining(store) or store.state["active_slate"] or any(coordination_store.actionable(store.state)))


def finish_step() -> str:
    command = clikit.gear_command("converge", "converge")
    return f"Run {command} converged, then {command} gate and {command} render. Check the outcome, then {command} finish."


def _work(store: coordination.Store, ready: list[coordination.Record]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    assignments, deliveries = coordination_store.actionable(store.state)
    for row in ready:
        result.setdefault(row["seat"], []).extend(row["subjects"])
    for assignment in assignments:
        description = "writer task" if assignment.get("writer") else (
            assignment.get("message") or assignment.get("work", {}).get("phase", "work"))
        result.setdefault(assignment["executor_seat"], []).append(
            f"{assignment['assignment_id']}: {description}")
    for row in deliveries:
        result.setdefault(row["recipient"], []).append(f"{row['message_id']}: unread {row['kind']}")
    return {seat: list(dict.fromkeys(subjects)) for seat, subjects in result.items()}


def _recovery(seat: str, entry: coordination.Record) -> str:
    identity = entry["occupant"]
    if identity is None:
        command = clikit.gear_command("cli", "coordination")
        return f"Reserve the seat: {command} reserve {seat} {entry['role']}" + (" --writer" if entry.get("writer") else "")
    if identity.get("participant"):
        return (f"resume saved native agent {identity['participant']} for seat {seat}. "
                "Replace only after resume fails")
    return f"resume the advisor for seat {seat}; replace its seat only after resume fails"


def _may_reply(store: coordination.Store) -> bool:
    """An outer worker can send a result. A retained reviewer waits for a request."""
    pending: set[str] = set()
    for row in store.state["deliveries"]:
        if row["kind"] == "message":
            body = row["body"]
            if body["sender_seat"] == "main":
                pending.add(row["recipient"])
            elif row["recipient"] == "main":
                pending.discard(body["sender_seat"])
    reviewers = {seat for slate in store.state["slates"].values() for seat in slate.get("roster", {})}
    for name, entry in store.state["seats"].items():
        if name == "main" or entry.get("writer") or not entry["occupant"] or (name in reviewers and name not in pending):
            continue
        status, evidence = participant_evidence._load_status(
            store.path, entry["occupant"], entry["generation"], time.time())
        ended = evidence and (evidence.get("ended_at") is not None or evidence.get("native_status") == "ended")
        if not ended or status["activeness"] != "inactive":
            return True
    return False


def compute(store: coordination.Store, deadline: float, *, publish: bool = False) -> coordination.Record:
    from bootgear_cli import native_activity

    errors = []
    try:
        discovery = coordination_discovery.read(store, deadline, publish=publish)
    except coordination_discovery.InputsChanged as error:
        return {"status": "retry", "reason": str(error)}
    except (clikit.Refusal, OSError, ValueError) as error:
        errors.append(error.message if isinstance(error, clikit.Refusal) else str(error))
        discovery = {"ready": [], "dependencies": []}
    commands = [clikit.gear_command(*slate["planner"]) + " cutoff " + slate["id"]
                for slate in store.state["slates"].values() if slate.get("cutoff_pending")]
    if not errors and not active(store) and not discovery["ready"] and not _may_reply(store):
        if commands:
            return {"status": "main-work", "participants": {}, "commands": commands}
        if store.state["slates"] or store.state["assignments"] or store.state["deliveries"]:
            return {"status": "idle", "participants": {}, "wait": False}
        return {"status": "ready", "participants": {}}
    try:
        sample = native_activity.read_all(
            store, deadline, pending_seats={row["seat"] for row in discovery["ready"]})
    except (OSError, TimeoutError, ValueError) as error:
        errors.append(str(error))
        sample = {"participants": {}, "refreshes": []}

    participants = sample["participants"]
    blocked, unknown, main_work = [], [], []
    now = time.time()
    progress = coordination.joining(store)
    joining = {row["seat"] for row in progress["joining"]} if progress else set()
    work = _work(store, discovery["ready"])
    for seat, subjects in work.items():
        if seat == "main":
            main_work.extend(subjects)
            continue
        if seat in joining:
            continue
        entry = store.state["seats"][seat]
        identity = entry["occupant"]
        observation = participants.get(seat, {
            "liveness": "unknown", "activeness": "unknown", "diagnostic": "participant evidence is unavailable",
            "poll_at": None,
        })
        if identity is not None and observation["activeness"] == "active":
            continue
        polled = observation.get("poll_at")
        age = max(0, now - polled) if polled is not None else None
        if (identity is not None and not identity.get("participant")
                and observation["liveness"] == "live"
                and age is not None and age < participant_evidence.HEARTBEAT_TTL):
            continue
        row = {"seat": seat, "identity": identity, "subjects": subjects,
               "recovery": _recovery(seat, entry), "liveness": observation["liveness"],
               "activeness": observation["activeness"], "pending": observation.get("pending", False)}
        if identity is not None and (observation["liveness"] == "unknown"
                                     or observation["activeness"] == "unknown"):
            if identity.get("participant"):
                due = any(seat in item["seats"] for item in sample["refreshes"])
                row["recovery"] = coordination.native_recovery(seat, entry, due=due)
            else:
                row["recovery"] = f"check the advisor session for seat {seat}. Resume it if it stopped"
            unknown.append({**row, "diagnostic": observation.get("diagnostic") or "participant status is unknown"})
        else:
            if identity:
                host = identity["host"]
                row["wake"] = (clikit.gear_command("cli", "coordination", host=host) + " poll"
                               if identity.get("participant") else
                               f"Use your cli:gear path to run <gear> --host {host} cli coordination poll")
            blocked.append({**row, "last_poll_age": age, "stale": age is not None and age > 600})

    result = {"status": "idle", "participants": participants}
    if discovery.get("state") == "done" and not work:
        result.update(status="done")
    if commands:
        result.update(status="main-work", commands=commands)
    if progress:
        result.update(progress)
    if main_work:
        result.update(status="main-work", main_work=main_work)
    if blocked:
        result.update(status="blocked", blocked=blocked)
    if unknown:
        result["unknown"] = unknown
        if not blocked:
            result["status"] = "unknown"
    if sample["refreshes"]:
        result["refreshes"] = sample["refreshes"]
        result.update(status="native-status-refresh", **sample["refreshes"][0])
    if errors:
        result["diagnostics"] = errors
        if result["status"] in {"idle", "done"}:
            result["status"] = "unavailable"
    return result


# An assignment or message subject, as `_work` writes it: `a12: <text>`, `m13: <text>`.
_ID_SUBJECT = re.compile(r"[am]\d+: ")


def _owes(subjects: list[str], *, short: bool = False) -> str:
    """Subjects grouped by first word with a count; an assignment or message subject stays as
    written."""
    groups: dict[str, int | None] = {}
    for subject in subjects:
        if _ID_SUBJECT.match(subject):
            groups[subject] = None
        else:
            action = subject.split(maxsplit=1)[0]
            groups[action] = (groups.get(action) or 0) + 1
    if short:
        return ", ".join(key if count is None else f"{count} {key}" for key, count in groups.items())
    return "; ".join(key if count is None else f"{key} x{count}" for key, count in groups.items())


def lines(result: coordination.Record, *, include_next: bool = True, poll_program: str | None = None) -> list[str]:
    output = [] if poll_program else [f"status: {result['status']}"]
    if include_next and result["status"] == "done":
        output.append("next: " + finish_step())
    if reason := result.get("reason"):
        output.append(f"reason: {reason}")
    for row in result.get("joining", []):
        overdue = row["remaining"] == 0
        output.append(f"seat: {row['seat']} {'join overdue' if overdue else 'joining'}")
        output.append("recovery: check the original agent and its launch output; preserve its seat" if overdue
                      else "recovery: wait for the original agent to join")
    for index, row in enumerate(result.get("blocked", []), 1):
        if poll_program:
            seat = row["seat"]
            agent = (row["identity"] or {}).get("participant")
            stopped = row["liveness"] == "not-live"
            state = "has no agent" if not row["identity"] else "stopped" if stopped else "is idle"
            output.append(f"{seat} {state}. It still owes {_owes(row['subjects'], short=True)}.")
            if agent:
                output.append(f"{index}. Resume agent {agent} with this message: Run {row['wake']}")
                if stopped:
                    output.append(f"   If it does not resume, run: {poll_program} replace {seat}")
            elif row["identity"]:
                output.append(f"{index}. Resume the advisor for {seat} with this message: {row['wake']}")
                if stopped:
                    output.append(f"   If it does not resume, run: {poll_program} replace {seat}")
            else:
                output.append(f"{index}. {row['recovery']}")
            continue
        age = "never-polled" if row["last_poll_age"] is None else f"last poll {row['last_poll_age']:.1f}s ago"
        flag = " STALE" if row["stale"] else ""
        output.append(f"seat: {row['seat']} liveness: {row['liveness']} activeness: {row['activeness']} "
                      f"pending: {row['pending']}; "
                      f"owes: {_owes(row['subjects'])}; {age}{flag}")
        output.append(f"recovery: {row['recovery']}")
        if row.get("wake"):
            output.append(f"wake: {row['seat']}: {row['wake']}")
    for row in result.get("unknown", []):
        output.append(f"unknown: {row['seat']} pending: {row['pending']}: {row['diagnostic']}; {row['recovery']}")
    output.extend(f"main: open work: {subject}" for subject in result.get("main_work", []))
    for refresh in result.get("refreshes", []):
        output.append(f"refresh: call {refresh['tool']} without filters in root {refresh['root_id']}")
    output.extend(f"diagnostic: {error}" for error in result.get("diagnostics", []))
    return output
