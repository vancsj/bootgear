"""`resolve --all`: every match is printed, and the default still applies the score-gap cut.

Commands use isolated temporary ledger roots.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from rules_test_support import _git_repo, ledger_cli

from quality.cli_test_support import run_cli

PLUGIN = Path(__file__).resolve().parents[1]
LEDGER = PLUGIN / "scripts" / "ledger.py"
# `new` signs with this Claude id when the host did not set one, also in a Codex shell.
os.environ.setdefault("CLAUDE_CODE_SESSION_ID", "resolve-all-test-session")
os.environ["BOOTGEAR_HOST"] = "claude"
QUESTION = "Should new scripts run with uv?"
# Six entries that all share some terms with QUESTION, so all six clear the fuzzy floor.
ENTRIES = [
    ("tools/uv-scripts", QUESTION, "Scripts run with uv run --script"),
    ("tools/uv-deps", "Should new scripts pin dependencies with uv?", "Pin script dependencies"),
    ("tools/pip-scripts", "Should scripts run with pip?", "Scripts use pip"),
    ("tools/shell-scripts", "Should new scripts be shell?", "Scripts are shell"),
    ("tools/uv-lock", "Should the repo lock with uv?", "Lock files are uv lock"),
    ("tools/venv-scripts", "Should scripts use a venv?", "Scripts use a venv"),
]


class ResolveAllTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        base = Path(cls._tmp.name)
        cls.roots = []
        for name in ("shared", "local", "deputy"):
            root = base / name
            _git_repo(root)
            cls.roots.append(str(root))
        for slug, question, claim in ENTRIES:
            r = cls.ledger("new", slug, "--shared", "--q", question, "--claim", claim,
                           "--because", "Because: test. Context: none.", "--evidence", "true")
            assert r.returncode == 0, r.stderr

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @classmethod
    def ledger(cls, *args: str, real: bool = False) -> subprocess.CompletedProcess:
        shared, local, deputy = cls.roots
        argv = [str(LEDGER), "--root", shared, "--local-root", local, "--deputy-root", deputy, *args]
        if real:
            return subprocess.run([sys.executable, *argv], capture_output=True, text=True, check=False)
        return run_cli(ledger_cli.main, argv, env=dict(os.environ), cwd=Path.cwd())

    def listed_slugs(self, stdout: str) -> list[str]:
        return [line.split()[2] for line in stdout.splitlines()
                if line.startswith("   ") and "  tools/" in line]

    def test_all_lists_every_match(self) -> None:
        cases = (("limited", QUESTION, (), False, False),
                 ("all", QUESTION, ("--all",), True, False),
                 ("exact", "tools/uv-scripts", ("--all",), True, True))
        for case, query, flags, all_matches, exact in cases:
            with self.subTest(case=case):
                result = self.ledger("resolve", query, *flags, real=case == "limited")
                self.assertEqual(result.returncode, 0, result.stderr)
                if exact:
                    self.assertIn("EXACT    tools/uv-scripts", result.stdout)
                elif all_matches:
                    self.assertEqual(sorted(self.listed_slugs(result.stdout)), sorted(slug for slug, _, _ in ENTRIES), result.stdout)
                    self.assertIn(f"{len(ENTRIES)} candidate(s)", result.stdout)
                    self.assertNotIn("more in", result.stdout)
                    self.assertNotIn("weaker candidate", result.stdout)
                    self.assertIn("── tools/uv-scripts", result.stdout)
                else:
                    self.assertLess(len(self.listed_slugs(result.stdout)), len(ENTRIES), result.stdout)


if __name__ == "__main__":
    unittest.main()
