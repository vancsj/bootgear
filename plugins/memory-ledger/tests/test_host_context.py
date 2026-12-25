"""The registered ledger command reads the session identity from the host environment."""
from __future__ import annotations

import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from quality.git_test_support import git_repo

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]
GEAR = REPO / "plugins" / "cli" / "bin" / "gear"
CLI_SOURCE = REPO / "plugins" / "cli" / "src"
SESSION_VARIABLES = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_SESSION_ID", "pi": "PI_SESSION_ID"}


@pytest.mark.parametrize("valid", [True, False], ids=["native-host", "unknown-explicit-host"])
@pytest.mark.parametrize("host", ("claude", "codex", "pi"))
def test_environment_session_reaches_the_registered_ledger(host: str, tmp_path: Path, valid: bool) -> None:
    for name in ("shared", "local"):
        git_repo(tmp_path / name)
    home = tmp_path / "home"
    home.mkdir()
    env = {key: value for key, value in os.environ.items()
           if key not in {"BOOTGEAR_HOST", "BOOTGEAR_SESSION_ID", "CLAUDE_CODE_SESSION_ID",
                          "CODEX_SESSION_ID", "GEAR_CALLER_CWD", "VIRTUAL_ENV"}}
    env.update({"HOME": str(home), SESSION_VARIABLES[host]: "active-session-full",
                "PYTHONPATH": os.pathsep.join([str(CLI_SOURCE), os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep)})
    argv = [
        str(GEAR), "--host", host, "--root", str(REPO), "memory-ledger", "ledger",
        "--host", host if valid else "unknown", "--root", str(tmp_path / "shared"), "--local-root", str(tmp_path / "local"),
        "new", "tech/context", "--local",
        "--q", "Which session signed the entry?", "--claim", "The active host session signs.",
        "--because", "The host environment names the session.", "--evidence", "true",
    ]
    result = subprocess.run(argv, cwd=tmp_path, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, check=False)
    if not valid:
        assert result.returncode != 0
        assert "invalid choice" in result.stderr
        assert not (tmp_path / "local/tech/context.md").exists()
        return
    assert result.returncode == 0, result.stdout + result.stderr
    entry = (tmp_path / "local" / "tech" / "context.md").read_text()
    signer = f"{host}:active-session-full" if host in {"codex", "pi"} else "active"
    assert re.findall(r"^\s+✓\s+(\S+)", entry, re.MULTILINE) == [signer]
    expected = shlex.join([str(GEAR), "--host", host, "memory-ledger", "ledger", "save"])
    assert result.stdout.splitlines()[-1] == f"next: {expected}"
