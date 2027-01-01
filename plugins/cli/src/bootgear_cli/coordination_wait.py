"""Choose waiting from current participant evidence and native capacity."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from bootgear_cli import clikit, participant_evidence


def positive(value: object) -> int | None:
    text = str(value)
    return int(text) if text.isascii() and text.isdecimal() and int(text) > 0 else None


def transcript_evidence(path: object) -> tuple[int | None, int | None]:
    """Read the latest nonzero cache write and the current assistant entrypoint."""
    if not isinstance(path, str):
        return None, None
    duration = None
    cursor = None
    try:
        with Path(path).open("rb") as source:
            source.seek(0, 2)
            start = max(0, source.tell() - 512 * 1024)
            source.seek(start)
            if start:
                source.readline()
            for raw in source:
                try:
                    row = json.loads(raw)
                    if not isinstance(row, dict) or "message" not in row:
                        continue
                    if row.get("type") == "assistant":
                        cursor = source.tell() if row.get("entrypoint") == "cli" else None
                    usage = row.get("message", {}).get("usage", {})
                    creation = usage.get("cache_creation")
                    if creation is None:
                        continue
                    if not isinstance(creation, dict):
                        duration = None
                        continue
                    hour = creation.get("ephemeral_1h_input_tokens")
                    short = creation.get("ephemeral_5m_input_tokens")
                    valid = all(isinstance(item, int) and not isinstance(item, bool) and item >= 0
                                for item in (hour, short))
                    if valid and hour == short == 0:
                        continue
                    duration = 3600 if valid and isinstance(hour, int) and hour > 0 and short == 0 else None
                except (ValueError, AttributeError):
                    duration = None
                    cursor = None
    except (OSError, UnicodeError):
        return None, None
    return duration, cursor


def input_watch(store):
    """Watch only new queue records from this main session. Never return prompt text."""
    identity, generation = participant_evidence._binding(store)
    _, evidence = participant_evidence._load_status(store.path, identity, generation, 0)
    watch = (evidence or {}).get("input_watch")
    if not watch:
        return None
    path, offset = watch

    def pending() -> str | None:
        nonlocal offset
        try:
            with Path(path).open("rb") as stream:
                stream.seek(offset)
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    offset = stream.tell()
                    if b"queue-operation" not in line:
                        continue
                    row = json.loads(line)
                    if (isinstance(row, dict) and row.get("type") == "queue-operation"
                            and row.get("operation") == "enqueue" and row.get("sessionId") == identity["shared_host_id"]
                            and not str(row.get("content")).startswith("<task-notification>")):
                        return "agent-message" if str(row.get("content")).startswith("<agent-message ") else "user-input"
        except (OSError, ValueError):
            return "retry"
        return None

    return pending


def capacity(store, host: str) -> int | None:
    active = store.state["slates"].get(store.state["active_slate"], {})
    configured = positive(active.get("max_workers"))
    if host == "codex":
        limit = store.state["seats"]["main"].get("native_limit")
        if limit is not None:
            return min(limit, configured) if configured else limit
    if host == "claude":
        native = positive(os.environ.get("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS"))
        return min(configured, native) if configured and native else None
    return configured


def available(store, host: str, seat: str, *, joining: bool = False) -> bool:
    """Count every occupied native role, including active waits and unknown owners."""
    active = store.state["slates"].get(store.state["active_slate"], {})
    configured = positive(active.get("max_workers"))
    limit = capacity(store, host)
    if limit is None:
        limit = configured
    if limit is None:
        return True
    # Issued invitations compete for the remaining slots after a limit reduction.
    # They still reserve capacity against any new request.
    issued = joining and host == "codex" and store.state["seats"][seat].get("invited")
    return len(owners(store, seat, pending=not issued)) < limit


def owners(store, seat: str, *, pending: bool = True) -> list[str]:
    """Current native capacity owners, including live waits and unknown participants."""
    result = []
    for name, entry in store.state["seats"].items():
        if name in {"main", seat} or entry.get("mechanism") == "advisor":
            continue
        identity = entry.get("occupant")
        if identity and identity.get("participant"):
            status, evidence = participant_evidence._load_status(store.path, identity, entry["generation"], time.time())
            ended = bool(evidence and (evidence.get("ended_at") is not None
                                      or evidence.get("native_status") == "ended"))
            if not ended or status["activeness"] != "inactive":
                result.append(f"{name} ({identity['participant']})")
        elif pending and (entry.get("launched_at") is not None or entry.get("invited")):
            result.append(f"{name} (pending join)")
    return result


def capacity_recovery(store, seat: str) -> str:
    command = clikit.gear_command("cli", "coordination")
    if store.state["seats"]["main"]["occupant"]["host"] == "codex":
        return (f"Main checks {command} status and runs {command} capacity --yield. "
                "Retry after a confirmed vacancy. Preserve all owners")
    occupied = [owner.split(" ", 1)[0] for owner in owners(store, seat) if "(pending join)" not in owner]
    releases = "; ".join(command + " release " + name for name in occupied)
    result = f"ask main to run {command} status. Preserve working owners. Ask idle owners to end their turns"
    if releases:
        result += f". Only after confirmed end, ask main to release their seats: {releases}"
    return result


def control(store, limit: str | None) -> dict:
    """Publish the known pool size or request one idle turn end under the store lock."""
    store.require_main()
    main = store.state["seats"]["main"]
    if main["occupant"]["host"] != "codex":
        clikit.refuse("capacity requires Codex main")
    if limit is not None:
        if limit == "unknown":
            main.pop("native_limit", None)
        elif limit.isascii() and limit.isdecimal():
            main["native_limit"] = int(limit)
        else:
            clikit.refuse("use a nonnegative worker limit or unknown")
        return {"status": "updated", "limit": main.get("native_limit", "unknown")}
    for seat, entry in store.state["seats"].items():
        identity = entry["occupant"]
        if (not identity or not identity.get("participant") or entry.get("mechanism") == "advisor"
                or identity["shared_host_id"] != store.path.name):
            continue
        if store.open_assignment(seat) or any(row["recipient"] == seat and not row["ack"] for row in store.state["deliveries"]):
            continue
        if participant_evidence.request_yield(store, seat):
            return {"status": "yielding", "seat": seat, "participant": identity["participant"]}
    return {"status": "no-idle-poll"}


def _full(store) -> bool:
    """Count this worker once, even before its first heartbeat."""
    limit = capacity(store, "codex")
    return limit is not None and len(owners(store, store.seat)) + 1 >= limit


def yield_idle(store, token: str) -> bool:
    """After checking work under the store lock, make this exact poll eligible."""
    if _full(store):
        return True
    identity, generation = participant_evidence._binding(store)
    _, evidence = participant_evidence._load_status(store.path, identity, generation, time.time())
    if not evidence or evidence.get("poll_token") != token:
        clikit.refuse("the active poll lease changed")
    if not evidence.get("poll_state"):
        def mark(value, now):
            if value.get("poll_token") != token:
                clikit.refuse("the active poll lease changed")
            value["poll_state"] = "idle"

        participant_evidence._update(store.path, identity, generation, mark)
    return evidence.get("poll_state") == "yield"


def seconds(store, host: str, *, native: bool = False) -> int | None:
    if host == "codex" and native:
        from bootgear_cli import coordination

        entry = store.state["seats"][store.seat]
        if (store.seat == "main" or entry.get("mechanism") == "advisor"
                or coordination.linked(store, store.seat)):
            return None
        if _full(store):
            return None
        _, evidence = participant_evidence._load_status(store.path, entry["occupant"], entry["generation"], 0)
        if (evidence or {}).get("empty_waits", 0) >= 11:
            return None
        return coordination.CODEX_WAIT // 60 * 60
    if host != "claude":
        return None
    if not native and store.seat != "main":
        return None
    timeout = positive(os.environ.get("BASH_MAX_TIMEOUT_MS"))
    if timeout is None or timeout < 650000:
        return None
    entry = store.state["seats"][store.seat]
    _status, evidence = participant_evidence._load_status(
        store.path, entry["occupant"], entry["generation"], 0)
    if not evidence or evidence.get("cache_duration") != 3600:
        return None
    duration = 3000 if timeout >= 3050000 else 600
    if not native:
        return duration if evidence.get("input_watch") else None
    limit = capacity(store, host)
    active = store.state["slates"].get(store.state["active_slate"], {})
    roster = set(active.get("roster", ())) | {
        name for name, record in store.state["seats"].items()
        if name != "main" and (record.get("occupant") or {}).get("participant")
    }
    count = sum(store.state["seats"][name].get("mechanism") != "advisor" for name in roster)
    if limit is None or count > limit or evidence.get("empty_waits", 0) >= 2:
        return None
    return duration
