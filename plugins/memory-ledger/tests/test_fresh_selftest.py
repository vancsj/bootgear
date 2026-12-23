from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.real_gear

REPO = Path(__file__).resolve().parents[3]
GEAR = REPO / "plugins" / "cli" / "bin" / "gear"


def _environment(home: Path) -> dict[str, str]:
    return {
        "HOME": str(home), "XDG_DATA_HOME": os.environ["XDG_DATA_HOME"],
        "PATH": os.pathsep.join((str(Path(sys.executable).parent), "/usr/bin", "/bin")),
        "LANG": "C.UTF-8",
    }


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
@pytest.mark.parametrize("launcher_host", ["claude", "codex"])
def test_selftest_without_ledgers_or_user_config(
    tmp_path: Path, host: str, launcher_host: str, shared_runtimes: Path,
) -> None:
    env = _environment(tmp_path)
    result = subprocess.run(
        [str(GEAR), "--host", launcher_host, "--root", str(REPO),
         "memory-ledger", "ledger", "--host", host, "selftest"],
        cwd=tmp_path, env=env, capture_output=True, text=True, check=False, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "all anchors hold" in result.stdout
    if host == "pi":
        assert "pi:mine-0000-0000" in result.stdout
    assert not (tmp_path / ".memory-ledger").exists()


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_doctor_reports_missing_first_install_roots(tmp_path: Path, host: str) -> None:
    env = _environment(tmp_path)
    result = subprocess.run(
        [str(GEAR), "--host", host, "--root", str(REPO),
         "memory-ledger", "ledger", "doctor", "--json"],
        cwd=tmp_path, env=env, capture_output=True, text=True, check=False, timeout=30,
    )
    assert result.returncode == 3, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["status"] == "unconfigured"
    assert any("shared ledger:" in failure and "does not exist" in failure for failure in report["failures"])
    assert not (tmp_path / ".memory-ledger").exists()


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("launcher_host", ["claude", "codex"])
def test_selftest_from_installed_cache_keeps_inventory_session(
    tmp_path: Path, host: str, launcher_host: str,
) -> None:
    profile = tmp_path / "profile"
    records = []
    roots = {}
    for name in ("cli", "memory-ledger"):
        source = REPO / "plugins" / name
        version = json.loads((source / ".claude-plugin/plugin.json").read_text())["version"]
        root = profile / "plugins/cache/bootgear" / name / version
        shutil.copytree(source, root, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "tests"))
        roots[name] = root
        if launcher_host == "claude":
            records.append({"id": f"{name}@bootgear", "enabled": True, "installPath": str(root)})
        else:
            records.append({"name": name, "version": version, "marketplaceName": "bootgear", "enabled": True})
    inventory = records if launcher_host == "claude" else {"installed": records}
    tools = tmp_path / "bin"
    tools.mkdir()
    native = tools / launcher_host
    native.write_text(
        "#!/usr/bin/env python3\nimport json, sys\n"
        "if sys.argv[1:] == ['plugin', 'marketplace', 'list', '--json']:\n"
        "    print(json.dumps({'marketplaces': [{'name': 'bootgear'}]}))\n"
        f"else: print(json.dumps({inventory!r}))\n"
    )
    native.chmod(0o755)
    env = _environment(tmp_path)
    env.update(CLAUDE_CONFIG_DIR=str(profile), CODEX_HOME=str(profile),
               BOOTGEAR_SESSION_ID="outer-install-check", CLAUDE_CODE_SESSION_ID="outer-install-check",
               CODEX_SESSION_ID="outer-install-check", PATH=str(tools) + os.pathsep + env["PATH"])
    gear = roots["cli"] / "bin/gear"
    payload = json.dumps({"hook_event_name": "SessionStart", "source": "startup",
                          "session_id": "outer-install-check", "cwd": str(tmp_path)})
    startup = subprocess.run([str(roots["cli"] / "hooks/gear"), "--host", launcher_host, "session-start"],
                             input=payload, cwd=tmp_path, env=env, capture_output=True,
                             text=True, check=False, timeout=30)
    assert startup.returncode == 0, startup.stdout + startup.stderr
    assert startup.stdout == "", startup.stdout
    result = subprocess.run([str(gear), "--host", launcher_host, "memory-ledger", "ledger",
                             "--host", host, "selftest"],
                            cwd=tmp_path, env=env, capture_output=True, text=True, check=False, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "all anchors hold" in result.stdout
    assert not (tmp_path / ".memory-ledger").exists()
