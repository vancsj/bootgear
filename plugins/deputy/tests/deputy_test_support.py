"""Isolated repositories and synchronous public Ledger calls for Deputy tests."""
from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from unittest.mock import patch

from bootgear_cli.clikit import gear_command

from quality.cli_test_support import run_cli

PLUGINS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLUGINS / "deputy/scripts"))
sys.path.insert(0, str(PLUGINS / "memory-ledger/scripts"))

import deputy
import ledger


@cache
def _git_template() -> Path:
    root = Path(tempfile.mkdtemp(prefix="deputy-git-template-"))
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    for args in (("init", "-q"), ("config", "user.name", "Deputy Fixture"),
                 ("config", "user.email", "deputy@example.test")):
        subprocess.run(["git", "-C", str(root), *args], check=True)
    return root / ".git"


def git_root(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    shutil.copytree(_git_template(), path / ".git")
    return path


@contextmanager
def in_process_ledger() -> Iterator[None]:
    def invoke(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, BOOTGEAR_PROG=gear_command("memory-ledger", "ledger"))
        return run_cli(ledger.main, ["ledger", "--deputy-root", str(root), *args, "--prose"],
                       env=env, cwd=Path.cwd())

    with patch.object(deputy, "ledger", invoke):
        yield


__all__ = ["deputy", "git_root", "in_process_ledger", "ledger"]
