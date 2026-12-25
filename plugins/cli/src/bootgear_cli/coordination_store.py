"""Keep the coordination index small and publish immutable work records."""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
import time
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
    if (not isinstance(reference, dict) or set(reference) != {"revision", "path"}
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


def load_state(root: Path, index: Record) -> Record:
    validate(index)
    references = index["records"]
    return {
        "seats": deepcopy(index["seats"]),
        "assignments": {key: _read_ref(root, ref)
                        for key, ref in references["assignments"].items()},
        "requests": deepcopy(index["requests"]),
        "deliveries": [{"recipient": item["recipient"], "ack": item["ack"],
                        "body": _read_ref(root, item["record"]),
                        **({"paged_for": deepcopy(item["paged_for"])} if "paged_for" in item else {})}
                       for item in references["deliveries"]],
        "next_assignment": index["next_assignment"],
        "next_message": index["next_message"],
        "active_slate": index["active_slate"],
        "slates": {key: _read_ref(root, ref) for key, ref in references["slates"].items()},
        "stopped": deepcopy(index["stopped"]),
    }


def _write_version(root: Path, kind: str, record_id: str, value: Record,
                   previous: Record | None) -> Record:
    revision = previous["revision"] + 1 if previous else 1
    relative = Path("records") / kind / record_id / f"{revision}.json"
    write_json(root / relative, value)
    return {"revision": revision, "path": relative.as_posix()}


def publish(root: Path, index: Record, before: Record, after: Record) -> Record:
    """Write changed record versions, then return one index snapshot for publication."""
    updated = deepcopy(index)
    references = deepcopy(index["records"])

    for assignment_id, assignment in after["assignments"].items():
        if before["assignments"].get(assignment_id) != assignment:
            references["assignments"][assignment_id] = _write_version(
                root, "assignments", assignment_id, assignment,
                references["assignments"].get(assignment_id))

    for slate_id, slate in after["slates"].items():
        if before["slates"].get(slate_id) != slate:
            references["slates"][slate_id] = _write_version(
                root, "slates", slate_id, slate, references["slates"].get(slate_id))

    old_deliveries = {item["message_id"]: item for item in references["deliveries"]}
    deliveries = []
    for row in after["deliveries"]:
        body = row["body"]
        message_id = body["message_id"]
        existing = old_deliveries.get(message_id)
        if existing:
            reference = existing["record"]
        elif body["kind"] == "assignment":
            reference = references["assignments"][body["assignment_id"]]
        else:
            reference = _write_version(root, "deliveries", message_id, body, None)
        item = {"recipient": row["recipient"], "kind": body["kind"],
                "message_id": message_id, "ack": row["ack"], "record": reference}
        if row.get("paged_for"):
            item["paged_for"] = deepcopy(row["paged_for"])
        if body["kind"] == "assignment":
            item["assignment_id"] = body["assignment_id"]
        deliveries.append(item)

    updated.update(
        seats=deepcopy(after["seats"]),
        records={"assignments": references["assignments"],
                 "deliveries": deliveries,
                 "slates": references["slates"]},
        requests=deepcopy(after["requests"]),
        next_assignment=after["next_assignment"],
        next_message=after["next_message"],
        active_slate=after["active_slate"],
        stopped=deepcopy(after["stopped"]),
    )
    return updated
