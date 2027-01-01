"""Write participant evidence separately from the coordination index."""

from __future__ import annotations

import hashlib
import json
import shlex
import time
from contextlib import contextmanager
from pathlib import Path

from bootgear_cli import clikit, coordination_store

HEARTBEAT_TTL = 10.0
POLL_TTL = 1.0
ACTIVITY_TTL = 120.0
NATIVE_TURN_TTL = 900.0
STATUS_TOOL = {"claude": "ListAgents", "codex": "collaboration.list_agents", "pi": "bootgear_worker_status"}
RESTART_GRACE = 720
Record = coordination_store.Record


def _key(identity: Record, generation: int) -> str:
    values = [identity["host"], identity["shared_host_id"], identity.get("participant") or "", generation]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def _paths(root: Path, identity: Record, generation: int) -> tuple[Path, Path]:
    key = _key(identity, generation)
    directory = root / "participants"
    return directory / f"{key}.json", directory / ".locks" / f"{key}.lock"


@contextmanager
def participant_lock(root: Path, identity: Record, generation: int):
    _path, lock_path = _paths(root, identity, generation)
    lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with coordination_store.lock(lock_path, coordination_store.DEFAULT_TIMEOUT):
        yield


def _new(identity: Record, generation: int) -> Record:
    return {"schema_version": 1, "identity": dict(identity), "generation": generation,
            "heartbeat_at": None, "restart_at": None, "poll_at": None, "poll_token": None,
            "last_tool_at": None, "last_model_at": None, "last_activity_at": None,
            "ended_at": None, "lifecycle_active": False, "in_flight": {},
            "status_query": None, "native_check_at": None,
            "native_status": None, "native_status_at": None, "native_diagnostic": ""}


def _load(path: Path, identity: Record, generation: int) -> Record:
    value = coordination_store.read_json(path)
    if (not isinstance(value, dict) or value.get("schema_version") != 1
            or value.get("identity") != identity or value.get("generation") != generation):
        raise ValueError("participant evidence does not match the current binding")
    return value


def _update(root: Path, identity: Record, generation: int, change) -> Record:
    path, lock_path = _paths(root, identity, generation)
    lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with coordination_store.lock(lock_path, coordination_store.DEFAULT_TIMEOUT):
        try:
            value = _load(path, identity, generation)
        except FileNotFoundError:
            value = _new(identity, generation)
        change(value, time.time())
        coordination_store.write_json(path, value)
    return value


def _binding(store, seat: str | None = None) -> tuple[Record, int]:
    name = seat or store.seat
    entry = store.state["seats"].get(name)
    if not entry or not entry.get("occupant"):
        clikit.refuse(f"seat has no participant: {name}")
    return entry["occupant"], entry["generation"]


def write_heartbeat(store, *, restarting: bool = False) -> None:
    identity, generation = _binding(store)

    def update(value: Record, now: float) -> None:
        if restarting:
            value["restart_at"] = now
        else:
            value.update(heartbeat_at=now, restart_at=None)

    _update(store.path, identity, generation, update)


def reminder_state(value):
    """Keep actionable fields and discard elapsed measurements."""
    ignored = {"participants", "last_poll_age", "stale", "remaining"}
    if isinstance(value, dict):
        state = {key: reminder_state(item) for key, item in value.items() if key not in ignored}
        if "remaining" in value:
            state["overdue"] = value["remaining"] == 0
        return state
    if isinstance(value, list):
        return [reminder_state(item) for item in value]
    return value


def reminder_changed(store, report: Record | None, missing_poll: bool, *, reset: bool = False) -> bool:
    """Compare actionable reminder state without changing the workflow index."""
    identity, generation = _binding(store)

    fingerprint = {"slate": store.state["active_slate"],
                   "generations": {seat: entry["generation"] for seat, entry in store.state["seats"].items()},
                   "missing_poll": missing_poll,
                   "report": reminder_state(report)}
    changed = False

    def update(value: Record, _now: float) -> None:
        nonlocal changed
        changed = reset or value.get("reminder") != fingerprint
        value["reminder"] = None if reset else fingerprint

    _update(store.path, identity, generation, update)
    return changed


def start_poll(store, token: str) -> Record | None:
    identity, generation = _binding(store)

    def update(value: Record, now: float) -> None:
        previous = value.get("poll_at")
        age = now - previous if isinstance(previous, (int, float)) else None
        if value.get("poll_token") and age is not None and 0 <= age < POLL_TTL:
            clikit.refuse("poll heartbeat is already fresh; collect the active poll before starting another")
        value.update(poll_at=now, poll_token=token)
        value.pop("poll_state", None)
        if "idle_at" in (value.get("poll_report") or {}):
            value["poll_report"] = None

    return _update(store.path, identity, generation, update).get("poll_report")


def refresh_poll(store, token: str) -> None:
    identity, generation = _binding(store)

    def update(value: Record, now: float) -> None:
        if value.get("poll_token") != token:
            clikit.refuse("the active poll lease changed")
        value["poll_at"] = now

    _update(store.path, identity, generation, update)


def request_yield(store, seat: str) -> bool:
    """The caller holds the store lock. The signal belongs to this lease only."""
    identity, generation = _binding(store, seat)
    with participant_lock(store.path, identity, generation):
        if not poll_valid(store, seat)[0]:
            return False
        path, _ = _paths(store.path, identity, generation)
        value = _load(path, identity, generation)
        if value.get("poll_state") != "idle":
            return False
        value["poll_state"] = "yield"
        coordination_store.write_json(path, value)
        return True


def _delivered(value: Record, now: float) -> None:
    value["empty_waits"] = 0
    if value.get("lifecycle_active"):
        value["last_activity_at"] = now


def record_delivery(store) -> None:
    identity, generation = _binding(store)
    _update(store.path, identity, generation, _delivered)


def end_poll(store, token: str, report: Record | None = None, *, empty: bool | None = None) -> bool:
    """Close the lease, account for its result and collect any last yield request atomically."""
    identity, generation = _binding(store)
    requested = False

    def update(value: Record, now: float) -> None:
        nonlocal requested
        if value.get("poll_token") != token:
            if empty is not None:
                clikit.refuse("the active poll lease changed")
            return
        requested = value.pop("poll_state", None) == "yield"
        value.update(poll_token=None, poll_report=report)
        if empty is False:
            _delivered(value, now)
        elif empty and not requested:
            value["empty_waits"] = value.get("empty_waits", 0) + 1

    _update(store.path, identity, generation, update)
    return requested


def begin_status_refresh(store, tool_use_id: str | None) -> None:
    if store.seat != "main" or not tool_use_id:
        return
    identity, generation = _binding(store, "main")
    _update(store.path, identity, generation,
            lambda value, now: value.update(status_query={"tool_use_id": tool_use_id, "started_at": now}))


def finish_status_refresh(store, tool_use_id: str | None,
                          statuses: dict[str, str], diagnostic: str = "", *,
                          participant: str | None = None) -> None:
    if store.seat != "main" or not tool_use_id:
        return
    root_identity, root_generation = _binding(store, "main")
    observed_at: float | None = None

    def finish_root(value: Record, timestamp: float) -> None:
        nonlocal observed_at
        query = value.get("status_query")
        if not isinstance(query, dict) or query.get("tool_use_id") != tool_use_id:
            return
        # Use query start so delayed replies cannot revive activity ended by Stop.
        observed_at = query["started_at"]
        value.update(status_query=None, native_check_at=timestamp)

    root = _update(store.path, root_identity, root_generation, finish_root)
    if observed_at is None:
        return
    checked_at = observed_at
    for entry in store.state["seats"].values():
        identity = entry.get("occupant")
        if not identity or not identity.get("participant") or entry.get("mechanism") == "advisor":
            continue
        if participant is not None and identity["participant"] != participant:
            continue
        native_status = statuses.get(identity["participant"])
        if native_status is None and identity["host"] == "codex":
            path = root.get("native_paths", {}).get(entry.get("bound_invitation"))
            if path:
                native_status = statuses.get(path)

        def finish_child(value: Record, timestamp: float, status=native_status) -> None:
            latest_activity = max(value.get(field) or 0 for field in
                                  ("last_activity_at", "last_tool_at", "last_model_at"))
            if (checked_at <= (value.get("ended_at") or 0)
                    or checked_at < latest_activity
                    or status is None and value.get("ended_at") is not None
                    and value["ended_at"] >= latest_activity):
                return
            value.update(native_check_at=timestamp, native_status=status,
                         native_status_at=checked_at if status else None,
                         native_diagnostic=diagnostic or ("native status did not identify this participant"
                                                          if status is None else ""))
            if status == "ended":
                value.update(ended_at=checked_at, lifecycle_active=False)
                value["in_flight"].clear()

        _update(store.path, identity, entry["generation"], finish_child)


def _gear_verb(command: object) -> str | None:
    if not isinstance(command, str):
        return None
    try:
        tokens = shlex.split(command.split("&&")[-1])
    except ValueError:
        return None
    while tokens and (tokens[0] in {"env", "/usr/bin/env"} or tokens[0].startswith("BOOTGEAR_COORDINATION_PARTICIPANT=")):
        tokens.pop(0)
    try:
        gear = next(index for index, token in enumerate(tokens) if Path(token).name == "gear")
    except StopIteration:
        return None
    route = tokens[gear + 1:]
    for offset in range(len(route) - 2):
        if route[offset:offset + 3] == ["cli", "coordination", "heartbeat"]:
            return "heartbeat"
        if route[offset:offset + 3] == ["cli", "coordination", "poll"]:
            return "poll"
    return None


def record_hook_event(store, host: str, payload: Record) -> None:
    event = payload.get("hook_event_name")
    root_id = payload.get("session_id")
    participant = payload.get("agent_id")
    if (not isinstance(root_id, str) or not root_id or participant is not None
            and (not isinstance(participant, str) or not participant)):
        return
    if event in {"SubagentStart", "SubagentStop"} and participant is None:
        return
    tool_input = payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    binding = next(((seat, entry) for seat, entry in store.state["seats"].items()
                    if entry.get("occupant") and entry["occupant"].get("host") == host
                    and entry["occupant"].get("shared_host_id") == root_id
                    and entry["occupant"].get("participant") == participant), None)
    if binding is None:
        return
    _seat, entry = binding
    identity, generation = entry["occupant"], entry["generation"]

    verb = _gear_verb(command) if payload.get("tool_name") == "Bash" else None
    if verb == "heartbeat":
        return
    if host == "claude":
        from bootgear_cli.coordination_wait import transcript_evidence

        path = payload.get("agent_transcript_path") if event in {"SubagentStart", "SubagentStop"} else payload.get("transcript_path")
        if path is not None or event in {"PreToolUse", "PostToolUse"}:
            duration, cursor = transcript_evidence(path)
            watch = [path, cursor] if participant is None and cursor is not None else None
            _update(store.path, identity, generation,
                    lambda value, _now: value.update(cache_duration=duration, input_watch=watch))
    if verb == "poll":
        return

    def update(value: Record, timestamp: float) -> None:
        request_key = (f":model:{payload.get('request_id', '')}" if event == "PostModelRequest"
                       else str(payload.get("tool_use_id") or ""))
        if (event in {"PostToolUse", "PostToolUseFailure", "PostModelRequest"}
                and participant is not None and value.get("ended_at") is not None
                and request_key not in value["in_flight"]):
            return
        if event in {"PreToolUse", "PostToolUse", "PostToolUseFailure"}:
            if participant is not None:
                value["lifecycle_active"] = True
            tool_id = payload.get("tool_use_id")
            if event == "PreToolUse":
                if tool_id:
                    value["in_flight"][str(tool_id)] = timestamp
                value["last_tool_at"] = timestamp
            else:
                if tool_id:
                    value["in_flight"].pop(str(tool_id), None)
                value["last_tool_at"] = timestamp
        elif event in {"PreModelRequest", "PostModelRequest"}:
            if participant is not None:
                value["lifecycle_active"] = True
            value["last_model_at"] = timestamp
            request_key = f":model:{payload.get('request_id', '')}"
            if event == "PreModelRequest":
                value["in_flight"][request_key] = timestamp
            else:
                value["in_flight"].pop(request_key, None)
        elif event == "SubagentStart":
            value.update(last_activity_at=timestamp, lifecycle_active=True)
        elif event in {"SubagentStop", "Stop"}:
            value.update(ended_at=timestamp, lifecycle_active=False, native_status=None,
                         native_status_at=None, native_check_at=None, native_diagnostic="")
            value["in_flight"].clear()
        elif event == "UserPromptSubmit":
            value.update(last_activity_at=timestamp, lifecycle_active=participant is not None)
        else:
            return

    _update(store.path, identity, generation, update)


def _unknown(identity: Record | None, diagnostic: str) -> Record:
    return {"identity": identity, "liveness": "unknown", "activeness": "unknown",
            "diagnostic": diagnostic, "heartbeat_at": None, "restart_at": None,
            "restart_until": 0, "poll_at": None, "activity_at": None}


def _derive_status(identity: Record, value: Record, now: float) -> Record:
    ended_at = value.get("ended_at") or 0
    in_flight = value.get("in_flight") or {}
    native = bool(identity.get("participant"))
    active_request = any(started_at > ended_at and (not native or 0 <= now - started_at < NATIVE_TURN_TTL)
                         for started_at in in_flight.values())
    candidates = [value.get("last_tool_at"), value.get("last_model_at"), value.get("last_activity_at")]
    activity_at = max((item for item in candidates if isinstance(item, (int, float))), default=None)
    turn_open = native and bool(value.get("lifecycle_active") or in_flight)
    activity_ttl = NATIVE_TURN_TTL if turn_open else ACTIVITY_TTL
    recent_activity = (activity_at is not None and activity_at > ended_at
                       and 0 <= now - activity_at < activity_ttl)
    poll_at = value.get("poll_at")
    poll_active = bool(value.get("poll_token") and isinstance(poll_at, (int, float))
                       and 0 <= now - poll_at < POLL_TTL)
    native_status_at = value.get("native_status_at")
    native_status_fresh = (isinstance(native_status_at, (int, float))
                           and 0 <= now - native_status_at < (NATIVE_TURN_TTL if native else ACTIVITY_TTL))
    native_active = (native_status_fresh and native_status_at is not None
                     and native_status_at > ended_at and value.get("native_status") == "running")
    native_ended = (value.get("native_status") == "ended" and isinstance(native_status_at, (int, float))
                    and native_status_at >= ended_at and native_status_at >= (activity_at or 0))
    active = poll_active or (not native_ended and (active_request or recent_activity or native_active))
    stale_child = (bool(identity.get("participant")) and not active and not native_ended
                   and (turn_open or value.get("native_status") == "running"
                        and isinstance(native_status_at, (int, float)) and native_status_at > ended_at))
    heartbeat_at = value.get("heartbeat_at")
    live_heartbeat = isinstance(heartbeat_at, (int, float)) and 0 <= now - heartbeat_at <= HEARTBEAT_TTL
    liveness = "live" if live_heartbeat or active else "not-live"
    unknown = not active and (stale_child or value.get("native_check_at") is not None
                             and value.get("native_status") is None)
    if unknown and not live_heartbeat:
        liveness = "unknown"
    restart_at = value.get("restart_at")
    return {"identity": identity, "liveness": liveness,
            "activeness": "active" if active else "unknown" if unknown else "inactive",
            "diagnostic": (value.get("native_diagnostic") or "participant activity expired; refresh native status") if unknown else "",
            "heartbeat_at": heartbeat_at, "restart_at": restart_at,
            "restart_until": restart_at + RESTART_GRACE if isinstance(restart_at, (int, float)) else 0,
            "poll_at": poll_at, "activity_at": activity_at,
            "native_check_at": value.get("native_check_at"),
            "native_status": value.get("native_status"),
            "native_diagnostic": value.get("native_diagnostic") or ""}


def _load_status(root: Path, identity: Record | None, generation: int, now: float) -> tuple[Record, Record | None]:
    if identity is None:
        return _unknown(None, "seat has no participant"), None
    path, _lock_path = _paths(root, identity, generation)
    try:
        value = _load(path, identity, generation)
    except FileNotFoundError:
        return _unknown(identity, "participant evidence is missing"), None
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return _unknown(identity, f"participant evidence is unavailable: {error}"), None
    return _derive_status(identity, value, now), value


def _status(root: Path, identity: Record | None, generation: int, now: float) -> Record:
    return _load_status(root, identity, generation, now)[0]


def read_status(root: Path, identity: Record | None, generation: int, *, now: float | None = None) -> Record:
    return _status(root, identity, generation, time.time() if now is None else now)


def read_all(store, *, now: float | None = None, pending_seats: set[str] | None = None) -> Record:
    timestamp = time.time() if now is None else now
    participants = {}
    bindings = {}
    evidence_by_seat = {}
    assignments, unread = coordination_store.actionable(store.state)
    pending = {assignment["executor_seat"] for assignment in assignments}
    pending.update(pending_seats or ())
    for seat, entry in store.state["seats"].items():
        identity = entry.get("occupant")
        generation = entry.get("generation", 0)
        bindings[seat] = (identity, generation)
        status, evidence = _load_status(store.path, identity, generation, timestamp)
        evidence_by_seat[seat] = evidence
        native = entry.get("mechanism") == "native_subagent" or bool(
            identity and identity.get("participant"))
        evidence_missing = identity is None or not _paths(store.path, identity, generation)[0].exists()
        status["pending"] = seat in pending and native and evidence_missing
        participants[seat] = status

    try:
        current = coordination_store.read_index(store.path / "store.json", store.path.name)
        for seat, (identity, generation) in bindings.items():
            entry = current["seats"].get(seat)
            if not entry or entry.get("occupant") != identity or entry.get("generation") != generation:
                participants[seat] = _unknown(identity, "seat binding changed while reading participant evidence")
    except (OSError, ValueError, clikit.Refusal) as error:
        for seat, identity_generation in bindings.items():
            identity, _generation = identity_generation
            participants[seat] = _unknown(identity, f"coordination index changed while reading evidence: {error}")
    refreshes = []
    main_identity = store.state["seats"].get("main", {}).get("occupant")
    if store.seat == "main" and main_identity:
        root_evidence = evidence_by_seat.get("main")
        query = root_evidence.get("status_query") if root_evidence else None
        pending_work = pending | {row["recipient"] for row in unread}
        unknown_native = [seat for seat, entry in store.state["seats"].items()
                          if seat in pending_work and entry.get("occupant")
                          and entry["occupant"].get("participant") and entry.get("mechanism") != "advisor"
                          and participants[seat]["activeness"] == "unknown"]
        due = [seat for seat in unknown_native
               if not evidence_by_seat[seat] or evidence_by_seat[seat].get("native_status") == "running"
               or not isinstance(evidence_by_seat[seat].get("native_check_at"), (int, float))
               or timestamp - evidence_by_seat[seat]["native_check_at"] >= 300]
        if due and not query:
            host = main_identity["host"]
            refreshes.append({"host": host, "root_id": main_identity["shared_host_id"],
                              "tool": STATUS_TOOL[host],
                              "seats": due})
    return {"participants": participants, "refreshes": refreshes}


def poll_valid(store, seat: str = "main", *, now: float | None = None, reminder: bool = False) -> tuple[bool, str]:
    entry = store.state["seats"].get(seat)
    if not entry or not entry.get("occupant"):
        return False, "the seat has no participant"
    path, _lock_path = _paths(store.path, entry["occupant"], entry.get("generation", 0))
    try:
        value = _load(path, entry["occupant"], entry.get("generation", 0))
    except FileNotFoundError:
        return False, "poll heartbeat is missing"
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return False, f"poll heartbeat is unavailable: {error}"
    poll_at = value.get("poll_at")
    timestamp = time.time() if now is None else now
    age = timestamp - poll_at if isinstance(poll_at, (int, float)) else None
    if reminder and not value.get("poll_token") and entry["occupant"]["host"] == "codex":
        idle = (value.get("poll_report") or {}).get("idle_at")
        if isinstance(idle, (int, float)) and 0 <= timestamp - idle < HEARTBEAT_TTL:
            return True, ""
    if not value.get("poll_token") or age is None or not 0 <= age < POLL_TTL:
        return False, "no fresh poll heartbeat"
    return True, ""
