"""Observation store and invariant lock files in a task folder."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

STORE_FILE = "observation-store.json"
LOCK_FILE = "invariants.lock.json"
GUARD_FILE = ".spec-feedback.lock"
RUN_LIMIT = 5
HEADINGS = ("Goal", "Acceptance checks", "Contracts")
ROW_FIELDS = {"id", "run", "evidence_paths", "status"}
CLOSED_FIELDS = ROW_FIELDS | {"disposition", "slate", "evidence_ref"}


class StoreError(Exception):
    """A store or lock file cannot be used. `problems` lists each cause."""

    def __init__(self, problems: list[str], *, unavailable: bool = False) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems
        self.unavailable = unavailable


@contextlib.contextmanager
def locked(task: Path) -> Iterator[None]:
    """Hold the exclusive task-folder lock for one read-modify-write."""
    try:
        import fcntl
    except ImportError as exc:
        raise StoreError([f"advisory-lock unavailable: {exc}"], unavailable=True) from exc
    try:
        guard = (task / GUARD_FILE).open("a+")
        fcntl.flock(guard.fileno(), fcntl.LOCK_EX)
    except OSError as exc:
        raise StoreError([f"advisory-lock unavailable: {exc}"], unavailable=True) from exc
    try:
        yield
    finally:
        guard.close()


def _read_object(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text())
    except (OSError, UnicodeError, ValueError) as exc:
        raise StoreError([f"{label} {path}: {exc}"]) from exc
    if not isinstance(value, dict):
        raise StoreError([f"{label} {path}: expected a JSON object"])
    return value


def atomic_write(path: Path, state: dict[str, Any]) -> None:
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = stream.name
            json.dump(state, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        raise StoreError([f"cannot write {path}: {exc}"], unavailable=True) from exc
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def load_rows(task: Path) -> list[dict[str, Any]]:
    """Return the stored rows. A missing file has no rows."""
    path = task / STORE_FILE
    if not path.exists():
        return []
    rows = _read_object(path, "observation store").get("observations")
    if not isinstance(rows, list):
        raise StoreError([f"observation store {path}: observations must be an array"])
    problems = []
    for index, row in enumerate(rows):
        expected = CLOSED_FIELDS if isinstance(row, dict) and row.get("status") == "closed" else ROW_FIELDS
        if not isinstance(row, dict) or set(row) != expected or row["status"] not in ("open", "closed"):
            problems.append(f"observation store {path}: row {index} has the wrong fields")
    if problems:
        raise StoreError(problems)
    return rows


def save_rows(task: Path, rows: list[dict[str, Any]]) -> None:
    atomic_write(task / STORE_FILE, {"version": 1, "observations": rows})


def run_count(rows: list[dict[str, Any]], run: str) -> int:
    return sum(1 for row in rows if row["run"] == run)


def sections(text: str) -> tuple[dict[str, str], list[str]]:
    """Return the text under each locked heading, and one problem for each heading not found once."""
    bodies: dict[str, list[str]] = {}
    counts = dict.fromkeys(HEADINGS, 0)
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith(("# ", "## ")):
            name = line[3:].strip() if line.startswith("## ") else ""
            if name in counts:
                counts[name] += 1
                current = bodies.setdefault(name, [])
            else:
                current = None
        elif current is not None:
            current.append(line)
    problems = [f"requirements.md: heading '## {name}' must appear once; found {count}"
                for name, count in counts.items() if count != 1]
    return {name: "\n".join(lines).strip() for name, lines in bodies.items()}, problems


def digests(task: Path) -> dict[str, str]:
    """Return a digest for each locked section of requirements.md."""
    path = task / "requirements.md"
    try:
        text = path.read_text()
    except (OSError, UnicodeError) as exc:
        raise StoreError([f"requirements.md {path}: {exc}"]) from exc
    found, problems = sections(text)
    if problems:
        raise StoreError(problems)
    return {name: hashlib.sha256(body.encode()).hexdigest() for name, body in found.items()}


def write_lock(task: Path) -> dict[str, str]:
    result = digests(task)
    atomic_write(task / LOCK_FILE, {"version": 1, "sections": result})
    return result


def lock_differences(task: Path) -> list[str]:
    """Return one problem for each locked section that differs, or for a missing lock."""
    path = task / LOCK_FILE
    if not path.exists():
        return [f"invariants are not locked: no {LOCK_FILE} in the task folder"]
    locked_sections = _read_object(path, "invariants lock").get("sections")
    if not isinstance(locked_sections, dict) or set(locked_sections) != set(HEADINGS):
        return [f"invariants lock {path}: sections must name {', '.join(HEADINGS)}"]
    try:
        current = digests(task)
    except StoreError as exc:
        return exc.problems
    return [f"section '{name}' differs from the lock" for name in HEADINGS
            if current[name] != locked_sections[name]]
