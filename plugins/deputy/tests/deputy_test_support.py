"""Isolated repositories and synchronous public Ledger calls for Deputy tests."""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from bootgear_cli.clikit import gear_command

from quality.cli_test_support import run_cli
from quality.git_test_support import git_repo

PLUGINS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLUGINS / "deputy/scripts"))
sys.path.insert(0, str(PLUGINS / "memory-ledger/scripts"))

import deputy
import ledger


def git_root(path: Path) -> Path:
    return git_repo(path, identity=("Deputy Fixture", "deputy@example.test"))


@contextmanager
def in_process_ledger() -> Iterator[None]:
    if os.getenv("BOOTGEAR_TEST_REAL_GEAR") == "1":
        yield
        return

    def invoke(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, BOOTGEAR_PROG=gear_command("memory-ledger", "ledger"))
        return run_cli(ledger.main, ["ledger", "--deputy-root", str(root), *args, "--prose"],
                       env=env, cwd=Path.cwd())

    with patch.object(deputy, "ledger", invoke):
        yield


__all__ = ["deputy", "git_root", "in_process_ledger", "ledger"]
