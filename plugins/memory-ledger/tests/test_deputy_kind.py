"""The third ledger kind, `deputy`: constants, root resolution and the default open set.

Commands use isolated temporary ledger roots.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from rules_test_support import _git_repo, ledger_cli

from quality.cli_test_support import run_cli

PLUGIN = Path(__file__).resolve().parents[1]
# `new` signs with this Claude id when the host did not set one, also in a Codex shell.
os.environ.setdefault("CLAUDE_CODE_SESSION_ID", "deputy-kind-test-session")
os.environ["BOOTGEAR_HOST"] = "claude"
sys.path.insert(0, str(PLUGIN / "scripts"))

from ledgerlib.config import open_ledgers

LEDGER = PLUGIN / "scripts" / "ledger.py"


def run_ledger(*args: str, real: bool = False) -> subprocess.CompletedProcess:
    if real:
        return subprocess.run([sys.executable, str(LEDGER), *args], capture_output=True, text=True, check=False)
    return run_cli(ledger_cli.main, [str(LEDGER), *args], env=dict(os.environ), cwd=Path.cwd())


def init_root(path: Path) -> Path:
    _git_repo(path)
    return path


class DeputyWriteTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.shared = init_root(base / "shared")
        self.local = init_root(base / "local")
        self.deputy = init_root(base / "deputy")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def roots(self) -> list[str]:
        return ["--root", str(self.shared), "--local-root", str(self.local),
                "--deputy-root", str(self.deputy)]

    def new(self, *extra: str) -> subprocess.CompletedProcess:
        return run_ledger(*self.roots(), "new", "deputy-probe", "--q", "Is X allowed?",
                          "--claim", "X is allowed", "--because", "Because: test. Context: none.",
                          "--evidence", "true", *extra)

    def test_new_deputy_writes_to_the_deputy_root_while_shared_and_local_are_open(self) -> None:
        for case, flags, expected in (("explicit-deputy", ("--deputy",), "deputy"),
                                       ("single-shared", (), "shared")):
            with self.subTest(case=case):
                if expected == "shared":
                    shutil.rmtree(self.deputy)
                    shutil.rmtree(self.local)
                result = self.new(*flags)
                self.assertEqual(result.returncode, 0, result.stderr)
                for kind in ("shared", "local", "deputy"):
                    found = list(getattr(self, kind).rglob("deputy-probe.md"))
                    self.assertEqual(bool(found), kind == expected)

    def test_three_ledgers_open_without_a_flag_refuses_and_writes_nothing(self) -> None:
        r = self.new()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("say which ledger", r.stderr)
        self.assertFalse(list(self.deputy.rglob("deputy-probe.md")))

    def test_new_deputy_refuses_when_the_deputy_root_is_absent(self) -> None:
        shutil.rmtree(self.deputy)
        for case, local_open in (("shared-and-local", True), ("shared-only", False)):
            with self.subTest(case=case):
                if not local_open:
                    shutil.rmtree(self.local)
                result = self.new("--deputy")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("no deputy ledger", result.stderr)
                for root in (self.shared, self.local, self.deputy):
                    self.assertFalse(list(root.rglob("deputy-probe.md")))

    def test_deputy_root_equal_to_shared_refuses_and_writes_nothing(self) -> None:
        r = run_ledger("--root", str(self.shared), "--local-root", str(self.local),
                       "--deputy-root", str(self.shared), "new", "deputy-probe", "--q",
                       "Is X allowed?", "--claim", "X is allowed", "--because",
                       "Because: test. Context: none.", "--evidence", "true", "--deputy")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("same path", r.stderr)
        self.assertFalse(list(self.shared.rglob("deputy-probe.md")))

    def test_sign_with_only_deputy_signs_the_deputy_entry_as_another_session(self) -> None:
        self.assertEqual(self.new("--deputy").returncode, 0)
        entry, = self.deputy.rglob("deputy-probe.md")
        for case, only, kinds, accepted in (("default", None, ["shared", "local"], False),
                                            ("deputy", "deputy", ["deputy"], True)):
            with self.subTest(case=case):
                opened = open_ledgers(str(self.shared), str(self.local), only=only,
                                      deputy_override=str(self.deputy))
                self.assertEqual([ledger.kind for ledger in opened], kinds)
                before = entry.read_bytes()
                flags = ("--only", only) if only else ()
                result = run_ledger(*self.roots(), "sign", "deputy-probe", "a1", *flags, "--as", "session-b")
                self.assertEqual(result.returncode == 0, accepted, result.stderr)
                if accepted:
                    self.assertIn("session-b", entry.read_text(encoding="utf-8"))
                else:
                    self.assertEqual(entry.read_bytes(), before)


class DeputySetupTest(unittest.TestCase):
    def test_setup_steps_create_the_deputy_ledger_with_its_charter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shared, local = init_root(base / "shared"), init_root(base / "local")
            deputy = base / "deputy"
            subprocess.run(["git", "init", "-q", str(deputy)], check=True)
            (deputy / ".gitignore").write_text(".ledger-cache.json\n", encoding="utf-8")
            roots = ["--root", str(shared), "--local-root", str(local),
                     "--deputy-root", str(deputy)]
            seeded = run_ledger(*roots, "rules", "--init", "--only", "deputy", real=True)
            self.assertEqual(seeded.returncode, 0, seeded.stderr)
            self.assertTrue((deputy / "WHAT-BELONGS.txt").is_file())
            charter = run_ledger(*roots, "new", "decisions/_about", "--deputy",
                                 "--q", "What belongs here?", "--claim", "Decisions the user made",
                                 "--because", "Because: setup test. Context: none.",
                                 "--evidence", "true")
            self.assertEqual(charter.returncode, 0, charter.stderr)
            self.assertTrue((deputy / "decisions" / "_about.md").is_file())
            lint = run_ledger(*roots, "lint", "--only", "deputy")
            self.assertNotIn("NO-ABOUT", lint.stdout, lint.stdout)


class DeputyLocalOnlyTest(unittest.TestCase):
    def test_deputy_entry_may_name_a_machine_path_and_audit_does_not_flag_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shared, local = init_root(base / "shared"), init_root(base / "local")
            deputy = init_root(base / "deputy")
            roots = ["--root", str(shared), "--local-root", str(local),
                     "--deputy-root", str(deputy)]
            machine_path = f"test -f {Path.home()}/.bootgear/session/run.md"
            r = run_ledger(*roots, "new", "deputy-path", "--q", "Where is the session?",
                           "--claim", "The session file is in the session directory",
                           "--because", "Because: test. Context: none.",
                           "--evidence", machine_path, "--deputy")
            self.assertEqual(r.returncode, 0, r.stderr)
            audit = run_ledger(*roots, "audit", "--only", "deputy")
            self.assertNotIn("UNPORTABLE", audit.stdout, audit.stdout)


class DeputyRootsReportTest(unittest.TestCase):
    def test_resolve_roots_reports_the_deputy_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            r = run_ledger("--root", str(base / "shared"), "--local-root", str(base / "local"),
                           "--deputy-root", str(base / "deputy"), "resolve-roots")
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = [line.split() for line in r.stdout.splitlines() if line.strip()]
            self.assertEqual([row[0] for row in lines], ["shared", "local", "deputy"], r.stdout)
            self.assertEqual(lines[2][1], str(base / "deputy"))


class DeputyDoctorTest(unittest.TestCase):
    def doctor(self, shared: Path, local: Path, deputy: Path) -> dict:
        r = run_ledger("--root", str(shared), "--local-root", str(local),
                       "--deputy-root", str(deputy), "doctor", "--json")
        return json.loads(r.stdout)

    def deputy_warnings(self, report: dict) -> list[str]:
        return [w for w in report["warnings"] if w.startswith("deputy ledger")]

    def test_missing_deputy_root_warns_and_leaves_capability_status_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shared, local = init_root(base / "shared"), init_root(base / "local")
            deputy = init_root(base / "deputy")
            present = self.doctor(shared, local, deputy)
            shutil.rmtree(deputy)
            for case, exists in (("missing", False), ("not-git", True)):
                with self.subTest(case=case):
                    if exists:
                        deputy.mkdir()
                    report = self.doctor(shared, local, deputy)
                    self.assertEqual(len(self.deputy_warnings(report)), 1, report)
                    self.assertEqual(report["status"], present["status"])


class DeputyRulesTest(unittest.TestCase):
    def test_rules_init_only_deputy_seeds_what_belongs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shared, local = init_root(base / "shared"), init_root(base / "local")
            deputy = init_root(base / "deputy")
            r = run_ledger("--root", str(shared), "--local-root", str(local),
                           "--deputy-root", str(deputy), "rules", "--init", "--only", "deputy")
            self.assertEqual(r.returncode, 0, r.stderr)
            rules = deputy / "WHAT-BELONGS.txt"
            self.assertTrue(rules.is_file())
            self.assertIn("deputy", rules.read_text(encoding="utf-8").lower())
            self.assertFalse((shared / "WHAT-BELONGS.txt").exists())
            self.assertFalse((local / "WHAT-BELONGS.txt").exists())


if __name__ == "__main__":
    unittest.main()
