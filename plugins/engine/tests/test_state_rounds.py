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
from settlement_fixture import record_readings, valid_settlement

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

    def test_at_limit_inverts_exit_zero_and_one(self):
        self.assertEqual(self._drive("--at-limit"), [1, 1, 0, 0])

    def test_count_restarts_after_a_new_entry_into_the_entry_node(self):
        self.assertEqual(self._drive(), [0, 0, 1, 1])
        record_readings(self.session_dir, self.run_id)
        self._move('impl')
        self.assertEqual(self._check_unchanged().returncode, 0)
        for expected in (1, 2):
            self._move('spec-review')
            for case, entry, count in (
                ('since-entry', ('--entry-node', 'impl'), expected),
                ('since-start', (), expected + 3),
            ):
                with self.subTest(case=case, count=count):
                    before = self.ledger.read_bytes()
                    result = self._rounds('--node', 'spec-review', '--limit', '2', *entry)
                    self.assertEqual(result.returncode, int(count >= 2), result.stderr)
                    self.assertIn(f'round {count}', result.stdout)
                    self.assertIn('at the limit' if count >= 2 else 'below the limit', result.stdout)
                    self.assertIn('next: ', result.stdout)
                    self.assertEqual(self.ledger.read_bytes(), before)

    def test_json_output_names_the_round_and_result(self):
        self._move("spec-review")
        result = self._check_unchanged("--json")
        data = json.loads(result.stdout)
        self.assertEqual(result.returncode, 0)
        self.assertEqual((data["round"], data["limit"], data["at_limit"]), (1, 2, False))
        self.assertTrue(data["next"])

    def test_bad_input_exits_two_with_grouped_problems_and_no_ledger_change(self):
        for case, node, limit, entry, run, words in (
            ('zero-limit', 'spec-review', '0', 'impl', True, ('--limit',)),
            ('same-node', 'impl', '2', 'impl', True, ('--entry-node',)),
            ('grouped', 'nowhere', '0', 'gone', True, ('--limit', 'nowhere', 'gone')),
            ('missing-ledger', 'spec-review', '2', 'impl', False, ('no ledger',)),
        ):
            with self.subTest(case=case):
                before = self.ledger.read_bytes()
                result = self._rounds('--node', node, '--limit', limit, '--entry-node', entry,
                                       run_id=run, env={SESSION_VARIABLE: 'no-such-run'})
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                for word in words:
                    self.assertIn(word, result.stderr)
                self.assertEqual(self.ledger.read_bytes(), before)

    def test_run_id_comes_from_the_host_session_variable(self):
        self._move("spec-review")
        result = self._rounds("--node", "spec-review", "--limit", "2",
                              "--entry-node", "impl", run_id=False,
                              env={SESSION_VARIABLE: self.run_id})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("round 1", result.stdout)


if __name__ == "__main__":
    unittest.main()
