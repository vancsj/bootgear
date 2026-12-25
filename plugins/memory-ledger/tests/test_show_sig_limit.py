"""`show` prints every ✗ and the newest few ✓; `--all-sigs` prints every signature.

Commands use isolated temporary ledger roots.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bootgear_cli.clikit import gear_command
from rules_test_support import _git_repo, ledger_cli

from quality.cli_test_support import run_cli

PLUGIN = Path(__file__).resolve().parents[1]
LEDGER = PLUGIN / "scripts" / "ledger.py"
sys.path.insert(0, str(PLUGIN / "scripts"))
from ledgerlib.constants import SHOW_MAX_YES_SIGS

SLUG = "tools/vote-limit"
QUESTION = "Should show print every signature?"
CLAIM = "Show prints every signature"
# A Claude signer is the first segment of the session id, so these stay distinct.
AUTHOR = "a0000000-0000-0000-0000-000000000000"
DISSENT = "d0000000-0000-0000-0000-000000000000"
VOTERS = [f"{n:08d}-0000-0000-0000-000000000000" for n in range(1, 8)]
# ✓ sessions in signing order: the author signs at `new`, then the voters.
SIGNED_YES = [AUTHOR, *VOTERS]
TOTAL_YES = len(SIGNED_YES)


def who_of(session: str) -> str:
    return session.split("-")[0]


class ShowSigLimitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        base = Path(cls._tmp.name)
        cls.roots = []
        for name in ("shared", "local", "deputy"):
            root = base / name
            _git_repo(root)
            cls.roots.append(str(root))
        r = cls.ledger("new", SLUG, "--shared", "--q", QUESTION, "--claim", CLAIM,
                       "--because", "Because: test. Context: none.", "--evidence", "true",
                       session=AUTHOR)
        assert r.returncode == 0, r.stderr
        for n, session in enumerate(VOTERS, start=1):
            if n == 2:
                # The ✗ sits before the second ✓ in file order, outside the newest-five window.
                r = cls.ledger("sign", SLUG, "a1", "--fail", "--output", "boom",
                               session=DISSENT)
                assert r.returncode == 0, r.stderr
            r = cls.ledger("sign", SLUG, "a1", session=session)
            assert r.returncode == 0, r.stderr

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @classmethod
    def ledger(cls, *args: str, session: str = AUTHOR, host: str = "claude",
               real: bool = False) -> subprocess.CompletedProcess:
        shared, local, deputy = cls.roots
        env = {**os.environ, "CLAUDE_CODE_SESSION_ID": session, "BOOTGEAR_HOST": "claude"}
        argv = [str(LEDGER), "--host", host, "--session-id", session, "--root", shared,
                "--local-root", local, "--deputy-root", deputy, *args]
        if real:
            return subprocess.run([sys.executable, *argv], capture_output=True, text=True,
                                  check=False, env=env)
        return run_cli(ledger_cli.main, argv, env=env, cwd=Path.cwd())

    @staticmethod
    def sig_lines(stdout: str) -> tuple[list[str], list[str]]:
        lines = stdout.splitlines()
        return ([ln for ln in lines if ln.startswith("    ✓ ")],
                [ln for ln in lines if ln.startswith("    ✗ ")])

    def test_default_shows_every_fail_and_the_newest_yes(self) -> None:
        r = self.ledger("show", SLUG)
        self.assertEqual(r.returncode, 0, r.stderr)
        yes, no = self.sig_lines(r.stdout)
        self.assertEqual(len(yes), SHOW_MAX_YES_SIGS, r.stdout)
        self.assertEqual(len(no), 1, r.stdout)
        self.assertIn(who_of(DISSENT), no[0])
        newest = SIGNED_YES[-SHOW_MAX_YES_SIGS:]
        oldest = SIGNED_YES[:-SHOW_MAX_YES_SIGS]
        for session in newest:
            self.assertTrue(any(f" {who_of(session)} " in ln for ln in yes), r.stdout)
        for session in oldest:
            self.assertFalse(any(f" {who_of(session)} " in ln for ln in yes), r.stdout)
        self.assertIn(who_of(VOTERS[-1]), yes[0])  # newest first
        prog = os.environ.get("BOOTGEAR_PROG") or gear_command("memory-ledger", "ledger", host="claude")
        hidden = TOTAL_YES - SHOW_MAX_YES_SIGS
        footer = r.stdout.splitlines()[-1]
        self.assertEqual(re.findall(r"\d+", footer.split("`", 1)[0]), [str(hidden)])
        self.assertIn("✓", footer)
        self.assertIn(f"`{prog} show {SLUG} --all-sigs`", footer)
        self.assertIn(f"{TOTAL_YES}✓/1✗", r.stdout, r.stdout)

    def test_all_sigs_prints_every_signature(self) -> None:
        r = self.ledger("show", SLUG, "--all-sigs", real=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        yes, no = self.sig_lines(r.stdout)
        self.assertEqual(len(yes), TOTAL_YES, r.stdout)
        self.assertEqual(len(no), 1, r.stdout)
        self.assertNotIn("not shown", r.stdout)
        self.assertIn(who_of(VOTERS[-1]), yes[0])  # newest first
        self.assertIn(f"{TOTAL_YES}✓/1✗", r.stdout, r.stdout)

    def test_footer_counts_only_valid_yes_signatures(self) -> None:
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                slug = "tools/voided-tail-" + host
                fresh = "f0000000-0000-0000-0000-000000000000"
                created = self.ledger("new", slug, "--shared", "--q", "Does the footer skip voided ✓?",
                                      "--claim", "The footer skips voided ✓.",
                                      "--because", "Because: test. Context: none.", "--evidence", "true", "--anyway", host=host)
                self.assertEqual(created.returncode, 0, created.stderr)
                for session in VOTERS:
                    signed = self.ledger("sign", slug, "a1", session=session, host=host)
                    self.assertEqual(signed.returncode, 0, signed.stderr)
                path = Path(self.roots[0]) / f"{slug}.md"
                body = path.read_text(encoding="utf-8")
                path.write_text(body.replace("The footer skips voided ✓.", "The footer skips voided ✓ only."),
                                encoding="utf-8")
                resigned = self.ledger("sign", slug, "a1", session=fresh, host=host)
                self.assertEqual(resigned.returncode, 0, resigned.stderr)
                r = self.ledger("show", slug, host=host)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("1✓/0✗", r.stdout, r.stdout)
                self.assertIn(f"{len(VOTERS) + 1} voided by an edit", r.stdout, r.stdout)
                self.assertNotIn("not shown", r.stdout)

    def test_footer_totals_hidden_check_marks_across_answers(self) -> None:
        cases = (("one-hidden-answer", ("a1",)), ("both-hidden-answers", ("a1", "a2")))
        for case, signed_answers in cases:
            with self.subTest(case=case):
                slug = "tools/" + case
                created = self.ledger("new", slug, "--shared", "--q", "Which answers hide marks for " + case + "?",
                                      "--claim", "The first answer.", "--because", "Because: test. Context: none.",
                                      "--evidence", "true", "--anyway")
                self.assertEqual(created.returncode, 0, created.stderr)
                rival = self.ledger("rival", slug, "--claim", "The second answer.",
                                    "--because", "Because: test. Context: none.", "--evidence", "true")
                self.assertEqual(rival.returncode, 0, rival.stderr)
                for aid in signed_answers:
                    for session in VOTERS:
                        signed = self.ledger("sign", slug, aid, session=session)
                        self.assertEqual(signed.returncode, 0, signed.stderr)
                result = self.ledger("show", slug)
                self.assertEqual(result.returncode, 0, result.stderr)
                hidden = TOTAL_YES - SHOW_MAX_YES_SIGS
                footer = result.stdout.splitlines()[-1]
                self.assertEqual(re.findall(r"\d+", footer.split("(", 1)[0]), [str(len(signed_answers) * hidden)])
                self.assertIn("✓", footer)
                self.assertIn("(" + ", ".join(f"{aid} {hidden}" for aid in signed_answers) + ")", footer)

    def test_data_refuses_all_sigs(self) -> None:
        r = self.ledger("show", SLUG, "--data", "--all-sigs")
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("--all-sigs", r.stderr)
        self.assertEqual(r.stdout, "")


if __name__ == "__main__":
    unittest.main()
