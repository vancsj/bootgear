"""Persistent seats, assignments and deliveries for a shared host."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import time
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from bootgear_cli import clikit, coordination_store

DEFAULT_TIMEOUT = coordination_store.DEFAULT_TIMEOUT
HEARTBEAT_TTL = 10
RESTART_GRACE = 720
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*")
PARTICIPANT_ENV = "BOOTGEAR_COORDINATION_PARTICIPANT"
HOST_CALLER = ":host"
MAIN_COORDINATION_COMMANDS = frozenset({"init", "status", "reserve", "replace", "release", "launched", "capacity"})
NO_SEAT = ("participant has no seat in this coordination store. Join with the full invitation. "
           "If that fails, report the error to your launcher.")
CODEX_WAIT = 1700

Record = coordination_store.Record
_StoreBusy = coordination_store.StoreBusy
_read = coordination_store.read_json
_write = coordination_store.write_json
_lock = coordination_store.lock


def poll_command(program: str, host: str | None = None) -> str:
    """The waiting poll of main and listeners."""
    wait = CODEX_WAIT if (host or clikit.host()) == "codex" else 3000
    return f"{program} poll --wait {wait}"


def poll_how(host: str | None, command: str) -> str:
    """Give the host the exact waiting command, including any acknowledgements."""
    if host == "codex":
        return ("Run this code to wait for work.\n```js\n"
                '// @exec: {"yield_time_ms": 1800000}\n'
                f'let r = await tools.exec_command({{cmd: {json.dumps(command)}, yield_time_ms: 1000}});\n'
                'let out = r.output;\n'
                'while (r.session_id) {\n'
                '  r = await tools.write_stdin({session_id: r.session_id, chars: "", yield_time_ms: 300000});\n'
                '  out += r.output;\n'
                '}\ntext(out);\n'
                'text({exit_code: r.exit_code ?? null, failed: r.exit_code !== 0});\n```')
    if host == "claude":
        return command + ". Run it in the background. A task notification wakes you when it returns."
    return command


def native_recovery(seat: str, entry: Record, *, due: bool = True) -> str:
    from bootgear_cli import participant_evidence

    identity = entry["occupant"]
    tool = participant_evidence.STATUS_TOOL[identity["host"]]
    check = f"call {tool} without filters" if due else f"check the {tool} result"
    return (f"{check}. Verify the owner of {seat} ({identity['participant']}). Wait if running. "
            "If unavailable or unmatched, check completion notifications. Preserve uncertain owners. "
            "Resume if the full list confirms absence or the owner ended. "
            f"If confirmed gone and resume fails, use release {seat} then reserve {seat} {entry['role']}"
            + (" --writer" if entry.get("writer") else ""))


def _name(value: str, label: str) -> str:
    if not NAME.fullmatch(value):
        clikit.refuse(f"invalid {label}: {value!r}", code=2)
    return value


def _key(*values: str) -> str:
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def _seat(role: str, *, invitation: str | None = None,
          occupant: Record | None = None) -> Record:
    return {"role": role, "invitation": invitation, "occupant": occupant,
            "generation": 1 if occupant else 0}


@dataclass(frozen=True)
class Caller:
    root: Path
    shared_host_id: str
    host: str
    participant: str | None

    @classmethod
    def from_environment(cls) -> Caller:
        participant = os.environ.get(PARTICIPANT_ENV)
        if not participant:
            clikit.refuse("no coordination caller binding; Gear must be the only command in the Bash call: "
                          "no chain, pipe or redirect; a leading `cd <path> &&` is allowed")
        return cls.from_host_event(None if participant == HOST_CALLER else participant)

    @classmethod
    def from_host_event(cls, participant: str | None = None) -> Caller:
        shared_host_id = (os.environ.get("BOOTGEAR_COORDINATION_ROOT_SESSION_ID")
                          if clikit.host() == "pi" else None) or clikit.session_id()
        host = clikit.host()
        if not shared_host_id or not host:
            clikit.refuse("run inside a Claude Code, Codex or Pi host with a shared host ID")
        return cls.for_session(host, shared_host_id, participant)

    @classmethod
    def for_session(cls, host: str, shared_host_id: str, participant: str | None = None) -> Caller:
        path = os.environ.get("BOOTGEAR_COORDINATION_DIR")
        root = clikit.caller_path(path) if path else Path.home() / ".bootgear" / "coordination"
        return cls(root.resolve(), _name(shared_host_id, "shared host ID"), host, participant)

    def identity(self) -> Record:
        return {"host": self.host, "shared_host_id": self.shared_host_id,
                "participant": self.participant}

    @property
    def path(self) -> Path:
        return self.root / self.shared_host_id


def _directory(caller: Caller) -> None:
    caller.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    caller.root.chmod(0o700)


def initialize(caller: Caller, timeout: float) -> Record:
    if caller.participant:
        clikit.refuse("main must initialize the coordination store")
    _directory(caller)
    with _lock(caller.root / ".lock", timeout):
        _detach_stopped(caller)
        if caller.path.is_symlink():
            clikit.refuse("this host already joined a coordination store")
        caller.path.mkdir(mode=0o700, exist_ok=True)
        path = caller.path / "store.json"
        if not path.exists():
            _write(path, coordination_store.new_index(
                caller.shared_host_id, _seat("main", occupant=caller.identity())))
        else:
            coordination_store.read_index(path, caller.shared_host_id)
    return {"seat": "main", "status": "ready"}


@dataclass(frozen=True)
class Store:
    path: Path
    state: Record
    seat: str
    index: Record | None = None

    def require_main(self) -> None:
        if self.seat != "main":
            clikit.refuse("this operation requires the main seat")

    def next_number(self, counter: str) -> int:
        number = self.state[counter]
        self.state[counter] = number + 1
        return number

    def delivery(self, recipient: str, kind: str, body: Record) -> Record:
        item = {"message_id": f"m{self.next_number('next_message')}", "kind": kind, **body}
        self.state["deliveries"].append({"recipient": recipient, "body": item, "ack": False,
                                         "message_id": item["message_id"], "kind": kind})
        return item

    def open_assignment(self, seat: str | None = None) -> Record | None:
        return next((item for item in coordination_store.open_assignments(self.state)
                     if item["executor_seat"] == (seat or self.seat)), None)


class Stopped(RuntimeError):
    def __init__(self, seat: str):
        super().__init__(seat)
        self.seat = seat


def _state_path(caller: Caller) -> Path:
    path = caller.path.resolve()
    record = path / "store.json"
    if path.parent != caller.root or not record.is_file():
        clikit.refuse("no coordination store for this host; initialize or join one")
    return record


def _occupant_seat(state: Record, caller: Caller) -> str | None:
    identity = caller.identity()
    return next((seat for seat, entry in state["seats"].items() if entry["occupant"] == identity), None)


def observe(caller: Caller) -> Store | None:
    record = _state_path(caller)
    index = coordination_store.read_index(record, record.parent.name)
    state = coordination_store.load_state(record.parent, index)
    seat = _occupant_seat(state, caller)
    return Store(record.parent, state, seat, index) if seat is not None else None


def _raise_if_stopped(state: Record, caller: Caller) -> None:
    if seat := state.get("stopped", {}).get(_identity_key(caller.identity())):
        raise Stopped(seat)


@contextmanager
def transaction(caller: Caller, timeout: float = DEFAULT_TIMEOUT, *,
                accept_stopped: bool = False) -> Iterator[Store]:
    record = _state_path(caller)
    try:
        with _lock(record.parent / ".lock", timeout):
            index = coordination_store.read_index(record, record.parent.name)
            state = coordination_store.load_state(record.parent, index)
            if accept_stopped:
                _raise_if_stopped(state, caller)
            seat = _occupant_seat(state, caller)
            if seat is None:
                if _identity_key(caller.identity()) in state.get("stopped", {}):
                    raise clikit.Refusal("participant has no seat after release or replacement.",
                                         next_step="Stop this turn. Main handles recovery.")
                clikit.refuse(NO_SEAT)
            store = Store(record.parent, state, seat, index)
            yield store
            updated = coordination_store.publish(record.parent, index, state)
            if updated != index:
                _write(record, updated)
    except _StoreBusy:
        if accept_stopped:
            _raise_if_stopped(coordination_store.read_index(record, record.parent.name), caller)
        raise


def _invitation(store: Store) -> str:
    pending = {record["invitation"] for record in store.state["seats"].values()}
    while (key := uuid4().hex[:8]) in pending:
        pass
    return key


def _invitation_parts(invitation: str) -> tuple[str, str]:
    owner, delimiter, key = invitation.partition("/")
    if not delimiter or not NAME.fullmatch(owner) or not re.fullmatch(r"[0-9a-f]{8}", key):
        clikit.refuse("invalid coordination invitation. Copy the full store ID, slash and eight lowercase hex digits.", code=2)
    return owner, key


def reserve(store: Store, seat: str, role: str, *, writer: bool = False, advisor: bool = False) -> Record:
    store.require_main()
    _name(seat, "seat")
    _name(role, "role")
    existing = store.state["seats"].get(seat)
    if advisor:
        active = store.state["slates"].get(store.state["active_slate"], {})
        if (writer or seat in active.get("roster", {})
                or existing and existing.get("mechanism") != "advisor" and existing.get("invitation")):
            clikit.refuse("reserve a separate external advisor outside the roster")
    if writer:
        from bootgear_cli import coordination_writer

        coordination_writer.authorize(store, seat)
        if role != seat:
            clikit.refuse("writer seat and role must match")
    if existing and bool(existing.get("writer")) != writer:
        clikit.refuse("cannot change writer status or put a writer on the roster")
    if existing and (existing["role"] != role or existing["occupant"]):
        clikit.refuse(f"seat is already reserved or occupied: {seat}")
    if not existing:
        existing = store.state["seats"][seat] = _seat(role, invitation=_invitation(store))
    elif existing["invitation"] is None:
        existing["invitation"] = _invitation(store)
    if writer:
        existing.update(writer=True, mechanism="native_subagent")
    if advisor:
        existing["mechanism"] = "advisor"
    return _reservation(store, seat, existing, "reserved")


def _reservation(store: Store, seat: str, record: Record, status: str) -> Record:
    from bootgear_cli import coordination_wait

    active = store.state["slates"].get(store.state["active_slate"], {})
    native = (seat in active.get("roster", {}) and record.get("mechanism") != "advisor"
              and (seat not in active.get("advisors", ()) or record.get("mechanism") == "native_subagent"))
    if native or record.get("writer"):
        owner = store.state["seats"]["main"]["occupant"]["host"]
        if not (owner == "codex" and record.get("invited")) and not coordination_wait.available(store, owner, seat):
            record.pop("invited", None)
            record["staged"] = True
            if record.get("writer"):
                record["invitation"] = None
            return {"seat": seat, "role": record["role"], "status": "staged",
                    **({"generation": record["generation"]} if record.get("writer") else {}),
                    "owners": coordination_wait.owners(store, seat),
                    "recovery": coordination_wait.capacity_recovery(store, seat)}
        record.pop("staged", None)
        record["invited"] = True
    return {"seat": seat, "role": record["role"], "status": status,
            **({"writer": True} if record.get("writer") else {}),
            "invitation": f"{store.path.name}/{record['invitation']}"}


def launched(store: Store, invitation: str) -> Record:
    """Confirm one launch without changing liveness or extending its join deadline."""
    store.require_main()
    owner, key = _invitation_parts(invitation)
    if owner != store.path.name:
        clikit.refuse("invitation belongs to another store. Run launched from the issuing session.")
    for seat, record in store.state["seats"].items():
        if record.get("invitation") == key and record["occupant"] is None:
            record.setdefault("launched_at", time.time())
            return {"status": "joining", "seat": seat, "invitation": invitation}
        if record.get("bound_invitation") == key and record["occupant"]:
            return {"status": "joined", "seat": seat}
    clikit.refuse("no matching reservation. Check the original invitation and seat status.")


def joining(store: Store) -> Record | None:
    """Show launch progress without granting replacement permission."""
    if store.seat != "main":
        return None
    rows = [{"seat": seat, "invitation": f"{store.path.name}/{entry['invitation']}",
             **({"join_command": native_join_command(f"{store.path.name}/{entry['invitation']}",
                                                     store.state["seats"]["main"]["occupant"]["host"])}
                if entry.get("mechanism") == "native_subagent"
                or (entry.get("invited") and entry.get("mechanism") != "advisor") else {}),
             "remaining": max(0, 300 - (time.time() - entry["launched_at"]))}
            for seat, entry in store.state["seats"].items()
            if entry.get("launched_at") is not None and entry["occupant"] is None and entry["invitation"]]
    if not rows:
        return None
    from bootgear_cli.coordination_delivery import role_input

    for row in rows:
        if row["remaining"] == 0 and "join_command" in row and (selected := role_input(store, row["seat"])):
            row["prompt"] = selected["opening"]
    return {"status": "join-overdue" if any(row["remaining"] == 0 for row in rows) else "joining",
            "joining": rows}


def native_join_command(invitation: str, host: str) -> str:
    return shlex.join([*clikit.gear_argv("cli", "coordination", host=host), "join", invitation])


def replace(caller: Caller, seat: str, timeout: float = DEFAULT_TIMEOUT) -> Record:
    from bootgear_cli import participant_evidence

    snapshot = observe(caller)
    if snapshot is None:
        clikit.refuse(NO_SEAT)
    snapshot.require_main()
    previous = snapshot.state["seats"].get(seat)
    if not previous or seat == "main":
        clikit.refuse(f"cannot replace seat: {seat}")
    occupant = previous["occupant"]
    generation = previous["generation"]
    evidence_lock = (participant_evidence.participant_lock(snapshot.path, occupant, generation)
                     if occupant else nullcontext())
    record_path = snapshot.path / "store.json"
    with _lock(snapshot.path / ".lock", timeout), evidence_lock:
        index = coordination_store.read_index(record_path, snapshot.path.name)
        state = coordination_store.load_state(snapshot.path, index)
        current = state["seats"].get(seat)
        if (not current or current["occupant"] != occupant or current["generation"] != generation):
            clikit.refuse("seat binding changed; refresh participant status, then retry")
        if occupant:
            observation = participant_evidence.read_status(
                snapshot.path, occupant, generation, now=time.time())
            if observation["liveness"] == "unknown":
                unknown = f"seat status is unknown: {seat}; "
                if occupant.get("participant"):
                    clikit.refuse(unknown + native_recovery(seat, current))
                if caller.host == "pi":
                    clikit.refuse(unknown + "the Pi extension maintains the poll; retry after its next poll")
                command = poll_command(clikit.gear_command("cli", "coordination", host=caller.host), caller.host)
                clikit.refuse(f"seat status is unknown: {seat}. {poll_how(caller.host, command)}")
            if observation["liveness"] == "live":
                clikit.refuse(f"seat is live: {seat}")
            if time.time() < observation["restart_until"]:
                clikit.refuse(f"seat is in restart grace: {seat}")
        record = _seat(current["role"], invitation=_invitation(Store(snapshot.path, state, "main")))
        record["generation"] = generation + 1
        if occupant:
            state.setdefault("stopped", {})[_identity_key(occupant)] = seat
        if "mechanism" in current:
            record["mechanism"] = current["mechanism"]
        if current.get("writer"):
            record["writer"] = True
        slate = state["slates"].get(state["active_slate"])
        if slate and seat in slate.get("roster", {}):
            record["mechanism"] = "advisor" if seat in slate.get("advisors", ()) else "native_subagent"
            slate.get("advisor_gaps", {}).pop(seat, None)
        state["seats"][seat] = record
        result = _reservation(Store(snapshot.path, state, "main"), seat, record, "replaced")
        if (slate and seat in slate.get("roster", {}) and record.get("mechanism") != "advisor"
                and "invitation" in result):
            from bootgear_cli.coordination_delivery import native_brief

            result.update(native_brief(Store(snapshot.path, state, "main"), seat, result["invitation"]))
        updated = coordination_store.publish(snapshot.path, index, state)
        _write(record_path, updated)
    return result


def rotate_reservation(store: Store, seat: str, *, native: bool = False) -> Record:
    """Give an empty seat a new invitation inside its current transaction."""
    store.require_main()
    current = store.state["seats"].get(seat)
    if seat == "main" or not current or current["occupant"]:
        clikit.refuse(f"cannot rotate reservation: {seat}")
    record = _seat(current["role"], invitation=_invitation(store))
    record["generation"] = current["generation"] + 1
    if native:
        record["mechanism"] = "native_subagent"
    elif "mechanism" in current:
        record["mechanism"] = current["mechanism"]
    store.state["seats"][seat] = record
    return _reservation(store, seat, record, "replaced")


def _link(caller: Caller, store_path: Path) -> bool:
    if caller.path == store_path:
        return False
    if caller.path.is_symlink() and caller.path.resolve() == store_path:
        return False
    _detach_stopped(caller)
    if caller.path.exists() or caller.path.is_symlink():
        clikit.refuse("this host already has a coordination store")
    caller.path.symlink_to(store_path.name, target_is_directory=True)
    return True


def _identity_key(identity: Record) -> str:
    return _key(identity["host"], identity["shared_host_id"], identity["participant"] or "")


def _detach_stopped(caller: Caller) -> None:
    if not caller.path.is_symlink():
        return
    record = _state_path(caller)
    state = _read(record)
    if _identity_key(caller.identity()) in state.get("stopped", {}) and _occupant_seat(state, caller) is None:
        caller.path.unlink()


def _bind(state: Record, seat: str, identity: Record) -> None:
    active = state["slates"].get(state["active_slate"])
    if active is None:
        return
    previous = active["participants"].setdefault(_identity_key(identity), seat)
    if previous != seat:
        clikit.refuse("this participant already held a different seat on the active slate")


def join(caller: Caller, invitation: str, timeout: float) -> Record:
    owner, key = _invitation_parts(invitation)
    path = caller.root / owner
    if path.is_symlink() or not (path / "store.json").is_file():
        clikit.refuse("no coordination store for this invitation. Check the store ID with your launcher.")
    if caller.path == path and not caller.participant:
        clikit.refuse("native participants need a bound participant ID to join")
    with _lock(caller.root / ".lock", timeout), _lock(path / ".lock", timeout):
        state_path = path / "store.json"
        index = coordination_store.read_index(state_path, path.name)
        state = coordination_store.load_state(path, index)
        identity = caller.identity()
        for seat, record in state["seats"].items():
            if record["occupant"] == identity:
                clikit.refuse(f"participant already holds a seat: {seat}")
        for seat, record in state["seats"].items():
            if record["invitation"] == key and record["occupant"] is None:
                from bootgear_cli import coordination_wait

                mechanism = record.get("mechanism")
                if mechanism == "advisor" and caller.path == path:
                    clikit.refuse("this seat requires an external advisor")
                if mechanism == "native_subagent" and caller.path != path:
                    clikit.refuse("this invitation is for a native participant")
                if caller.path == path and not coordination_wait.available(
                        Store(path, state, "main"), caller.host, seat, joining=True):
                    owners = ", ".join(coordination_wait.owners(Store(path, state, "main"), seat))
                    clikit.refuse(f"native worker capacity is full; owners: {owners}. "
                                  + coordination_wait.capacity_recovery(Store(path, state, "main"), seat))
                _bind(state, seat, identity)
                now = time.time()
                record.pop("launched_at", None)
                record.pop("invited", None)
                record.pop("staged", None)
                record["bound_invitation"] = key
                record.update(occupant=identity, invitation=None, generation=record["generation"] + 1)
                state.setdefault("stopped", {}).pop(_identity_key(identity), None)
                for assignment in coordination_store.open_assignments(state):
                    if assignment["executor_seat"] == seat:
                        assignment["progress_at"] = now
                from bootgear_cli.coordination_delivery import role_brief

                prompt = role_brief(Store(path, state, seat), seat)
                linked = _link(caller, path)
                try:
                    updated = coordination_store.publish(path, index, state)
                    _write(state_path, updated)
                except OSError:
                    if linked:
                        caller.path.unlink()
                    raise
                return {"status": "joined", "seat": seat, "role": record["role"],
                        **({"prompt": prompt} if prompt else {})}
        used = any(record.get("bound_invitation") == key for record in state["seats"].values())
        condition = "Key already used" if used else "No vacant seat matches the key"
        clikit.refuse(f"coordination invitation is no longer valid. {condition}. "
                      "Check the full invitation. If it matches, notify your launcher.")


def _stop(store: Store, seat: str) -> None:
    record = store.state["seats"][seat]
    occupant = record["occupant"]
    store.state.setdefault("stopped", {})[_identity_key(occupant)] = seat
    record.pop("launched_at", None)
    record.pop("invited", None)
    record.update(occupant=None, generation=record["generation"] + 1)


def release(caller: Caller, seat: str, timeout: float, *, finish_writer: str | None = None,
            staged_generation: int | None = None, cancel: str | None = None) -> Record:
    with transaction(caller, timeout) as store:
        store.require_main()
        record = store.state["seats"].get(seat)
        if finish_writer is not None or staged_generation is not None or cancel is not None:
            from bootgear_cli import coordination_writer

            return coordination_writer.finish(store, seat, finish_writer, staged_generation, cancel)
        if seat == "main":
            clikit.refuse("cannot release main. Keep the main seat until coordination ends.")
        if record is None:
            clikit.refuse(f"cannot release unknown seat {seat}. Check the seat name in its reservation.")
        if record["occupant"] is None:
            if record.get("launched_at") is not None:
                command = clikit.gear_command("cli", "coordination")
                raise clikit.Refusal(f"seat {seat} is still joining.", next_step=(
                    f"Check the launch output. Only after confirmed failure, run {command} replace {seat}"))
            clikit.refuse(f"seat {seat} has no occupant or pending launch. Skip release.")
        _stop(store, seat)
    return {"status": "released", "seat": seat}


def linked(store: Store, seat: str) -> bool:
    occupant = store.state["seats"][seat]["occupant"]
    return occupant is not None and occupant["shared_host_id"] != store.path.name


def heartbeat(store: Store, *, restarting: bool = False, background: bool = False) -> None:
    from bootgear_cli import participant_evidence

    participant_evidence.write_heartbeat(store, restarting=restarting)


def _idle_exit(store: Store) -> Record | None:
    if not linked(store, store.seat):
        return None
    from bootgear_cli import participant_evidence

    main = participant_evidence.read_all(store)["participants"]["main"]
    if main["activeness"] != "inactive":
        return None
    last_active = max((value for value in (main["activity_at"], main["poll_at"])
                       if isinstance(value, (int, float))), default=None)
    if last_active is None or time.time() <= last_active + RESTART_GRACE:
        return None
    if any(store.seat in (item["executor_seat"], item["receiver_seat"])
           for item in coordination_store.open_assignments(store.state)):
        return None
    _stop(store, store.seat)
    return {"status": "stopped", "seat": store.seat}



_WORKFLOW_EXPORTS = {
    "activate", "active_slate", "workflow_for", "saved_store", "saved_workflow", "finish",
    "advisor_launch", "_planner_request", "_planner", "_admit_plan", "_valid_work",
    "_assign_from_plan", "_PlanNeeded", "_checked_plan", "_pending", "validate_ack",
    "_poll", "_planned_transaction", "poll", "complete", "_complete", "check_completion",
    "close_completion", "send", "blocked",
}


def __getattr__(name: str) -> Any:
    if name not in _WORKFLOW_EXPORTS:
        raise AttributeError(name)
    from bootgear_cli import coordination_workflow

    return getattr(coordination_workflow, name)
