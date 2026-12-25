"""Reuse provider readiness only while its complete inputs remain unchanged."""

from __future__ import annotations

import json
import os
import time
from functools import lru_cache
from pathlib import Path

from bootgear_cli import clikit, coordination, coordination_store, gear


class InputsChanged(Exception):
    """Discovery verified that its calculation used changed inputs."""


FIELDS = ("dev", "ino", "size", "mtime_ns", "ctime_ns")
CACHE_SCHEMA = 2


def remaining(deadline: float) -> float:
    value = deadline - time.monotonic()
    if value <= 0:
        clikit.refuse("coordination computation timed out")
    return value


def seats(store: coordination.Store) -> coordination.Record:
    return {name: {key: entry.get(key) for key in ("role", "mechanism", "occupant")}
            for name, entry in store.state["seats"].items()}


def snapshot_key(store: coordination.Store) -> str:
    return coordination._key(json.dumps({"slate": coordination.active_slate(store), "seats": seats(store),
                                         "assignments": store.state["assignments"],
                                         "deliveries": store.state["deliveries"]}, sort_keys=True))


@lru_cache(maxsize=32)
def _provider_root(root: str, name: str) -> Path:
    report = gear.reconcile(Path(root))
    if name not in report.plugins:
        clikit.refuse(f"coordination discovery provider is unavailable: {name}")
    return report.plugins[name].root


def _provider(slate: coordination.Record) -> coordination.Record:
    root = Path(os.environ.get("GEAR_ROOT") or gear.DEFAULT_ROOT).resolve()
    path = _provider_root(str(root), slate["planner"][0])
    manifest = path / ".claude-plugin" / "plugin.json"
    version = coordination._read(manifest)["version"]
    return {"root": str(path), "version": version, "command": slate["planner"]}


def _request_key(store: coordination.Store, provider: coordination.Record) -> str:
    from bootgear_cli.coordination_workflow import planner_slate

    return coordination._key(str(store.path), clikit.host() or "", json.dumps(
        {"slate": planner_slate(coordination.active_slate(store)), "seats": seats(store), "provider": provider}, sort_keys=True))


def _fingerprint(path: Path) -> coordination.Record:
    value = path.stat()
    return {field: getattr(value, "st_" + field) for field in FIELDS}


def _dependencies_match(store: coordination.Store, values: list[coordination.Record]) -> bool:
    try:
        return all(_fingerprint(store.path / row["path"]) == row["fingerprint"] for row in values)
    except FileNotFoundError:
        return False


def _validate(store: coordination.Store, value: object) -> coordination.Record:
    problems = []
    if not isinstance(value, dict) or set(value) != {"state", "ready", "dependencies"}:
        clikit.refuse("coordination discovery failed: expected state, ready and dependencies")
    if value["state"] not in ("working", "done"):
        problems.append("state: expected working or done")
    if not isinstance(value["ready"], list) or not isinstance(value["dependencies"], list):
        clikit.refuse("coordination discovery failed: ready and dependencies must be lists")
    if value["state"] == "done" and value["ready"]:
        problems.append("done state cannot have ready actions")
    found = set()
    for index, row in enumerate(value["ready"]):
        label = f"ready[{index}]"
        if not isinstance(row, dict) or set(row) != {"seat", "subjects"}:
            problems.append(f"{label}: expected seat and subjects")
            continue
        name = row["seat"]
        if not isinstance(name, str) or name not in store.state["seats"]:
            problems.append(f"{label}: unknown seat {name!r}")
        elif name in found:
            problems.append(f"{label}: duplicate seat {name}")
        else:
            found.add(name)
        if (not isinstance(row["subjects"], list) or not row["subjects"]
                or not all(isinstance(subject, str) and subject.strip() for subject in row["subjects"])):
            problems.append(f"{label} {name!r}: provide nonempty subjects")
    for index, row in enumerate(value["dependencies"]):
        label = f"dependencies[{index}]"
        if not isinstance(row, dict) or set(row) != {"path", "fingerprint"}:
            problems.append(f"{label}: expected path and fingerprint")
            continue
        path = row["path"]
        if not isinstance(path, str) or not path or Path(path).is_absolute():
            problems.append(f"{label}: provide a relative file path")
        else:
            try:
                (store.path / path).resolve().relative_to(store.path.resolve())
            except ValueError:
                problems.append(f"{label}: path escapes the coordination store: {path}")
        fingerprint = row["fingerprint"]
        if (not isinstance(fingerprint, dict) or set(fingerprint) != set(FIELDS)
                or not all(type(fingerprint[field]) is int for field in FIELDS)):
            problems.append(f"{label}: invalid file fingerprint")
    if problems:
        clikit.refuse("coordination discovery failed:\n" + "\n".join(problems))
    return value


def read(store: coordination.Store, deadline: float, *, publish: bool = False) -> coordination.Record:
    cache_path = store.path / "discovery.json"
    remaining(deadline)
    slate = coordination.active_slate(store)
    if slate is None:
        return {"state": "working", "ready": [], "dependencies": []}
    provider = _provider(slate)
    key = _request_key(store, provider)
    cached = coordination._read(cache_path) if cache_path.is_file() else None
    failure = None
    result = None
    try:
        if (isinstance(cached, dict) and cached.get("schema_version") == CACHE_SCHEMA and cached.get("request_key") == key
                and _dependencies_match(store, cached["dependencies"])):
            result = _validate(store, {name: cached[name] for name in ("state", "ready", "dependencies")})
        else:
            request = {**coordination._planner_request(store), "discover": True,
                       "seats": seats(store), "deadline": deadline}
            result = _validate(store, coordination._planner(request, remaining(deadline)))
    except (clikit.Refusal, OSError, ValueError) as error:
        failure = error
    index = coordination_store.read_index(store.path / "store.json", store.path.name)
    current = coordination.Store(store.path, coordination_store.load_state(store.path, index), store.seat)
    if current.state["seats"][store.seat]["occupant"] != store.state["seats"][store.seat]["occupant"]:
        clikit.refuse("coordination discovery caller no longer owns its seat")
    if (_request_key(current, _provider(coordination.active_slate(current) or slate)) != key
            or result is not None and not _dependencies_match(current, result["dependencies"])):
        raise InputsChanged("discovery inputs changed; poll again")
    if failure is not None:
        raise failure
    assert result is not None
    if publish and (not isinstance(cached, dict) or cached.get("schema_version") != CACHE_SCHEMA or cached.get("request_key") != key
                    or cached.get("dependencies") != result["dependencies"]):
        coordination._write(cache_path, {"schema_version": CACHE_SCHEMA, "request_key": key, "provider_identity": provider, **result})
    return result
