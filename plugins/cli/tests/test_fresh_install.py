from __future__ import annotations

import contextlib
import io
import json
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from bootgear_cli import native_setup, runtime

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


class SetupHandoffTests(unittest.TestCase):
    def test_setup_hands_ledger_configuration_to_its_own_skill(self) -> None:
        for host in ("claude", "codex"):
            for operation in ("install", "configure", "repair"):
                with self.subTest(host=host, operation=operation), tempfile.TemporaryDirectory() as tmp:
                    base = Path(tmp)
                    cli = base / "cli"
                    cli.mkdir()
                    (cli / "uv.lock").touch()
                    installer = SimpleNamespace(
                        profile=base / "profile", caller=base,
                        packages=Mock(return_value=(
                            {"cli": {"root": cli, "enabled": True},
                             "memory-ledger": {"enabled": True}},
                            {"cli", "memory-ledger"}, [],
                        )),
                    )
                    with (patch.dict(os.environ, {"HOME": str(base), "XDG_DATA_HOME": str(base / "data")}),
                          patch.object(native_setup, "_installer", return_value=installer),
                          patch.object(native_setup.runtime, "setup", return_value=base / "runtime"),
                          patch.object(native_setup.runtime, "record_interpreter", return_value=base / "python"),
                          patch.object(native_setup.hook_loader, "query_inventory", return_value=[]),
                          patch.object(native_setup.hook_loader, "write_profile_inventory")):
                        result = native_setup.execute_setup(host, operation, ("memory-ledger",))
                    self.assertTrue(any("memory-ledger:setup" in step for step in result["pending"]), result)
                    self.assertFalse((base / ".memory-ledger").exists())
                    output = io.StringIO()
                    with (patch.object(native_setup, "execute_setup", return_value=result),
                          patch.object(native_setup.clikit, "host", return_value=host),
                          patch("sys.argv", ["setup", "--operation", operation]),
                          contextlib.redirect_stdout(output)):
                        self.assertEqual(native_setup.main(), 0)
                    self.assertIn("memory-ledger:setup", output.getvalue())
                    self.assertNotIn("Plugins ready:", output.getvalue())
