"""Gear command prefixes for shared Engine tests."""
from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path
from unittest.mock import patch

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
GEAR = REPOSITORY_ROOT / "plugins" / "cli" / "bin" / "gear"
HOST = os.environ.get("BOOTGEAR_TEST_HOST", "claude")


def command(plugin: str, name: str, host: str = HOST) -> list[str]:
    return [str(GEAR), "--host", host, plugin, name]


def display(plugin: str, name: str, host: str = HOST) -> str:
    return shlex.join(command(plugin, name, host))


TASK = command("engine", "task")
CONVERGE = command("converge", "converge")
SELF_REVIEW = command("review", "self-review")
SPEC_FEEDBACK = command("spec", "spec-feedback")


def run_task(*args: str, env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """Call the task parser for a scratch ledger with an explicit location."""
    from quality.cli_test_support import run_cli

    program = display("engine", "task")
    caller = {**env, "BOOTGEAR_HOST": HOST, "BOOTGEAR_PROG": program, "GEAR_CALLER_CWD": str(cwd)}
    if os.getenv("BOOTGEAR_TEST_REAL_GEAR") == "1":
        return subprocess.run([*TASK, *args], env=env, cwd=cwd, capture_output=True, text=True, check=False)
    from engine import cli, session, session_ledger

    # Engine captures the session directory at import time. Each caller has its own home.
    directory = Path(caller["HOME"]) / ".bootgear" / "session"
    with (patch.object(session_ledger, "DEFAULT_DIR", directory),
          patch.object(session, "DEFAULT_DIR", directory),
          patch.object(cli, "DEFAULT_DIR", directory)):
        return run_cli(cli.main, [program, *args], env=caller, cwd=cwd)
