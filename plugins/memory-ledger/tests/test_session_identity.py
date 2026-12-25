from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bootgear_cli import host_context

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "scripts"))

from ledgerlib.context import InvocationContext
from ledgerlib.identity import resolve_identity


class SessionIdentityTests(unittest.TestCase):
    def context(self, env: dict[str, str], *, host: str | None = None,
                session_id: str | None = None) -> InvocationContext:
        with patch.dict(os.environ, env, clear=True):
            return InvocationContext.from_environment(host=host, session_id=session_id)

    def test_explicit_session_option_wins_over_environment(self) -> None:
        both = {"CLAUDE_CODE_SESSION_ID": "claude-session", "CODEX_SESSION_ID": "codex-session"}
        shared = {"BOOTGEAR_SESSION_ID": "shared-session", "CLAUDE_CODE_SESSION_ID": "claude-session"}
        cases = (
            ("explicit-session", shared, "codex", "explicit-session", None, "codex", "explicit-session", "codex:explicit-session"),
            ("shared-session", shared, "codex", None, None, "codex", "shared-session", "codex:shared-session"),
            ("claude-fallback", {"CLAUDE_CODE_SESSION_ID": "claude-session"}, "codex", None, None, "codex", "claude-session", "codex:claude-session"),
            ("shared-host", dict(shared, BOOTGEAR_HOST="codex"), None, None, None, "codex", "shared-session", "codex:shared-session"),
            ("explicit-host", dict(shared, BOOTGEAR_HOST="codex"), "claude", None, None, "claude", "shared-session", "shared"),
            ("standalone", {"BOOTGEAR_SESSION_ID": "shared-session"}, None, None, None, "standalone", "shared-session", "shared-session"),
            ("codex-session", {"CODEX_SESSION_ID": "codex-session"}, "codex", None, None, "codex", "codex-session", "codex:codex-session"),
            ("codex-inferred", {"CODEX_SESSION_ID": "codex-session"}, None, None, None, "codex", "codex-session", "codex:codex-session"),
            ("codex-over-ancestor", both, "codex", None, "claude", "codex", "codex-session", "codex:codex-session"),
            ("claude-over-ancestor", both, "claude", None, "codex", "claude", "claude-session", "claude"),
        )
        for case, env, host, session, ancestor, expected_host, expected_session, signer in cases:
            with self.subTest(case=case), patch.object(host_context, "_ancestor_host", return_value=ancestor):
                context = self.context(env, host=host, session_id=session)
                self.assertEqual((context.host, context.session_id), (expected_host, expected_session))
                self.assertEqual(resolve_identity(context), signer)

    def test_declared_host_picks_its_session_variable(self) -> None:
        for host, expected in (("codex", "codex-session"), ("claude", "claude-session")):
            with self.subTest(host=host):
                context = self.context({"BOOTGEAR_HOST": host,
                                        "CLAUDE_CODE_SESSION_ID": "claude-session",
                                        "CODEX_SESSION_ID": "codex-session"})

                self.assertEqual(context.host, host)
                self.assertEqual(context.session_id, expected)
        self.assertEqual(resolve_identity(self.context({
            "BOOTGEAR_HOST": "codex", "CLAUDE_CODE_SESSION_ID": "claude-session",
            "CODEX_SESSION_ID": "codex-session"})), "codex:codex-session")

    def doctor(self, base: Path, extra_env: dict[str, str], *mode: str) -> str:
        roots = []
        for name in ("shared", "local"):
            if not (base / name).is_dir():
                subprocess.run(["git", "init", "-q", str(base / name)], check=True)
            roots.append(str(base / name))
        env = {key: value for key, value in os.environ.items()
               if key not in {"BOOTGEAR_HOST", "BOOTGEAR_SESSION_ID", "BOOTGEAR_OUTPUT",
                              "CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID"}}
        env.update(HOME=str(base), **extra_env)
        result = subprocess.run(
            [sys.executable, str(PLUGIN / "scripts" / "ledger.py"), "--root", roots[0],
             "--local-root", roots[1], "doctor", *mode],
            cwd=base, env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_doctor_reports_the_codex_session_without_a_claude_variable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            codex = {"CODEX_SESSION_ID": "codex-session"}
            warnings = json.loads(self.doctor(Path(tmp), codex, "--json"))["warnings"]
            self.assertFalse([w for w in warnings if "session identity unset" in w], warnings)
            self.assertRegex(self.doctor(Path(tmp), codex, "--prose"),
                             r"session id +codex session_id=codex-session\n")

    def test_missing_signer_names_the_environment_and_the_override(self) -> None:
        cases = (
            ("standalone", None, ("no signer", "--session-id", "--as", "Claude Code", "Codex", "Pi")),
            ("claude", "claude", ("no signer", "--session-id", "--as", "Claude Code", "Codex", "Pi")),
            ("codex", "codex", ("invalid signer identity", "Codex", "--session-id")),
        )
        for case, host, tokens in cases:
            with self.subTest(case=case):
                with self.assertRaises(SystemExit) as raised:
                    resolve_identity(self.context({}, host=host))
                for token in tokens:
                    self.assertIn(token, str(raised.exception.code))


if __name__ == "__main__":
    unittest.main()
