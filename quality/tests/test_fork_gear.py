"""Check forked Gear output against real provider processes on each host."""
from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from quality import fork_gear

REPOSITORY = fork_gear.REPOSITORY
GEAR = str(fork_gear.GEAR)


@pytest.fixture
def harness(tmp_path: Path) -> Iterator[fork_gear.ForkGear]:
    gear = fork_gear.ForkGear(roots=(REPOSITORY, tmp_path), environ={})
    yield gear
    gear.close()


# One command of each provider plugin that registers commands, with its stdin.
PARITY: dict[str, tuple[list[str], str]] = {
    "advisor": (["advisor", "hook", "--help"], ""),
    "cli": (["cli", "coordination", "poll"], ""),
    "converge": (["converge", "converge", "status", "x", "--dir", "."], ""),
    "deputy": (["deputy", "deputy", "--help"], ""),
    "engine": (["engine", "task", "state", "validate",
                str(REPOSITORY / "plugins/engine/state-machines/change-review.yaml")], ""),
    "memory-ledger": (["memory-ledger", "ledger", "doctor"], ""),
    "review": (["review", "self-review", "status"], ""),
    "spec": (["spec", "spec-feedback", "--help"], ""),
}


@pytest.mark.real_gear  # so that `subprocess.run` here is the real one
@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
@pytest.mark.parametrize("plugin", sorted(PARITY))
def test_a_fork_and_a_real_process_give_the_same_result(
        plugin: str, host: str, harness: fork_gear.ForkGear, tmp_path: Path) -> None:
    arguments, stdin = PARITY[plugin]
    home = tmp_path / "home"
    home.mkdir()
    env = {name: value for name, value in os.environ.items()
           if not name.endswith("_SESSION_ID") and name != "PI_SESSION_FILE"}
    env.update(HOME=str(home), BOOTGEAR_SESSION_ID="parity", BOOTGEAR_COORDINATION_DIR=str(home))
    command = [GEAR, "--host", host, *arguments]
    options: dict[str, Any] = {"capture_output": True, "text": True, "input": stdin, "env": env,
                               "cwd": tmp_path}

    forked = harness.run(command, **options)
    real = subprocess.run(command, **options, check=False)

    assert harness.forkable((command,), options) is not None
    assert real.stdout or real.stderr
    assert (forked.returncode, forked.stdout, forked.stderr) == (real.returncode, real.stdout, real.stderr)
