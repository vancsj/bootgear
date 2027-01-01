"""Keep the coordination index small and publish immutable work records."""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
import time
from collections import UserDict
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any

from bootgear_cli import clikit

DEFAULT_TIMEOUT = 5.0
SCHEMA_VERSION = 1
Record = dict[str, Any]
RECORD_KINDS = {"assignments", "deliveries", "slates"}


class StoreBusy(clikit.Refusal):
    pass


def read_json(path: Path) -> Record:
    with path.open(encoding="utf-8") as source:
        return json.load(source)


def write_json(path: Path, value: Record) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=f".{path.name}.", delete=False) as target:
        temporary = Path(target.name)
        try:
            json.dump(value, target, ensure_ascii=False)
            target.write("\n")
            target.flush()
            os.fsync(target.fileno())
            target.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


@contextmanager
def lock(path: Path, timeout: float) -> Iterator[None]:
    deadline = time.monotonic() + timeout
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise StoreBusy("coordination store is busy; retry the command")
                time.sleep(min(remaining, 0.02))
        yield
    finally:
        os.close(fd)


def new_index(shared_host_id: str, main_seat: Record) -> Record:
    return {
        "schema_version": SCHEMA_VERSION,
        "shared_host_id": shared_host_id,
        "seats": {"main": main_seat},
        "records": {"assignments": {}, "deliveries": [], "slates": {}},
        "requests": {},
        "next_assignment": 1,
        "next_message": 1,
        "active_slate": None,
        "stopped": {},
    }


def validate(index: Record, shared_host_id: str | None = None) -> None:
    version = index.get("schema_version")
    if version != SCHEMA_VERSION:
        clikit.refuse(f"unsupported coordination store schema version: {version!r}")
    if shared_host_id is not None and index.get("shared_host_id") != shared_host_id:
        clikit.refuse("coordination store belongs to a different shared host")
    required = {"schema_version", "shared_host_id", "seats", "records", "requests",
                "next_assignment", "next_message", "active_slate", "stopped"}
    if set(index) != required or not isinstance(index.get("seats"), dict):
        clikit.refuse("invalid coordination store index")
    records = index.get("records")
    if not isinstance(records, dict) or set(records) != RECORD_KINDS:
        clikit.refuse("invalid coordination record index")
    if (not isinstance(records["assignments"], dict) or not isinstance(records["deliveries"], list)
            or not isinstance(records["slates"], dict) or not isinstance(index.get("requests"), dict)
            or not isinstance(index.get("stopped"), dict)
            or not isinstance(index.get("next_assignment"), int) or not isinstance(index.get("next_message"), int)):
        clikit.refuse("invalid coordination store index")
    invalid = []
    for delivery in records["deliveries"]:
        if not isinstance(delivery, dict) or "paged_for" not in delivery:
            continue
        scope = delivery["paged_for"]
        if not isinstance(scope, dict) or any(
            not isinstance(index["seats"].get(seat), dict)
            or not isinstance(generation, int) or isinstance(generation, bool)
            or not 0 < generation <= index["seats"][seat].get("generation", 0)
            for seat, generation in scope.items()
        ):
            invalid.append(str(delivery.get("message_id", "unknown")))
    if invalid:
        clikit.refuse("invalid paged delivery authorization: " + ", ".join(invalid))


def read_index(path: Path, shared_host_id: str | None = None) -> Record:
    index = read_json(path)
    if not isinstance(index, dict):
        clikit.refuse("invalid coordination store index")
    validate(index, shared_host_id)
    return index


def _read_ref(root: Path, reference: Record) -> Record:
    if (not isinstance(reference, dict) or set(reference) - {"status"} != {"revision", "path"}
            or not isinstance(reference["revision"], int) or reference["revision"] < 1
            or not isinstance(reference["path"], str)):
        clikit.refuse("invalid coordination record reference")
    relative = Path(reference["path"])
    if (relative.is_absolute() or len(relative.parts) != 4 or relative.parts[0] != "records"
            or ".." in relative.parts or relative.parts[-1] != f"{reference['revision']}.json"):
        clikit.refuse("invalid coordination record reference")
    value = read_json(root / relative)
    if not isinstance(value, dict):
        clikit.refuse("invalid coordination record")
    return value


class _Records(UserDict):
    """Resolve immutable references on access. Keep edits local until publication."""

    def __init__(self, root: Path, refs: Record, **fields: Any):
        super().__init__()
        self.root = root
        self.refs = refs
        self.data = {**dict.fromkeys(refs), **fields}

    def __getitem__(self, key):
        if self.data[key] is None and key in self.refs:
            self.data[key] = _read_ref(self.root, self.refs[key])
        return self.data[key]


def open_assignments(state: Record) -> Iterator[Record]:
    """Use published status unless the transaction touched the record or its index predates status."""
    rows = state["assignments"]
    for key in rows:
        if (isinstance(rows, _Records) and rows.data[key] is None
                and rows.refs[key].get("status") in ("complete", "canceled")):
            continue
        row = rows[key]
        if row["status"] == "open":
            yield row


def actionable(state: Record) -> tuple[list[Record], list[Record]]:
    """Paused and released writers retain mail for the next active task."""
    work = list(open_assignments(state))
    deferred = {seat for seat, entry in state["seats"].items() if entry.get("writer")
                and not (entry["occupant"] or entry["invitation"] or entry.get("staged") or entry.get("bound_invitation"))}
    deferred.difference_update(row["executor_seat"] for row in work)
    deferred.update(row["executor_seat"] for row in work if row.get("paused"))
    return ([row for row in work if not row.get("paused")],
            [row for row in state["deliveries"] if not row["ack"] and row["recipient"] not in deferred])


def load_state(root: Path, index: Record) -> Record:
    validate(index)
    refs = index["records"]
    state = {key: deepcopy(value) for key, value in index.items()
             if key not in {"schema_version", "shared_host_id", "records"}}
    for kind in ("assignments", "slates"):
        state[kind] = _Records(root, refs[kind])
    state["deliveries"] = [
        _Records(root, {"body": item["record"]}, **{k: deepcopy(v) for k, v in item.items() if k != "record"})
        for item in refs["deliveries"]]
    return state


def _write_version(root: Path, kind: str, record_id: str, value: Record,
                   previous: Record | None) -> Record:
    revision = previous["revision"] + 1 if previous else 1
    relative = Path("records") / kind / record_id / f"{revision}.json"
    write_json(root / relative, value)
    return {"revision": revision, "path": relative.as_posix()}


def publish(root: Path, index: Record, after: Record) -> Record:
    """Write changed versions only for records the transaction touched."""
    references = {}
    for kind in ("assignments", "slates"):
        refs = index["records"][kind].copy()
        for key, value in after[kind].data.items():
            if value is None:
                continue
            if key not in refs or value != _read_ref(root, refs[key]):
                refs[key] = _write_version(root, kind, key, value, refs.get(key))
            if kind == "assignments":
                refs[key] = {**refs[key], "status": value["status"]}
        references[kind] = refs

    deliveries = []
    for row in after["deliveries"]:
        if isinstance(row, _Records):
            item = {**row.data, "record": row.refs["body"]}
            del item["body"]
        else:
            body = row["body"]
            item = {"recipient": row["recipient"], "kind": body["kind"],
                    "message_id": body["message_id"], "ack": row["ack"]}
            if body["kind"] == "assignment":
                item["assignment_id"] = body["assignment_id"]
                item["record"] = references["assignments"][body["assignment_id"]]
            else:
                item["record"] = _write_version(root, "deliveries", body["message_id"], body, None)
            if row.get("paged_for"):
                item["paged_for"] = row["paged_for"]
        deliveries.append(item)
    references["deliveries"] = deliveries
    return {**index, **{k: v for k, v in after.items() if k not in RECORD_KINDS}, "records": references}
