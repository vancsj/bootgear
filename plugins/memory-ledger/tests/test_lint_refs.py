"""`lint` SPLIT and ref-state lines: SPLIT after a rival, mainline recognition, REF-GONE next to a mainline sibling.

Every run is a subprocess against temp ledger roots; ref tests need a clone whose origin URL names the repo
(`widgets`), so they build one and run every `ledger.py` call from inside it.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from rules_test_support import TempLedgerCase

Q = "Which colour is the sky?"


class RefLintCase(TempLedgerCase):
    def make_clone(self, branch: str, name: str = "") -> Path:
        """A clone of `widgets.git` with one commit pushed to `origin/<branch>`."""
        base = self.temp / name
        base.mkdir(parents=True, exist_ok=True)
        bare = base / "widgets.git"
        clone = base / "widgets"
        subprocess.run(["git", "init", "--bare", "-q", "-b", branch, str(bare)], check=True)
        subprocess.run(["git", "clone", "-q", str(bare), str(clone)], check=True,
                       capture_output=True)
        for args in (["checkout", "-q", "-b", branch], ["commit", "-q", "--allow-empty", "-m", "init"],
                     ["push", "-q", "origin", branch]):
            subprocess.run(["git", "-C", str(clone), *args], check=True, env=self.env(),
                           capture_output=True)
        return clone

    def run_in(self, cwd: Path, *args: str, env: dict[str, str] | None = None
               ) -> subprocess.CompletedProcess[str]:
        import sys

        from rules_test_support import LEDGER
        return subprocess.run([sys.executable, str(LEDGER), *args], cwd=cwd,
                              env=env or self.env(), capture_output=True, text=True, check=False)

    def new(self, cwd: Path, slug: str, *extra: str, question: str = Q) -> None:
        result = self.run_in(cwd, "new", slug, "--local", "--q", question, "--claim", "The sky is blue.",
                             "--because", "Look up.", "--evidence", "true", "--as", "author-a", *extra)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def rival(self, cwd: Path, slug: str, claim: str, *extra: str) -> None:
        result = self.run_in(cwd, "rival", slug, "--claim", claim, "--because", "Look up.",
                             "--evidence", "true", "--as", "author-b", *extra)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def lint(self, cwd: Path, env: dict[str, str] | None = None) -> str:
        return self.run_in(cwd, "lint", "--only", "local", env=env).stdout


class SplitLintTests(RefLintCase):
    def split(self, cwd: Path, slug: str, aid: str) -> None:
        result = self.run_in(cwd, "sign", slug, aid, "--fail", "--output", "differs", "--as", "other")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_a_split_answer_stops_reporting_once_a_rival_exists(self) -> None:
        self.new(self.temp, "tech/seed")
        cases = (("first-answer", "a1", "The sky is grey."),
                 ("last-answer", "a2", "The sky is clear."))
        for case, aid, rival in cases:
            with self.subTest(case=case):
                self.split(self.temp, "tech/seed", aid)
                out = self.lint(self.temp)
                self.assertRegex(out, rf"SPLIT\s+tech/seed {aid}")
                if aid == "a2":
                    self.assertNotRegex(out, r"SPLIT\s+tech/seed a1")
                self.rival(self.temp, "tech/seed", rival)
                self.assertNotIn("SPLIT", self.lint(self.temp))


class MainlineRecognitionTests(RefLintCase):

    def test_a_remote_mainline_name_is_not_ref_checked_under_a_configured_short_one(self) -> None:
        clone = self.make_clone("master")
        for case, ref in (("short", "master"), ("remote", "origin/master")):
            with self.subTest(case=case):
                self.new(clone, "tech/" + case, "--ref", ref, "--repo", "widgets", "--anyway")
                self.assertNotIn("REF-", self.lint(clone, {**self.env(), "LEDGER_REF": "master"}))


class RefLandedTests(RefLintCase):
    def test_a_landed_branch_is_reported_until_a_mainline_sibling_exists(self) -> None:
        clone = self.make_clone("main")
        subprocess.run(["git", "-C", str(clone), "branch", "feature"], check=True)
        self.new(clone, "tech/landed", "--ref", "feature")
        self.assertRegex(self.lint(clone), r"REF-LANDED\s+tech/landed a1")
        self.rival(clone, "tech/landed", "The sky is grey.", "--ref", "main", "--repo", str(clone))
        self.assertNotIn("REF-", self.lint(clone))


class RefGoneTests(RefLintCase):
    def test_a_mainline_sibling_silences_ref_gone_by_path_and_by_name(self) -> None:
        cases = (("by-path", "main", "path", "main", False),
                 ("by-name", "main", "widgets", "main", False),
                 ("other-repo", "main", "otherrepo", "main", True),
                 ("no-mainline", "trunk", "widgets", None, True))
        for case, branch, repo, ref, gone in cases:
            with self.subTest(case=case):
                clone = self.make_clone(branch, name=case)
                slug = "tech/" + case
                self.new(clone, slug, "--ref", "ghost", "--anyway")
                self.assertRegex(self.lint(clone), rf"REF-GONE\s+{slug} a1")
                extra = ("--ref", ref) if ref else ()
                self.rival(clone, slug, "The sky is grey.", "--repo", str(clone) if repo == "path" else repo, *extra)
                out = self.lint(clone)
                if gone:
                    self.assertRegex(out, rf"REF-GONE\s+{slug} a1")
                else:
                    self.assertNotRegex(out, rf"REF-\S+\s+{slug} a1")

    def test_a_ref_without_a_repo_still_reports_ref_unscoped(self) -> None:
        """A `Ref:` with no `Repo:` is still reported as unscoped."""
        clone = self.make_clone("main")
        self.new(self.temp, "tech/unscoped", "--ref", "ghost")
        self.assertRegex(self.lint(clone), r"REF-UNSCOPED\s+tech/unscoped a1")
