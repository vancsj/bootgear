"""Best-effort diagnostics for long-lived shared runtime locks."""
from __future__ import annotations

import atexit
import contextlib
import fcntl
import json
import os
import tempfile
from pathlib import Path


def register(host: str, session: str, command: str) -> None:
    """Keep a private, locked owner record until the provider process exits."""
    environment = os.environ.get("VIRTUAL_ENV")
    if not environment or os.environ.get("GEAR_COMMAND") != "coordination":
        return
    directory = Path(environment).with_suffix(".holders")
    with contextlib.suppress(OSError):
        directory.mkdir(mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", prefix=f"{os.getpid()}-", suffix=".json",
                                         dir=directory, delete=False) as record:
            path = Path(record.name)
            fcntl.flock(record, fcntl.LOCK_EX | fcntl.LOCK_NB)
            json.dump({"host": host, "session": session, "command": command, "pid": os.getpid()}, record)
            record.flush()
            descriptor = os.dup(record.fileno())

        def close() -> None:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
            os.close(descriptor)

        atexit.register(close)


def holders(environment: Path) -> list[str]:
    owners = []
    with contextlib.suppress(OSError):
        for path in environment.with_suffix(".holders").glob("*.json"):
            with contextlib.suppress(OSError, KeyError, TypeError, ValueError), path.open() as stream:
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    row = json.load(stream)
                    owners.append(f"{row['host']} {row['command']} session {row['session']} PID {row['pid']}")
                else:
                    path.unlink(missing_ok=True)
    return owners


def busy(environment: Path) -> str:
    owners = holders(environment)
    detail = " ".join(owners) if owners else "Check Pi, Claude Code and Codex for active Gear commands."
    return (f"A Gear command is using the runtime. Lock {environment.with_suffix('.lock')}. {detail}. "
            "Finish the work and stop the listeners or close their host. "
            "If the host exited, verify the process ID and command before stopping an orphan. Then retry Repair.")
