"""`cleanup`: scope, two-verdict removal, kept entries, folders, restore and ledger setups.

Commands use isolated temporary ledger roots.
"""
from __future__ import annotations

import datetime
import shlex
import subprocess
import unittest
from pathlib import Path

from rules_test_support import RULES_DIR, RULES_FILE, TempLedgerCase, _git_repo

TODAY = datetime.datetime.now(datetime.UTC).date().isoformat()


class CleanupCase(TempLedgerCase):
    def setUp(self) -> None:
        super().setUp()
        self.deputy = self.temp / "deputy"
        self.extra_env: dict[str, str] = {}

    def env(self) -> dict[str, str]:
        return {**super().env(), "LEDGER_DEPUTY_ROOT": str(self.deputy),
                "TMPDIR": str(self.temp), **self.extra_env}

    def git(self, root: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(root), *args], env=self.env(),
                              capture_output=True, text=True, check=True).stdout

    def repo(self, root: Path) -> Path:
        _git_repo(root)
        return root

    def entry(self, root: Path, slug: str, note: str = "look.", asserted: bool = False) -> Path:
        path = root / f"{slug}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        state = "asserted" if asserted else f"checked {TODAY}"
        path.write_text(f"# {slug}\nQ: What is {slug}?\n\n"
                        f"## a1 · The claim of {slug}.    conf 0.30 · {state}\n"
                        f"Because: {note}\nRef: topic\nRepo: widgets\nEvidence: test -d .\n",
                        encoding="utf-8")
        return path

    def commit(self, root: Path) -> None:
        self.git(root, "add", "-A", ".")
        self.git(root, "commit", "-q", "--allow-empty", "-m", "seed")

    def seed(self, root: Path, *slugs: str) -> None:
        for slug in slugs:
            self.entry(root, slug)
        self.commit(root)

    def head(self, root: Path) -> str:
        return self.git(root, "rev-parse", "HEAD").strip()

    def tags(self, root: Path, prefix: str) -> list[str]:
        return self.git(root, "tag", "-l", f"{prefix}/*").split()

    def start(self, *args: str) -> str:
        return self.ok("cleanup", "start", *args)

    def review_file(self, out: str) -> Path:
        line = next(line for line in out.splitlines() if line.startswith("REVIEW "))
        return Path(line.split()[1])

    def in_scope(self, out: str) -> list[str]:
        """`<ledger> <slug>` for every entry in the review file."""
        return [line[3:] for line in self.review_file(out).read_text(encoding="utf-8").splitlines()
                if line.startswith("## ")]

    def plan(self, *rows: str | tuple[str, ...]) -> str:
        """A plan file. A bare slug is one row with two `remove` verdicts in group `stale`."""
        lines = [("stale", row, "remove", "remove") if isinstance(row, str) else row for row in rows]
        path = self.temp / "plan.tsv"
        path.write_text("".join("\t".join(line) + "\n" for line in lines), encoding="utf-8")
        return str(path)

    def remove(self, *rows: str | tuple[str, ...]) -> str:
        return self.ok("cleanup", "remove", "--plan", self.plan(*rows))


class ScopeTests(CleanupCase):
    def test_first_run_takes_every_entry_but_the_folder_charters(self) -> None:
        self.seed(self.local, "tech/_about", "tech/one", "tech/two")
        self.seed(self.shared, "tech/team")
        result = self.run_ledger("cleanup", "start", real=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        out = result.stdout
        self.assertEqual(sorted(self.in_scope(out)),
                         ["local tech/one", "local tech/two", "shared tech/team"])
        self.assertRegex(out, r"(?m)^SCOPE +local +2 of 2 entries, no finished cleanup")
        self.assertEqual(len(self.tags(self.local, "cleanup-start")), 1)
        self.assertEqual(len(self.tags(self.shared, "cleanup-start")), 1)
        self.assertTrue(out.splitlines()[-1].startswith("next: "), out)
        self.assertIn("cleanup remove --plan", out.splitlines()[-1])

    def test_review_file_holds_the_question_claim_and_source_lines(self) -> None:
        self.entry(self.local, "tech/one")
        self.entry(self.local, "tech/pinned", asserted=True)
        self.commit(self.local)
        text = self.review_file(self.start()).read_text(encoding="utf-8")
        for line in ("## local tech/one", "Q: What is tech/one?", "a1: The claim of tech/one.",
                     "Ref: topic", "Repo: widgets", "Evidence: test -d .",
                     "a1 (asserted): The claim of tech/pinned."):
            self.assertIn(line, text.splitlines())

    def test_start_writes_nothing_into_the_ledger(self) -> None:
        self.seed(self.local, "tech/one")
        before = self.head(self.local)
        self.start()
        self.assertEqual(self.head(self.local), before)
        self.assertEqual(self.git(self.local, "status", "--porcelain"), "")

    def test_later_run_takes_added_and_changed_entries(self) -> None:
        self.seed(self.local, "tech/same", "tech/changed")
        self.start()
        self.ok("cleanup", "finish")
        self.assertEqual(self.in_scope(self.start()), [])
        self.entry(self.local, "tech/changed", note="look again.")
        self.commit(self.local)
        self.entry(self.local, "tech/added")
        cases = (("incremental", (), ["local tech/added", "local tech/changed"]),
                 ("all", ("--all",), ["local tech/added", "local tech/changed", "local tech/same"]))
        for case, flags, expected in cases:
            with self.subTest(case=case):
                out = self.start(*flags)
                self.assertEqual(sorted(self.in_scope(out)), expected)
                if not flags:
                    self.assertRegex(out, r"(?m)^SCOPE +local +2 of 3 entries, since the last finished cleanup")

    def test_run_with_no_finish_does_not_move_the_marker(self) -> None:
        self.seed(self.local, "tech/one")
        cases = (("never-started", False), ("interrupted", True), ("finished", False))
        for case, open_start in cases:
            with self.subTest(case=case):
                if open_start:
                    self.start()
                    self.assertEqual(self.in_scope(self.start()), ["local tech/one"])
                    self.assertEqual(self.tags(self.local, "cleanup-done"), [])
                    self.ok("cleanup", "finish")
                else:
                    for command, flags in (("finish", ()), ("remove", ("--plan", self.plan("tech/one")))):
                        before = self.head(self.local)
                        result = self.run_ledger("cleanup", command, *flags)
                        self.assertEqual(result.returncode, 1, result.stdout)
                        self.assertIn("no open cleanup", result.stderr)
                        self.assertEqual(self.head(self.local), before)
                        self.assertEqual(self.git(self.local, "status", "--porcelain"), "")

    def test_finish_marks_the_start_commit_of_every_ledger(self) -> None:
        self.seed(self.local, "tech/one")
        self.seed(self.shared, "tech/team")
        started = {root: self.head(root) for root in (self.local, self.shared)}
        self.start()
        self.entry(self.local, "tech/during")
        self.commit(self.local)
        self.ok("cleanup", "finish")
        for root, commit in started.items():
            [done] = self.tags(root, "cleanup-done")
            self.assertEqual(self.git(root, "rev-parse", f"{done}^{{commit}}").strip(), commit)
        self.assertEqual(self.in_scope(self.start()), ["local tech/during"])


class RemovalTests(CleanupCase):
    def test_each_group_is_one_commit_and_its_restore_command_works(self) -> None:
        self.seed(self.local, "tech/a", "tech/b", "tech/c", "tech/stays")
        before = self.head(self.local)
        self.start()
        out = self.remove(("stale", "tech/a", "remove", "remove"),
                          ("in-help", "tech/b", "remove", "remove"),
                          ("stale", "tech/c", "remove", "remove"))
        self.assertEqual(self.git(self.local, "rev-list", "--count", f"{before}..HEAD").strip(), "2")
        self.assertEqual(sorted(p.name for p in (self.local / "tech").glob("*.md")), ["stays.md"])
        self.assertRegex(out, r"(?m)^REMOVED +stale +2 ")
        self.assertRegex(out, r"(?m)^REMOVED +in-help +1 ")
        self.assertIn("removed 3, kept 0", out)
        self.assertIn("lint", out.splitlines()[-1])
        self.assertIn("cleanup finish", out.splitlines()[-1])
        restores = [line.split("restore: ", 1)[1] for line in out.splitlines() if "restore: " in line]
        self.assertEqual(len(restores), 2)
        for command in restores:
            subprocess.run(shlex.split(command), env=self.env(), check=True, capture_output=True)
        self.assertEqual(sorted(p.stem for p in (self.local / "tech").glob("*.md")),
                         ["a", "b", "c", "stays"])

    def test_a_commit_holds_only_the_removed_entries(self) -> None:
        self.seed(self.local, "tech/a", "tech/b")
        self.start()
        self.entry(self.local, "tech/staged")
        self.git(self.local, "add", "tech/staged.md")
        self.remove("tech/a")
        self.assertEqual(self.git(self.local, "show", "--name-only", "--format=", "HEAD").split(),
                         ["tech/a.md"])

    def assert_refused(self, *rows: str | tuple[str, ...]) -> str:
        before = self.head(self.local)
        result = self.run_ledger("cleanup", "remove", "--plan", self.plan(*rows))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(self.head(self.local), before)
        self.assertEqual(self.git(self.local, "status", "--porcelain"), "")
        return result.stderr

    def test_one_bad_line_refuses_the_whole_plan_and_names_every_problem(self) -> None:
        self.seed(self.local, "tech/_about", "tech/good", "tech/split")
        self.seed(self.shared, "tech/team")
        self.start()
        err = self.assert_refused(
            "tech/good",
            ("stale", "tech/split", "remove", "keep"),
            "tech/team",
            "tech/_about",
            ("No Good", "tech/good", "remove", "remove"),
            ("stale", "tech/good", "remove"))
        for text in ("tech/split", "tech/team", "tech/_about", "No Good", "line 6",
                     "listed twice"):
            self.assertIn(text, err)

    def test_failed_commit_restores_the_group_and_says_so(self) -> None:
        self.seed(self.local, "tech/_about", "tech/a")
        self.start()
        hook = self.local / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        before = self.head(self.local)
        result = self.run_ledger("cleanup", "remove", "--plan", self.plan("tech/a"))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("group stale restored", result.stderr)
        self.assertEqual(self.head(self.local), before)
        self.assertEqual(self.git(self.local, "status", "--porcelain"), "")

    def test_nothing_is_pushed_to_a_remote(self) -> None:
        remote = self.temp / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        self.seed(self.local, "tech/a", "tech/b")
        self.git(self.local, "remote", "add", "origin", str(remote))
        self.git(self.local, "push", "-q", "-u", "origin", "HEAD")
        pushed = self.git(remote, "rev-parse", "HEAD")
        self.start()
        self.remove("tech/a")
        self.ok("cleanup", "finish")
        self.assertEqual(self.git(remote, "rev-parse", "HEAD"), pushed)
        self.assertEqual(self.git(remote, "tag", "-l"), "")


class KeptEntryTests(CleanupCase):
    def assert_kept(self, out: str, slug: str, reason: str) -> None:
        self.assertRegex(out, rf"(?m)^KEPT +{slug} +{reason}")
        self.assertTrue((self.local / f"{slug}.md").is_file())

    def test_changed_uncommitted_and_new_entries_stay(self) -> None:
        self.seed(self.local, "tech/edited", "tech/committed", "tech/gone")
        self.entry(self.local, "tech/uncommitted")
        self.start()
        self.entry(self.local, "tech/edited", note="signed during the run.")
        self.entry(self.local, "tech/committed", note="saved during the run.")
        self.git(self.local, "add", "tech/committed.md")
        self.git(self.local, "commit", "-q", "-m", "during")
        out = self.remove("tech/edited", "tech/committed", "tech/uncommitted", "tech/gone")
        for slug in ("tech/edited", "tech/committed", "tech/uncommitted"):
            self.assert_kept(out, slug, "new or changed")
        self.assertFalse((self.local / "tech/gone.md").exists())
        self.assertIn("removed 1, kept 3", out)

    def test_linked_entry_stays_while_a_staying_entry_links_it(self) -> None:
        cases = (("wiki-link", False), ("redirect", True))
        for case, redirect in cases:
            with self.subTest(case=case):
                prefix = "tech/" + case
                target, by_team, dropped, gone = (prefix + suffix for suffix in ("-target", "-team", "-dropped", "-gone"))
                old, team = prefix + "-old", prefix + "-holder"
                self.entry(self.local, target)
                self.entry(self.local, by_team)
                self.entry(self.local, dropped)
                if redirect:
                    self.redirect(self.local, old, target)
                    self.redirect(self.local, gone, dropped)
                    self.redirect(self.shared, team, by_team)
                else:
                    self.entry(self.local, old, note=f"see [[{target}]].")
                    self.entry(self.local, gone, note=f"see [[{dropped}]].")
                    self.entry(self.shared, team, note=f"see [[{by_team}]].")
                self.commit(self.local)
                self.commit(self.shared)
                self.start()
                out = self.remove(target, by_team, gone, dropped)
                self.assert_kept(out, target, f"linked by local {old}")
                self.assert_kept(out, by_team, f"linked by shared {team}")
                self.assertIn("removed 2, kept 2", out)
                self.ok("cleanup", "finish")
        self.entry(self.local, "tech/first", note="see [[tech/second]].")
        self.entry(self.local, "tech/second")
        self.entry(self.local, "tech/holder", note="see [[tech/first]].")
        self.entry(self.local, "tech/pair-a", note="see [[tech/pair-b]].")
        self.entry(self.local, "tech/pair-b", note="see [[tech/pair-a]].")
        self.commit(self.local)
        self.start()
        out = self.remove("tech/first", "tech/second", "tech/pair-a", "tech/pair-b")
        self.assert_kept(out, "tech/first", "linked")
        self.assert_kept(out, "tech/second", "linked")
        self.assertIn("removed 2, kept 2", out)

    def redirect(self, root: Path, slug: str, target: str) -> None:
        path = root / f"{slug}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {slug}\nQ: What is {slug}?\nUSE: {target}\n", encoding="utf-8")

    def test_cited_entry_stays(self) -> None:
        self.seed(self.local, "tech/cited", "tech/cite", "tech/by-team")
        self.entry(self.local, "tech/holder", note="as in ledger:tech/cited.")
        self.commit(self.local)
        self.entry(self.shared, "tech/team", note="ledger:tech/by-team")
        self.commit(self.shared)
        self.start()
        out = self.remove("tech/cited", "tech/cite", "tech/by-team")
        for slug in ("tech/cited", "tech/by-team"):
            self.assert_kept(out, slug, "cited")
        self.assertFalse((self.local / "tech/cite.md").exists())
        self.ok("cleanup", "finish")
        self.entry(self.local, "tech/citer", note="ledger:tech/target")
        self.seed(self.local, "tech/target")
        self.start()
        out = self.remove("tech/citer", "tech/target")
        self.assert_kept(out, "tech/target", r"cited by local tech/citer \(also in the plan\)")

    def test_asserted_entry_stays(self) -> None:
        self.entry(self.local, "tech/pinned", asserted=True)
        self.commit(self.local)
        self.start()
        out = self.remove("tech/pinned")
        self.assert_kept(out, "tech/pinned", "asserted")
        self.assertIn("removed 0, kept 1", out)


class FolderTests(CleanupCase):
    def test_charter_goes_with_the_last_entry_below_the_folder(self) -> None:
        self.seed(self.local, "tech/_about", "tech/top", "tech/deep/_about", "tech/deep/leaf",
                  "ops/_about", "ops/run")
        self.start()
        self.remove("tech/top", "ops/run")
        self.assertTrue((self.local / "tech/_about.md").is_file())
        self.assertFalse((self.local / "ops").exists())
        out = self.remove("tech/deep/leaf")
        self.assertFalse((self.local / "tech").exists())
        self.assertIn("tech/deep/_about", out)
        self.entry(self.local, "tech/_about", note="start at [[tech/one]].")
        self.entry(self.local, "tech/one")
        self.commit(self.local)
        self.start()
        self.remove("tech/one")
        self.assertFalse((self.local / "tech").exists())

    def test_charter_that_changed_since_start_stays(self) -> None:
        self.seed(self.local, "tech/_about", "tech/one")
        self.start()
        self.entry(self.local, "tech/_about", note="new scope.")
        out = self.remove("tech/one")
        self.assertTrue((self.local / "tech/_about.md").is_file())
        self.assertRegex(out, r"(?m)^KEPT +tech/_about +new or changed")

    def test_entry_stays_while_a_changed_charter_links_it(self) -> None:
        cases = (("changed", "tech/_about", True), ("empty-origin", "ops/_about", False))
        for case, charter, changed in cases:
            with self.subTest(case=case):
                self.seed(self.local, "tech/one")
                if not changed:
                    self.entry(self.local, charter, note="see [[tech/one]].")
                    self.commit(self.local)
                self.start()
                if changed:
                    self.entry(self.local, charter, note="see [[tech/one]].")
                out = self.remove("tech/one")
                self.assertRegex(out, rf"(?m)^KEPT +tech/one +linked by local {charter}")
                self.ok("cleanup", "finish")
                (self.local / f"{charter}.md").unlink()


class SetupTests(CleanupCase):
    def test_only_a_local_ledger(self) -> None:
        self.extra_env = {"LEDGER_ROOT": str(self.temp / "absent")}
        self.seed(self.local, "tech/a")
        self.assertEqual(self.in_scope(self.start()), ["local tech/a"])
        self.remove("tech/a")
        self.ok("cleanup", "finish")
        self.assertFalse((self.local / "tech").exists())

    def test_only_a_shared_ledger_gets_scope_and_no_removal(self) -> None:
        self.seed(self.shared, "tech/team")
        self.seed(self.repo(self.deputy), "decisions/one")
        cases = (("shared-only", False, "tech/team", "shared tech/team"),
                 ("deputy", True, "decisions/one", "deputy decisions/one"))
        for case, local_open, slug, expected in cases:
            with self.subTest(case=case):
                self.extra_env = {} if local_open else {
                    "LEDGER_LOCAL_ROOT": str(self.temp / "absent-local"),
                    "LEDGER_DEPUTY_ROOT": str(self.temp / "absent-deputy"),
                }
                if local_open:
                    self.seed(self.local, "tech/a")
                scope = self.in_scope(self.start())
                self.assertIn(expected, scope)
                if not local_open:
                    self.assertEqual(scope, [expected])
                result = self.run_ledger("cleanup", "remove", "--plan", self.plan(slug))
                self.assertEqual(result.returncode, 1, result.stdout)
                if not local_open:
                    self.assertIn("no local ledger", result.stderr)
                root = self.deputy if local_open else self.shared
                self.assertTrue((root / f"{slug}.md").is_file())
                self.ok("cleanup", "finish")

    def test_custom_roots_from_flags_carry_into_the_next_commands(self) -> None:
        custom = self.repo(self.temp / "my ledger")
        self.seed(custom, "tech/a")
        flag = f"--local-root={custom}"
        out = self.ok(flag, "cleanup", "start")
        self.assertIn("local tech/a", self.in_scope(out))
        self.assertIn(shlex.quote(str(custom)), out.splitlines()[-1])
        self.ok(flag, "cleanup", "remove", "--plan", self.plan("tech/a"))
        self.ok(flag, "cleanup", "finish")
        self.assertFalse((custom / "tech").exists())

    def test_ledger_with_no_commit_is_skipped_with_its_save_command(self) -> None:
        self.entry(self.local, "tech/a")
        cases = (("no-commits", False, False), ("mixed", True, False), ("rules", True, True))
        for case, shared_commit, rules in cases:
            with self.subTest(case=case):
                if shared_commit and not rules:
                    self.seed(self.shared, "tech/team")
                if rules:
                    self.ok("rules", "--init")
                out = self.start()
                self.assertRegex(out, r"(?m)^SKIP +local +no commit.*save --only local --no-push")
                self.assertIn("save --only local --no-push", out.splitlines()[-1])
                if shared_commit:
                    self.assertEqual(self.in_scope(out), ["shared tech/team"])
                    self.assertIn("cleanup start", out.splitlines()[-1])
                else:
                    self.assertNotIn("REVIEW", out)

    def test_missing_rule_file_points_to_the_shipped_default(self) -> None:
        self.seed(self.local, "tech/a")
        for case, edited in (("missing", False), ("edited", True)):
            with self.subTest(case=case):
                if edited:
                    self.ok("rules", "--init")
                    (self.local / RULES_FILE).write_text("Own wording.\n", encoding="utf-8")
                    self.commit(self.local)
                    self.seed(self.shared, "tech/team")
                out = self.start()
                expected = self.local / RULES_FILE if edited else RULES_DIR / "local.txt"
                self.assertRegex(out, rf"(?m)^RULES +local +{expected}")
                if edited:
                    self.assertRegex(out, r"(?m)^WARN +local rules differ from the default")
                    self.assertNotRegex(out, r"(?m)^WARN +shared")
                else:
                    self.assertFalse((self.local / RULES_FILE).exists())


class SkillMetadataTests(unittest.TestCase):
    def test_the_model_cannot_start_the_skill(self) -> None:
        skill = RULES_DIR.parent / "skills" / "cleanup"
        self.assertIn("disable-model-invocation: true", (skill / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("allow_implicit_invocation: false",
                      (skill / "agents" / "openai.yaml").read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main()
