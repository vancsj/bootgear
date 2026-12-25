"""Per-actor query and recording reminders for observed tool attempts."""
from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .context import InvocationContext
from .doctor import capability_status
from .nudge_activity import classify

QUERY_SECONDS = 300
RECORD_SECONDS = 1260
SESSION_COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,244}\Z")
QUERY_MESSAGE = "Use memory-ledger:ledger to resolve the investigation question before further searching or reading."
RECORD_MESSAGE = (
    "Review what you learned across your whole session's available context, including earlier work, not just recent activity. "
    "For each verified fact, ask: Will an agent on a different task run into this while it works? If not, do not write it. "
    "Use memory-ledger:ledger to save the facts that pass. "
    "Skip facts already recorded. Keep session progress, agent wait state, and lookup bookkeeping with the task. "
    "If nothing qualifies, record nothing."
)


@dataclass(frozen=True)
class NudgeEvent:
    session_id: str
    cwd: Path
    event: str
    host: str
    tool_name: str
    tool_input: dict
    agent_id: str = ""
    transcript_path: str = ""

    @classmethod
    def from_payload(cls, payload: dict, *, host: str) -> NudgeEvent | None:
        session = payload.get("session_id")
        tool = payload.get("tool_name")
        inputs = payload.get("tool_input")
        cwd = payload.get("cwd") or str(Path.cwd())
        if (not isinstance(session, str) or not SESSION_COMPONENT.fullmatch(session)
                or not isinstance(tool, str) or not tool.strip()
                or not isinstance(inputs, dict) or not isinstance(cwd, str)):
            return None
        agent = payload.get("agent_id")
        transcript = payload.get("transcript_path")
        return cls(session, Path(cwd).expanduser().resolve(), str(payload.get("hook_event_name") or ""),
                   host, tool, inputs, agent if isinstance(agent, str) else "",
                   transcript if isinstance(transcript, str) else "")


@dataclass(frozen=True)
class NudgeResult:
    status: str
    message: str | None = None
    visible_status: bool = False


def _state_path(event: NudgeEvent) -> Path:
    kind, value = ("id", event.agent_id) if event.agent_id else (
        ("path", event.transcript_path) if event.transcript_path else ("root", ""))
    identity = json.dumps([event.host, event.session_id, kind, value], separators=(",", ":"))
    key = hashlib.sha256(identity.encode()).hexdigest()
    return Path.home() / ".memory-ledger" / ".nudge-state" / f"{key}.json"


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.with_suffix(".lock").open("a+b") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield


def _read(path: Path) -> dict[str, float | None]:
    if not path.exists():
        return {"query_last": None, "record_last": None}
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or set(state) != {"query_last", "record_last"}:
        raise ValueError("invalid reminder state")
    for value in state.values():
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ValueError("invalid reminder timestamp")
    return state


def _write(path: Path, state: dict[str, float | None]) -> None:
    descriptor, pending = tempfile.mkstemp(prefix=path.stem + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(state, handle, separators=(",", ":"), allow_nan=False)
        os.replace(pending, path)
    finally:
        Path(pending).unlink(missing_ok=True)


def evaluate(event: NudgeEvent, *, now: float | None = None) -> NudgeResult:
    if event.event != "PreToolUse":
        return NudgeResult("cooldown")
    activity = classify(event.tool_name, event.tool_input)
    status = capability_status(InvocationContext(event.cwd, event.host, event.session_id))
    if status != "configured":
        return NudgeResult(status, visible_status=not activity.lookup)
    current = time.time() if now is None else now
    try:
        path = _state_path(event)
        with _locked(path):
            original = _read(path)
            state = dict(original)
            for clock in ("query_last", "record_last"):
                if state[clock] is None:
                    state[clock] = current
            messages = []
            if activity.lookup:
                state["query_last"] = current
            elif not activity.ledger:
                if activity.investigation and current - state["query_last"] >= QUERY_SECONDS:
                    messages.append(QUERY_MESSAGE)
                    state["query_last"] = current
                if current - state["record_last"] >= RECORD_SECONDS:
                    messages.append(RECORD_MESSAGE)
                    state["record_last"] = current
            if state != original:
                _write(path, state)
            return NudgeResult("nudged", "\n\n".join(messages)) if messages else NudgeResult("cooldown")
    except (OSError, ValueError):
        return NudgeResult("broken reminder state", visible_status=not activity.lookup)
