"""A shared ledger's `Repo:` is a repo name, never a path only one machine can resolve.

Covers `machine_path`, the write gates on `new`, `rival` and `set-repo`, and the
`REPO-PATH` line in `lint`. Every run is a subprocess against temp ledger roots.
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

from rules_test_support import LEDGER, TempLedgerCase, _git, _git_repo

POSIX_PATH = "/srv/checkouts/app"
WINDOWS_PATH = "C:\\work\\app"
RELATIVE_PATH = "../app"
SPACED_PATH = "/srv/my checkouts/app"
QUESTION = "Which colour is the sky?"
LABEL = "Repo: is a machine path (1):"


def lint_prefix(slug: str, aid: str, value: str) -> str:
    return f"REPO-PATH  {slug} {aid}  Repo: {value}"


class RepoPathCase(TempLedgerCase):
    def run_ledger_in(self, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(LEDGER), *args], cwd=cwd,
                              env=self.env(), capture_output=True, text=True, check=False)

    def entry_path(self, kind: str, slug: str) -> Path:
        return (self.shared if kind == "shared" else self.local) / f"{slug}.md"

    def seed(self, kind: str, slug: str = "probe", repo: str | None = None) -> Path:
        args = ["new", slug, f"--{kind}", "--q", QUESTION, "--claim", "The sky is blue.",
                "--because", "Look up.", "--evidence", "true", "--as", "author-a", "--anyway"]
        if repo is not None:
            args += ["--repo", repo]
        result = self.run_ledger(*args)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return self.entry_path(kind, slug)

    def seed_with_repo_line(self, kind: str, repo_line: str, slug: str = "probe") -> Path:
        """An entry whose `Repo:` line is exactly `repo_line`, as a hand edit would leave it."""
        path = self.seed(kind, slug)
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("Evidence: true\n", f"Evidence: true\n{repo_line}\n"),
                        encoding="utf-8")
        return path

    def seed_without_evidence(self, kind: str, repo_line: str, slug: str = "probe") -> Path:
        path = self.entry_path(kind, slug)
        path.write_text(
            f"# {slug}\nQ: {QUESTION}\n\n"
            "## a1 · The sky is blue.                                      "
            f"conf 0.30 · checked 2026-01-01\n{repo_line}\n", encoding="utf-8")
        return path

    def checkout(self, name: str, origin: str) -> Path:
        path = self.temp / name
        _git_repo(path)
        _git(path, "remote", "add", "origin", origin)
        return path

    def write_new(self, repo: str, *extra: str, kind: str = "shared", slug: str = "fresh",
                  cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return self.run_ledger_in(
            cwd or self.temp, "new", slug, f"--{kind}", "--q", QUESTION, "--claim",
            "The sky is blue.", "--because", "Look up.", "--evidence", "true",
            "--as", "author-a", "--anyway", "--repo", repo, *extra)

    def write_rival(self, repo: str | None, *extra: str, slug: str = "probe",
                    cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        repo_args = ["--repo", repo] if repo is not None else []
        return self.run_ledger_in(
            cwd or self.temp, "rival", slug, "--claim", "The sky is grey.",
            "--because", "Overcast.", "--evidence", "true", "--as", "author-b",
            *repo_args, *extra)

    def write_set_repo(self, repo: str, *extra: str,
                       slug: str = "probe") -> subprocess.CompletedProcess[str]:
        return self.run_ledger("set-repo", slug, "a1", repo, *extra)

    def lint(self, *args: str) -> subprocess.CompletedProcess[str]:
        return self.run_ledger("lint", *args)

    @staticmethod
    def repo_path_lines(result: subprocess.CompletedProcess[str]) -> list[str]:
        return [ln for ln in result.stdout.splitlines() if ln.startswith("REPO-PATH")]

    @staticmethod
    def repo_lines(path: Path) -> list[str]:
        return [ln for ln in path.read_text(encoding="utf-8").splitlines()
                if ln.startswith("Repo:")]

    def assert_repo_paths(self, result: subprocess.CompletedProcess[str], expected: list[str]) -> None:
        lines = self.repo_path_lines(result)
        self.assertEqual(len(lines), len(expected), result.stdout)
        for line, prefix in zip(lines, expected, strict=True):
            self.assertTrue(line.startswith(prefix + " "), line)
            self.assertIn("set-repo", line)
            self.assertIn("--force", line)

    def assert_accepted(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def assert_refused(self, result: subprocess.CompletedProcess[str], value: str,
                       local_option: bool) -> None:
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn(LABEL, result.stderr)
        line = next(line for line in result.stderr.splitlines() if f"Repo: {value} " in line)
        self.assertIn("repo name", line)
        self.assertIn("--force", line)
        self.assertEqual("--local" in line, local_option)


def machine_path(value: str | None) -> bool:
    from ledgerlib.model import machine_path as under_test

    return under_test(value)


class MachinePathTests(unittest.TestCase):
    def test_paths_are_machine_paths(self) -> None:
        cases = [("path", value, True) for value in [POSIX_PATH, '/', '~', '~/work/app', '~someone', '\\work\\app', '\\\\host\\share\\app', 'file:///srv/app', 'file:app', 'FILE:///srv/app', 'File:/srv/app', WINDOWS_PATH, 'C:/work/app', 'd:\\app', RELATIVE_PATH, '..', 'a/../b', 'a\\..\\b', 'a/..', 'my app', 'acme/my app', SPACED_PATH, '\t../app']]
        cases += [("name", value, False) for value in ['widgets', 'acme/widgets', 'acme/widgets.git', 'apps/widgets/sub', './app', 'app/..foo', 'a..b/c', '..foo', 'C:', 'x:app', ' widgets ', '\twidgets\n']]
        cases += [("unset", None, False), ("empty", "", False)]
        for case, value, expected in cases:
            with self.subTest(case=case, value=value):
                self.assertEqual(machine_path(value), expected)


class SharedWriteGateTests(RepoPathCase):

    def test_set_repo_refusal_leaves_an_existing_repo_line_alone(self) -> None:
        path = self.seed("shared", repo="acme/widgets")
        before = path.read_bytes()
        result = self.write_set_repo(POSIX_PATH)
        self.assert_refused(result, POSIX_PATH, local_option=False)
        self.assertEqual(path.read_bytes(), before)

    def test_file_url_is_refused_on_every_shared_write(self) -> None:
        path = self.seed("shared", repo="acme/widgets")
        before = path.read_bytes()
        cases = (("posix", POSIX_PATH), ("windows", WINDOWS_PATH), ("relative", RELATIVE_PATH),
                 ("tilde", "~"), ("file-url", "file:///srv/app"),
                 ("uppercase-url", "FILE:///srv/app"), ("spaced", SPACED_PATH))
        for case, value in cases:
            for command, write in (("new", self.write_new), ("rival", self.write_rival),
                                   ("set-repo", self.write_set_repo)):
                with self.subTest(case=case, command=command):
                    self.assert_refused(write(value), value, local_option=command == "new")
                    self.assertFalse(self.entry_path("shared", "fresh").exists())
                    self.assertEqual(path.read_bytes(), before)

    def test_a_leading_space_does_not_bypass_the_gate(self) -> None:
        value = " /srv/checkouts/app"
        path = self.seed("shared")
        before = path.read_bytes()
        for label, result in (("new", self.write_new(value)),
                              ("rival", self.write_rival(value)),
                              ("set-repo", self.write_set_repo(value))):
            with self.subTest(command=label):
                self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
                self.assertIn(LABEL, result.stderr)
        self.assertFalse(self.entry_path("shared", "fresh").exists())
        self.assertEqual(path.read_bytes(), before)


class ForceTests(RepoPathCase):
    def test_new_force_files_a_path_on_the_shared_ledger(self) -> None:
        cases = (("new", self.write_new, POSIX_PATH, "fresh"),
                 ("rival", self.write_rival, POSIX_PATH, "rival-probe"),
                 ("set-repo", self.write_set_repo, RELATIVE_PATH, "set-repo-probe"))
        for command, write, value, slug in cases:
            with self.subTest(command=command):
                if command != "new":
                    self.seed("shared", slug)
                self.assert_accepted(write(value, "--force", slug=slug))
                self.assertEqual(self.repo_lines(self.entry_path("shared", slug)), [f"Repo: {value}"])


class LocalAndNameTests(RepoPathCase):
    def test_new_local_accepts_a_path(self) -> None:
        cases = (("new", POSIX_PATH), ("rival", POSIX_PATH), ("set-repo", WINDOWS_PATH))
        for command, value in cases:
            with self.subTest(command=command):
                slug = "local-" + command
                path = self.entry_path("local", slug)
                if command == "new":
                    result = self.write_new(value, kind="local", slug=slug)
                else:
                    self.seed("local", slug)
                    write = self.write_rival if command == "rival" else self.write_set_repo
                    result = write(value, slug=slug)
                self.assert_accepted(result)
                self.assertEqual(self.repo_lines(path), [f"Repo: {value}"])

    def test_set_repo_replaces_a_hand_written_spaced_value_in_place(self) -> None:
        path = self.seed_with_repo_line("shared", f"Repo: {SPACED_PATH}")
        self.assert_accepted(self.write_set_repo("widgets"))
        self.assertEqual(self.repo_lines(path), ["Repo: widgets"])

    def test_new_shared_accepts_a_name(self) -> None:
        cases = (("new", "widgets"), ("rival", "acme/widgets"), ("set-repo", "widgets"))
        for command, value in cases:
            with self.subTest(command=command):
                slug = "named-" + command
                path = self.entry_path("shared", slug)
                if command == "new":
                    result = self.write_new(value, slug=slug)
                else:
                    self.seed("shared", slug)
                    write = self.write_rival if command == "rival" else self.write_set_repo
                    result = write(value, slug=slug)
                self.assert_accepted(result)
                self.assertEqual(self.repo_lines(path), [f"Repo: {value}"])


class InferredRepoTests(RepoPathCase):
    def test_new_infers_the_repo_name_from_an_https_origin(self) -> None:
        cwd = self.checkout("app", "https://example.invalid/acme/widgets.git")
        for command in ("new", "rival"):
            with self.subTest(command=command):
                if command == "new":
                    result = self.run_ledger_in(
                        cwd, "new", "inferred", "--shared", "--q", QUESTION, "--claim", "The sky is blue.",
                        "--because", "Look up.", "--evidence", "true", "--as", "author-a",
                        "--anyway", "--ref", "feature/x")
                    path = self.entry_path("shared", "inferred")
                else:
                    path = self.seed("shared")
                    result = self.write_rival(None, "--ref", "feature/x", cwd=cwd)
                self.assert_accepted(result)
                self.assertEqual(self.repo_lines(path), ["Repo: widgets"])

    def test_a_backslash_origin_is_inferred_as_a_path_and_lint_reports_it(self) -> None:
        cwd = self.checkout("app", WINDOWS_PATH)
        result = self.run_ledger_in(
            cwd, "new", "inferred", "--shared", "--q", QUESTION, "--claim", "The sky is blue.",
            "--because", "Look up.", "--evidence", "true", "--as", "author-a",
            "--anyway", "--ref", "feature/x")
        self.assert_accepted(result)
        text = self.entry_path("shared", "inferred").read_text(encoding="utf-8")
        self.assertIn(f"Repo: {WINDOWS_PATH}", text.splitlines())
        report = self.lint("--only", "shared")
        self.assertEqual(report.returncode, 1, report.stdout)
        self.assert_repo_paths(report, [lint_prefix("inferred", "a1", WINDOWS_PATH)])


class LintRepoPathTests(RepoPathCase):

    def test_shared_lint_reports_each_answer_that_names_a_path(self) -> None:
        cases = (("posix", f"Repo: {POSIX_PATH}", True, None, [POSIX_PATH]),
                 ("no-evidence", f"Repo: {POSIX_PATH}", False, None, [POSIX_PATH]),
                 ("leading-space", f"Repo:  {POSIX_PATH}", True, None, [POSIX_PATH]),
                 ("spaced", f"Repo: {SPACED_PATH}", True, None, [SPACED_PATH]),
                 ("two-answers", f"Repo: {POSIX_PATH}", True, WINDOWS_PATH, [POSIX_PATH, WINDOWS_PATH]),
                 ("owner-name", "Repo: acme/widgets", True, None, []),
                 ("bare-name", "Repo: widgets", True, None, []),
                 ("unscoped", None, True, None, []))
        for case, repo_line, evidence, rival, values in cases:
            with self.subTest(case=case):
                if repo_line is None:
                    path = self.seed("shared")
                else:
                    seed = self.seed_with_repo_line if evidence else self.seed_without_evidence
                    path = seed("shared", repo_line)
                if rival is not None:
                    self.assert_accepted(self.write_rival(rival, "--force"))
                result = self.lint("--only", "shared")
                self.assertEqual(result.returncode, int(bool(values)), result.stdout + result.stderr)
                self.assert_repo_paths(result, [lint_prefix("probe", f"a{index}", value)
                                               for index, value in enumerate(values, 1)])
                if case == "posix":
                    self.assertIn("1 problem(s)", result.stdout)
                path.unlink()

    def test_unscoped_lint_reports_only_the_shared_side(self) -> None:
        self.seed_with_repo_line("shared", f"Repo: {POSIX_PATH}", "up")
        self.seed_with_repo_line("local", f"Repo: {WINDOWS_PATH}", "down")
        cases = (("both", (), [lint_prefix("up", "a1", POSIX_PATH)], 1),
                 ("local-only", ("--only", "local"), [], 0))
        for case, args, expected, code in cases:
            with self.subTest(case=case):
                result = self.lint(*args)
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                self.assert_repo_paths(result, expected)

    def test_lint_fix_leaves_the_repo_line_byte_identical(self) -> None:
        for kind in ("shared", "local"):
            with self.subTest(kind=kind):
                path = self.seed_with_repo_line(kind, f"Repo: {POSIX_PATH}", f"fix-{kind}")
                before = self.repo_lines(path)
                self.lint("--only", kind, "--fix")
                self.assertEqual(self.repo_lines(path), before)
                self.assertEqual(before, [f"Repo: {POSIX_PATH}"])


if __name__ == "__main__":
    unittest.main()
