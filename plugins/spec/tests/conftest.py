"""Shared fixture: the public Gear route for spec-feedback with stub peer commands."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]
GEAR = REPO / "plugins" / "cli" / "bin" / "gear"
HOST = os.environ.get("BOOTGEAR_TEST_HOST", "claude")
sys.path.insert(0, str(REPO / "plugins" / "cli" / "src"))
sys.path.insert(0, str(PLUGIN / "src"))


@dataclass
class FeedbackRunner:
    root: Path
    task: Path
    env: dict[str, str]

    @property
    def prefix(self) -> list[str]:
        return [str(GEAR), "--host", self.env["BOOTGEAR_HOST"], "--root", str(self.root),
                "spec", "spec-feedback"]

    def __call__(self, command, *args, **overrides):
        from spec_feedback.cli import main

        from quality.cli_test_support import run_cli

        host = overrides.get("BOOTGEAR_HOST", self.env["BOOTGEAR_HOST"])
        prefix = [str(GEAR), "--host", host, "--root", str(self.root), "spec", "spec-feedback"]
        argv = [*command.split(), "--task-folder", str(self.task), "--json", *map(str, args)]
        if command == "settings" or overrides or os.getenv("BOOTGEAR_TEST_REAL_GEAR") == "1":
            result = subprocess.run([*prefix, *argv], env={**self.env, **overrides}, cwd=self.task.parent,
                                    text=True, capture_output=True, check=False)
        else:
            env = {**self.env, "GEAR_ROOT": str(self.root), "GEAR_CALLER_CWD": str(self.task.parent)}
            result = run_cli(main, ["spec-feedback", *argv], env=env, cwd=self.task.parent)
        assert result.stdout, result.stderr
        return result, json.loads(result.stdout)


@pytest.fixture
def feedback(tmp_path: Path):
    task = tmp_path / "task"
    task.mkdir()
    evidence = tmp_path / "raw.txt"
    evidence.write_text("required output differs from observed output")
    inventory = tmp_path / "observations.json"
    inventory.write_text(json.dumps({"observations": [{"id": "O1", "evidence_paths": [str(evidence)]}]}))
    checks = tmp_path / "checks.json"
    checks.write_text(json.dumps({"slate": "s1", "checks": [{"id": "O1", "state": "checked",
        "evidence_refs": ["independent trace:1"], "disposition": "The required output holds on the traced path.",
        "claim_ids": []}]}))
    commands = tmp_path / "commands"
    commands.mkdir()
    helper = commands / "public-helper"
    helper.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
name = Path(sys.argv[0]).name
with open(os.environ["CALL_LOG"], "a") as log:
    log.write(json.dumps([name, *sys.argv[1:]]) + "\\n")
if name == "self-review":
    print(json.dumps({"outcome": "ready", "record_exists": False, "checkpoints": json.loads(os.environ.get("HISTORY", "[]"))}))
elif sys.argv[1] == "status":
    print(json.dumps({"slate": "s1", "claims": [{"id": "F001"}]}))
else:
    ok = os.environ.get("GATE_OPEN") != "1"
    print(json.dumps({"slate": "s1", "ok": ok, "problems": [] if ok else ["F001 is open in attack"]}))
    sys.exit(0 if ok else 1)
''')
    helper.chmod(0o755)
    for name in ("self-review", "converge"):
        (commands / name).symlink_to(helper)
    registry = tmp_path / "registry"
    spec_plugin = registry / "plugins" / "spec"
    spec_plugin.mkdir(parents=True)
    shutil.copyfile(PLUGIN / "gear.toml", spec_plugin / "gear.toml")
    (spec_plugin / "src").symlink_to(PLUGIN / "src", target_is_directory=True)

    def register(base: Path, name: str, entries: dict[str, list[str]]) -> Path:
        plugin_root = base / name
        plugin_root.mkdir(parents=True)
        lines = ["[plugin]", f'name = "{name}"', ""]
        for command, executable in entries.items():
            lines.extend((f"[commands.{command}]", "exec = [" + ", ".join(
                json.dumps(item) for item in executable) + "]", ""))
        (plugin_root / "gear.toml").write_text("\n".join(lines))
        return plugin_root

    register(registry / "plugins", "review", {
        "self-review": ["python3", str(commands / "self-review")],
    })
    register(registry / "plugins", "converge", {
        "converge": ["python3", str(commands / "converge")],
    })
    log = tmp_path / "calls.jsonl"
    safe_path = os.pathsep.join((str(commands), str(Path(sys.executable).parent), "/usr/bin", "/bin"))
    env = {**os.environ, "PATH": safe_path, "BASH_ENV": "/dev/null",
           "CALL_LOG": str(log), "BOOTGEAR_HOST": HOST, "BOOTGEAR_OUTPUT": "prose",
           "SPEC_FEEDBACK_TEST_UNUSED": "1", "BOOTGEAR_SESSION_ID": "run-a"}
    for name in ("GEAR_CALLER_CWD", "CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID"):
        env.pop(name, None)

    run = FeedbackRunner(registry, task, env)
    return task, inventory, checks, run, log
