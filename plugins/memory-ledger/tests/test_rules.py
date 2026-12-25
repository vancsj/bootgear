from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest

from rules_test_support import (
    CACHE_FILE,
    DIRECT_COMMAND,
    GEAR,
    GEAR_COMMAND,
    LEDGER,
    RULES_FILE,
    TempLedgerCase,
    _default_text,
    _git,
    clikit,
)


class RulesCommandTests(TempLedgerCase):
    # -- rules ---------------------------------------------------------------

    def test_rules_prints_the_seeded_text_of_both_ledgers(self) -> None:
        self.ok("rules", "--init")
        cases = (("seeded", None), ("edited", "Only these things belong here.\n"))
        for case, edited in cases:
            with self.subTest(case=case):
                if edited:
                    self.rules_file("shared").write_text(edited, encoding="utf-8")
                out = self.ok("rules")
                for kind in ("shared", "local"):
                    self.assertRegex(out, rf"(?m)^RULES\s+{kind}\s+{re.escape(str(self.rules_file(kind)))}\s*$")
                    expected = edited if edited and kind == "shared" else _default_text(kind)
                    self.assertIn(expected.strip(), out)

    def test_rules_names_the_missing_file_and_the_command_that_seeds_it(self) -> None:
        out = self.ok("rules")
        for kind in ("shared", "local"):
            line = next(line for line in out.splitlines() if str(self.rules_file(kind)) in line)
            self.assertIn("missing", line)
            self.assertIn(f"{DIRECT_COMMAND} rules --init --only {kind}", line)
        self.assertFalse(self.rules_file("shared").exists())
        self.assertFalse(self.rules_file("local").exists())

    def test_rules_only_narrows_the_listing(self) -> None:
        out = self.ok("rules", "--only", "local")
        self.assertIn("local", out)
        self.assertNotIn(str(self.shared), out)

    # -- rules --init ----------------------------------------------------------

    def test_init_writes_the_default_into_an_empty_ledger(self) -> None:
        out = self.ok("rules", "--init")
        for kind in ("shared", "local"):
            self.assertEqual(self.rules_file(kind).read_text(encoding="utf-8"), _default_text(kind))
            self.assertRegex(out, rf"(?m)^RULES\s+{kind}\s+seeded {re.escape(str(self.rules_file(kind)))}\s*$")
        self.assertEqual(out.splitlines()[-1], f"next: {DIRECT_COMMAND} save")

    def test_init_never_overwrites_a_team_edited_file(self) -> None:
        self.ok("rules", "--init")
        for case, edited in (("unchanged", None), ("edited", "Team wording.\n")):
            with self.subTest(case=case):
                if edited:
                    self.rules_file("shared").write_text(edited, encoding="utf-8")
                before = {kind: self.rules_file(kind).read_bytes() for kind in ("shared", "local")}
                out = self.ok("rules", "--init")
                for kind in ("shared", "local"):
                    self.assertRegex(out, rf"(?m)^RULES\s+{kind}\s+kept {re.escape(str(self.rules_file(kind)))}\s*$")
                    self.assertEqual(self.rules_file(kind).read_bytes(), before[kind])
                self.assertNotIn("seeded", out)

    def test_init_only_limits_which_ledger_is_seeded(self) -> None:
        out = self.ok("rules", "--init", "--only", "local")
        self.assertTrue(self.rules_file("local").is_file())
        self.assertFalse(self.rules_file("shared").exists())
        self.assertNotIn(str(self.shared), out)

        out = self.ok("rules", "--init", "--only", "shared")
        self.assertTrue(self.rules_file("shared").is_file())
        self.assertRegex(out, r"(?m)^RULES\s+shared\s+seeded ")
        self.assertNotRegex(out, r"(?m)^RULES\s+local\b")

    # -- save ------------------------------------------------------------------

    def test_save_commits_the_rule_file_with_the_entries(self) -> None:
        self.assertEqual(self.new_entry("shared").returncode, 0)
        self.ok("rules", "--init", "--only", "shared")
        self.assertTrue((self.shared / CACHE_FILE).is_file(), "the cache must exist for this check")
        for case, edited in (("seeded", None), ("edited", "Edited rules.\n")):
            with self.subTest(case=case):
                if edited:
                    self.rules_file("shared").write_text(edited, encoding="utf-8")
                self.ok("save", "--only", "shared")
                tracked = _git(self.shared, "ls-tree", "-r", "--name-only", "HEAD").split()
                self.assertIn(RULES_FILE, tracked)
                self.assertIn("tech/seeded.md", tracked)
                self.assertNotIn(CACHE_FILE, tracked)
                self.assertEqual(_git(self.shared, "show", f"HEAD:{RULES_FILE}"), edited or _default_text("shared"))
                self.assertEqual(_git(self.shared, "status", "--porcelain", "--", RULES_FILE).strip(), "")

    def test_save_commits_a_rule_file_in_a_ledger_without_entries(self) -> None:
        self.ok("rules", "--init", "--only", "local")
        out = self.ok("save", "--only", "local")
        self.assertNotIn("holds no entries yet", out)
        self.assertIn(RULES_FILE, _git(self.local, "ls-tree", "-r", "--name-only", "HEAD").split())


    # -- doctor ----------------------------------------------------------------

    def test_doctor_warns_about_a_missing_rule_file_and_stays_configured(self) -> None:
        for case, seeded, status in (("missing", False, "warn"), ("seeded", True, "ok")):
            with self.subTest(case=case):
                if seeded:
                    self.ok("rules", "--init")
                data = json.loads(self.ok("doctor", "--json"))
                self.assertEqual(data["status"], "configured")
                out = self.ok("doctor", "--prose")
                for kind in ("shared", "local"):
                    warnings = [w for w in data["warnings"] if w.startswith(f"{kind} rules")]
                    self.assertEqual(len(warnings), 0 if seeded else 1, data["warnings"])
                    if not seeded:
                        self.assertIn(f"{self.rules_file(kind)} missing", warnings[0])
                        self.assertIn(f"{DIRECT_COMMAND} rules --init --only {kind}", warnings[0])
                    rows = [line for line in out.splitlines() if f"{kind} rules" in line]
                    self.assertEqual(len(rows), 1, out)
                    self.assertIn(status, rows[0].split())
                    self.assertIn(str(self.rules_file(kind)), rows[0])
                self.assertFalse(any(f.startswith(("shared rules", "local rules")) for f in data["failures"]))


    # -- resolve ---------------------------------------------------------------


    # -- new -------------------------------------------------------------------


    # -- shipped defaults ------------------------------------------------------

    def test_defaults_are_project_free(self) -> None:
        forbidden = {
            "a home path": re.compile(r"/Users/|~/"),
            "a script file name": re.compile(r"\.(sh|py)\b"),
            "a URL": re.compile(r"http"),
            "a hash-like token": re.compile(r"[0-9a-f]{7,}"),
        }
        for kind in ("shared", "local"):
            text = _default_text(kind)
            self.assertTrue(text.strip(), f"{kind}.txt is empty")
            for label, pattern in forbidden.items():
                match = pattern.search(text)
                self.assertIsNone(match, f"{kind}.txt contains {label}: {match and match.group(0)!r}")


class WrapperAndJsonTests(TempLedgerCase):
    """`rules` run through Gear and keep `next` runnable in prose and JSON."""

    def run_wrapper(self, *args: str, mode: str = "prose") -> subprocess.CompletedProcess[str]:
        env = {**self.env(), clikit.ENV_MODE: mode}
        return subprocess.run([str(GEAR), "--host", "codex", "memory-ledger", "ledger", *args],
                              cwd=self.temp, env=env,
                              capture_output=True, text=True, check=False)

    def test_only_keeps_the_scope_on_the_next_lines(self) -> None:
        for kind in ("shared", "local"):
            for mode in ("prose", "json"):
                with self.subTest(kind=kind, mode=mode):
                    self.setUp()
                    for runner, prog in ((self.run_direct, DIRECT_COMMAND),
                                         (self.run_wrapper, GEAR_COMMAND)):
                        self.setUp()
                        read = runner("rules", "--only", kind, mode=mode)
                        self.assertEqual(read.returncode, 0, read.stderr)
                        self.assertEqual(self.next_of(read, mode),
                                         f"{prog} rules --init --only {kind}")
                        init = runner("rules", "--init", "--only", kind, mode=mode)
                        self.assertEqual(init.returncode, 0, init.stderr)
                        self.assertEqual(self.next_of(init, mode), f"{prog} save --only {kind}")

    def test_both_ledgers_keep_the_unscoped_next_lines(self) -> None:
        for mode in ("prose", "json"):
            with self.subTest(mode=mode):
                self.setUp()
                read = self.run_wrapper("rules", mode=mode)
                self.assertEqual(self.next_of(read, mode), f"{GEAR_COMMAND} rules --init")
                init = self.run_wrapper("rules", "--init", mode=mode)
                self.assertEqual(self.next_of(init, mode), f"{GEAR_COMMAND} save")

    def run_direct(self, *args: str, mode: str = "prose") -> subprocess.CompletedProcess[str]:
        env = {**self.env(), clikit.ENV_MODE: mode}
        return subprocess.run([sys.executable, str(LEDGER), *args], cwd=self.temp, env=env,
                              capture_output=True, text=True, check=False)

    @staticmethod
    def next_of(result: subprocess.CompletedProcess[str], mode: str) -> str:
        if mode == "json":
            return json.loads(result.stdout)["next"]
        last = result.stdout.splitlines()[-1]
        assert last.startswith("next: "), result.stdout
        return last[len("next: "):]

    def test_json_missing_file_carries_a_next_key(self) -> None:
        result = self.run_wrapper("rules", mode="json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["next"], f"{GEAR_COMMAND} rules --init")
        self.assertFalse(any(line.startswith("next:") for line in data["lines"]))


if __name__ == "__main__":
    unittest.main()
