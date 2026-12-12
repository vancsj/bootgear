"""CLI-level tests for the read-only `task state rounds` command.

Drives the host `task` wrapper against scratch ledgers. A scratch machine
moves the run in and out of the counted node, so each count is real.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from gear_commands import HOST
from gear_commands import TASK as TASK_COMMAND
from settlement_fixture import valid_settlement

MACHINE = """\
name: rounds
nodes:
  clarify:
    next: [spec-review, impl]
  spec-review:
    next: [spec-review, impl]
  impl:
    next: [spec-review, succeeded]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""
SESSION_VARIABLE = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_SESSION_ID", "pi": "PI_SESSION_ID"}[HOST]


class RoundsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="engine-rounds-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.session_dir = self.tmp / "session"
        self.session_dir.mkdir()
        self.run_id = "rounds-run"
        self.ledger = self.session_dir / f"{self.run_id}.md"
        self.env = {**os.environ, "BOOTGEAR_OUTPUT": "prose"}
        for key in ("BOOTGEAR_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID"):
            self.env.pop(key, None)
        settlement = self.tmp / "settlement.txt"
        settlement.write_text(valid_settlement(MACHINE))
        result = self._task("session", "init", self.run_id, "--settlement-file", str(settlement))
        self.assertEqual(result.returncode, 0, result.stderr)

    def _task(self, *args, env=None):
        return subprocess.run([*TASK_COMMAND, *args, "--dir", str(self.session_dir)],
                              capture_output=True, text=True, check=False,
                              env={**self.env, **(env or {})})

    def _move(self, dest):
        result = self._task("state", "transition", self.run_id, "--to", dest,
                            "--reason", f"to {dest}")
        self.assertEqual(result.returncode, 0, result.stderr)

    def _rounds(self, *extra, run_id=True, env=None):
        args = ["state", "rounds", *([self.run_id] if run_id else []), *extra]
        return self._task(*args, env=env)

    def _check(self, *extra):
        return self._rounds("--node", "spec-review", "--limit", "2",
                            "--entry-node", "impl", *extra)

    def _check_unchanged(self, *extra):
        before = self.ledger.read_bytes()
        result = self._check(*extra)
        self.assertEqual(self.ledger.read_bytes(), before)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def _drive(self, *extra):
        """Exit codes at counts 0, 1, 2 and 3."""
        codes = [self._check_unchanged(*extra).returncode]
        for _ in range(3):
            self._move("spec-review")
            codes.append(self._check_unchanged(*extra).returncode)
        return codes

    def test_exit_codes_follow_the_count(self):
        self.assertEqual(self._drive(), [0, 0, 1, 1])

    def test_at_limit_inverts_exit_zero_and_one(self):
        self.assertEqual(self._drive("--at-limit"), [1, 1, 0, 0])

    def test_count_restarts_after_a_new_entry_into_the_entry_node(self):
        self.assertEqual(self._drive(), [0, 0, 1, 1])
        self._move("impl")
        self.assertEqual(self._check_unchanged().returncode, 0)
        self._move("spec-review")
        result = self._check_unchanged()
        self.assertEqual(result.returncode, 0)
        self.assertIn("round 1", result.stdout)
        self._move("spec-review")
        self.assertEqual(self._check_unchanged().returncode, 1)

    def test_without_an_entry_node_the_count_starts_at_the_run_start(self):
        self._move("spec-review")
        self._move("impl")
        self._move("spec-review")
        result = self._rounds("--node", "spec-review", "--limit", "2")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("round 2", result.stdout)

    def test_output_ends_with_round_result_and_next_step(self):
        self._move("spec-review")
        self._move("spec-review")
        result = self._check_unchanged()
        lines = result.stdout.rstrip("\n").split("\n")
        self.assertIn("round 2", lines[-3])
        self.assertIn("at the limit", lines[-2])
        self.assertTrue(lines[-1].startswith("next: "), lines[-1])
        self._move("impl")
        self._move("spec-review")
        result = self._check_unchanged()
        lines = result.stdout.rstrip("\n").split("\n")
        self.assertIn("round 1", lines[-3])
        self.assertIn("below the limit", lines[-2])
        self.assertTrue(lines[-1].startswith("next: "), lines[-1])

    def test_json_output_names_the_round_and_result(self):
        self._move("spec-review")
        result = self._check_unchanged("--json")
        data = json.loads(result.stdout)
        self.assertEqual(result.returncode, 0)
        self.assertEqual((data["round"], data["limit"], data["at_limit"]), (1, 2, False))
        self.assertTrue(data["next"])

    def test_bad_input_exits_two_with_grouped_problems_and_no_ledger_change(self):
        cases = {
            ("--node", "spec-review", "--limit", "0", "--entry-node", "impl"):
                ["--limit"],
            ("--node", "spec-review", "--limit", "two", "--entry-node", "impl"):
                ["--limit"],
            ("--node", "nowhere", "--limit", "2", "--entry-node", "impl"):
                ["--node", "nowhere"],
            ("--node", "spec-review", "--limit", "2", "--entry-node", "nowhere"):
                ["--entry-node", "nowhere"],
            ("--node", "impl", "--limit", "2", "--entry-node", "impl"):
                ["--entry-node"],
        }
        for extra, words in cases.items():
            for flag in ((), ("--at-limit",)):
                with self.subTest(extra=extra, flag=flag):
                    before = self.ledger.read_bytes()
                    result = self._rounds(*extra, *flag)
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertIn("1 problem(s)", result.stderr)
                    for word in words:
                        self.assertIn(word, result.stderr)
                    self.assertEqual(self.ledger.read_bytes(), before)

    def test_every_bad_input_is_listed_in_one_run(self):
        before = self.ledger.read_bytes()
        result = self._rounds("--node", "nowhere", "--limit", "0", "--entry-node", "gone")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("3 problem(s)", result.stderr)
        for word in ("--limit", "nowhere", "gone"):
            self.assertIn(word, result.stderr)
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_missing_ledger_exits_two(self):
        result = self._rounds("--node", "spec-review", "--limit", "2",
                              "--entry-node", "impl", run_id=False,
                              env={SESSION_VARIABLE: "no-such-run"})
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("no ledger", result.stderr)

    def test_run_id_comes_from_the_host_session_variable(self):
        self._move("spec-review")
        result = self._rounds("--node", "spec-review", "--limit", "2",
                              "--entry-node", "impl", run_id=False,
                              env={SESSION_VARIABLE: self.run_id})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("round 1", result.stdout)

    def test_help_shows_an_example(self):
        result = subprocess.run([*TASK_COMMAND, "state", "rounds", "--help"],
                                capture_output=True, text=True, check=False, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("example:", result.stdout.lower())
        self.assertIn("--at-limit", result.stdout)


if __name__ == "__main__":
    unittest.main()
