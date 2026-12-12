"""Host-aware signer identity validation."""
from __future__ import annotations

import re
import sys

from bootgear_cli import clikit

from .context import InvocationContext

_SESSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


def _fail(message: str) -> None:
    sys.exit(f"invalid signer identity: {message}")


def validate_session_id(value: str | None, host: str) -> str:
    if not isinstance(value, str) or not value:
        _fail(clikit.missing_session("--session-id"))
    if value != value.strip():
        _fail(f"{host.title()} session_id must not have surrounding whitespace")
    if any(ord(char) < 32 or ord(char) == 127 or char.isspace() for char in value):
        _fail(f"{host.title()} session_id contains whitespace or a control character")
    if "/" in value or "\\" in value:
        _fail(f"{host.title()} session_id must not contain a path separator")
    if not _SESSION_RE.fullmatch(value):
        _fail(f"{host.title()} session_id contains an unsafe character")
    return value


def resolve_identity(context: InvocationContext | None = None,
                     explicit: str | None = None) -> str:
    context = context or InvocationContext.from_environment()
    if context.host in {"codex", "pi"}:
        session_id = validate_session_id(context.session_id, context.host)
        expected = f"{context.host}:{session_id}"
        if explicit is not None and explicit != expected:
            _fail(f"--as {explicit!r} conflicts with the {context.host.title()} session identity {expected!r}")
        return expected
    if explicit:
        return explicit
    if context.host == "claude":
        session_id = context.session_id
        if not session_id:
            sys.exit("no signer: " + clikit.missing_session("--session-id or --as <id>"))
        return session_id.split("-")[0]
    if context.session_id:
        return context.session_id
    sys.exit("no signer: " + clikit.missing_session("--session-id or --as <id>"))


def live_identity(context: InvocationContext | None = None) -> str | None:
    context = context or InvocationContext.from_environment()
    if context.host in {"claude", "codex", "pi"}:
        return resolve_identity(context)
    return None
