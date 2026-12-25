from __future__ import annotations

import json
import shlex
import shutil
import sys
from pathlib import Path

import pytest
from bootgear_cli import runtime

from .cli_integration_test_support import REPO, GearIntegrationTestsCase

pytestmark = pytest.mark.real_gear


class BuiltinInventoryTests(GearIntegrationTestsCase):
    def test_builtin_with_an_existing_root_keeps_its_registered_commands(self) -> None:
        root = self._plugin(self.base / "bundled", "fixture-builtin", "ready")
        self.claude_list.write_text(json.dumps([
            {"id": "cc-plugin-agents-md@builtin", "enabled": True, "installPath": str(root)},
        ]))
        result = self._run("claude", "reconcile")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("fixture-builtin probe", result.stdout)

    def test_builtin_records_do_not_hide_missing_marketplace_plugins(self) -> None:
        self.claude_list.write_text(json.dumps([
            {"id": "cc-plugin-easel@builtin", "enabled": True},
            {"id": "agents-md@builtin", "enabled": True, "installPath": "/missing/builtin"},
            {"id": "absent@bootgear", "enabled": True, "installPath": "/missing/plugin"},
        ]))
        result = self._run("claude", "reconcile")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("@builtin", result.stderr)
        self.assertIn("absent@bootgear is missing", result.stderr)
        records = json.loads(self.claude_list.read_text())
        self.claude_list.write_text(json.dumps(records[:2]))
        result = self._run("claude", "reconcile")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")


class SetupPublicCommandTests(GearIntegrationTestsCase):
    def test_fresh_profiles_receive_the_ledger_handoff_without_auth(self) -> None:
        runtimes = self.data / "bootgear/runtimes"
        shutil.copytree(runtime.environment_path().parent, runtimes)
        base_python = Path(sys.executable).resolve()
        (self.data / "bootgear/python").write_text(f"{base_python}\n")
        interpreter = runtimes / runtime.environment_path().name / "bin/python"
        self._write_executable(interpreter, (
            "#!/bin/sh\n"
            f'if [ "$1" = -I ]; then printf "%s\\n" {shlex.quote(str(base_python))}; '
            f'else exec {shlex.quote(sys.executable)} "$@"; fi\n'
        ))
        self.env["HOME"] = str(self.base)
        for profile in (self.claude_home, self.codex_home):
            profile.mkdir(parents=True)
        self._write_executable(self.bin / "uv", (
            "#!/bin/sh\n"
            'case "$1 $2" in\n'
            f'  "python find") printf "%s\\n" "{Path(sys.executable).resolve()}" ;;\n'
            '  "sync "*) exit 0 ;;\n'
            '  *) printf "unexpected uv call\\n" >&2; exit 98 ;;\n'
            "esac\n"
        ))
        for host in ("claude", "codex"):
            if host == "claude":
                marketplace = [{"name": "bootgear", "source": "directory",
                                "path": str(REPO), "installLocation": str(REPO)}]
            else:
                marketplace = {"marketplaces": [{"name": "bootgear", "root": str(REPO),
                               "marketplaceSource": {"sourceType": "local", "source": str(REPO)}}]}
            records = []
            for name in ("cli", "memory-ledger"):
                root = REPO / "plugins" / name
                version = json.loads((root / ".claude-plugin/plugin.json").read_text())["version"]
                if host == "claude":
                    records.append({"id": f"{name}@bootgear", "enabled": True, "installPath": str(root)})
                else:
                    cache = self.codex_home / "plugins/cache/bootgear" / name / version
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.symlink_to(root, target_is_directory=True)
                    records.append({"name": name, "enabled": True, "version": version,
                                    "marketplaceName": "bootgear"})
            inventory = records if host == "claude" else {"installed": records}
            self._write_executable(self.bin / host, (
                "#!/usr/bin/env python3\nimport json, sys\n"
                "args = sys.argv[1:]\n"
                f"if args == ['plugin', 'marketplace', 'list', '--json']: print(json.dumps({marketplace!r}))\n"
                f"elif args in (['plugin', 'list', '--json'], ['plugin', 'list', '--marketplace', 'bootgear', '--json']): print(json.dumps({inventory!r}))\n"
                "else: raise SystemExit('unexpected native call: ' + ' '.join(args))\n"
            ))
            for operation in ("install", "configure", "repair"):
                with self.subTest(host=host, operation=operation):
                    result = self._run(host, "--root", str(REPO), "cli", "setup",
                                       "--operation", operation, "--plugin", "memory-ledger")
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("memory-ledger:setup", result.stdout)
                    self.assertIn("Plugins prepared: cli, memory-ledger", result.stdout)
                    self.assertFalse((self.base / ".memory-ledger").exists())
                    self.assertFalse((self.claude_home / ".credentials.json").exists())
                    self.assertFalse((self.codex_home / "auth.json").exists())
