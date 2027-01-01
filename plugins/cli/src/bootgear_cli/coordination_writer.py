"""Codex writer tasks use the same assignments and deliveries as planner work."""

from __future__ import annotations

from bootgear_cli import clikit, coordination, coordination_workflow


def idle_writers(session_id: str) -> set[str]:
    """A handback ends work even if Codex still reports the polling turn as running."""
    try:
        store = coordination.observe(coordination.Caller.for_session("codex", session_id))
    except clikit.Refusal:
        return set()
    if not store or store.seat != "main":
        return set()
    return {entry["occupant"]["participant"] for seat, entry in store.state["seats"].items()
            if entry.get("writer") and entry["occupant"] and not store.open_assignment(seat)
            and not any(row["recipient"] == seat and not row["ack"] for row in store.state["deliveries"])}


def authorize(store, seat: str) -> None:
    store.require_main()
    if (store.state["seats"]["main"]["occupant"]["host"] != "codex"
            or seat not in {"impl", "spec-author"}
            or seat in (coordination_workflow.active_slate(store) or {}).get("roster", {})):
        clikit.refuse("Codex main can use only impl and spec-author as writers outside the roster")


def send(store, seat: str, message: str, key: str | None, resume: str | None):
    authorize(store, seat)
    entry = store.state["seats"].get(seat, {})
    if not entry.get("writer") or not (entry.get("invited") or entry.get("occupant")):
        clikit.refuse("reserve a native writer and obtain its invitation first")
    current = store.open_assignment(seat)
    if resume is not None:
        if not current or current["assignment_id"] != resume or not current.get("paused"):
            clikit.refuse("resume only the matching paused writer task")
        result = coordination_workflow.send(store, seat, message, approval_for=resume)
        current.pop("paused")
        return result

    if not key or not key.strip():
        clikit.refuse("supply a stable task key")
    request = "writer:" + coordination._key(seat, key)
    if current and request not in store.state["requests"]:
        clikit.refuse("complete or cancel the current writer assignment before sending another")
    result = coordination_workflow._assign_from_plan(store, seat, "main", message, request_key=request, writer=True)
    if current and current.get("paused") and result["assignment_id"] == current["assignment_id"]:
        return {**result, "status": "paused"}
    return result


def finish(store, seat: str, invitation: str | None, staged: int | None, cancel: str | None):
    """Withdraw a reservation or stop its exact bound writer in one transaction."""
    authorize(store, seat)
    entry = store.state["seats"].get(seat)
    if not entry or not entry.get("writer"):
        clikit.refuse("only a writer can finish this way")
    if staged is not None:
        if not entry.get("staged") or entry["generation"] != staged:
            clikit.refuse("staged generation changed")
    else:
        key = entry.get("bound_invitation") if entry["occupant"] else entry.get("invitation")
        if not key or invitation != f"{store.path.name}/{key}":
            clikit.refuse("use the exact current writer invitation")
    current = store.open_assignment(seat)
    if cancel != (current["assignment_id"] if current else None):
        clikit.refuse("to cancel open work, supply --cancel with its exact assignment ID")
    if current:
        current["status"] = "canceled"
        for row in store.state["deliveries"]:
            if (row["message_id"] == current["message_id"]
                    or row["recipient"] == seat and not row["ack"] and row["kind"] == "message"
                    and row["body"].get("approval_for") == cancel):
                row["ack"] = True
    if entry["occupant"]:
        coordination._stop(store, seat)
    else:
        entry["generation"] += 1
    entry["invitation"] = None
    for name in ("invited", "staged", "launched_at", "bound_invitation"):
        entry.pop(name, None)
    return {"status": "released", "seat": seat}
