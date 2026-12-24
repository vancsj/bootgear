"""Read-only Git queries shared within one lint command."""
from __future__ import annotations

import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

_queries: ContextVar[dict[tuple[str, ...], subprocess.CompletedProcess[str]] | None] = ContextVar(
    "ledger_git_reads", default=None,
)


@contextmanager
def cached_git_reads() -> Iterator[None]:
    """Discard all query results on exit, including exceptional exits."""
    token = _queries.set({})
    try:
        yield
    finally:
        _queries.reset(token)


def git_read(directory: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run a read query once per absolute directory and argument list in this scope."""
    argv = ("git", "-C", str(directory.absolute()), *args)
    queries = _queries.get()
    if queries is not None and argv in queries:
        return queries[argv]
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    if queries is not None:
        queries[argv] = result
    return result
