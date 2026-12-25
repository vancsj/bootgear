"""CLI-level tests for the round-0 scoping phase in `session.py`.

Drives the public Gear `engine task` route against a scratch ledger, the same
contract `debate/SKILL.md` and `execute` actually use, rather than
importing session.py's internals directly.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from gear_commands import TASK as TASK_COMMAND
from settlement_fixture import valid_settlement

PLUGIN_DIR = Path(__file__).resolve().parents[1]

MACHINE = """\
name: smoke
nodes:
  clarify:
    next: [succeeded]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""

SETTLEMENT = valid_settlement(MACHINE)


class Round0Test(unittest.TestCase):
    def setUp(self):
        self.session_dir = Path(tempfile.mkdtemp(prefix="engine-round0-test-"))
        self.addCleanup(shutil.rmtree, self.session_dir, ignore_errors=True)
        settlement_file = self.session_dir / "settlement.txt"
        settlement_file.write_text(SETTLEMENT)
        self.run_id = "test-run"
        self._task("session", "init", self.run_id,
                   "--settlement-file", str(settlement_file))
        self._task("session", "next-question-id", self.run_id)

    def _task(self, *args, expect_success=True):
        result = subprocess.run(
            [*TASK_COMMAND, *args, "--dir", str(self.session_dir)],
            capture_output=True, text=True, check=False,
            env={**os.environ, "BOOTGEAR_OUTPUT": "prose"},
        )
        if expect_success:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def _record(self, mode, summary, question="q1", expect_success=True):
        return self._task("session", "record-decision", self.run_id,
                           "--mode", mode, "--question", question,
                           "--summary", summary, expect_success=expect_success)

    def test_round_entry_order_refusals(self):
        cases = (
            ("debate", "round 1, party 'main agent': premature substance", False,
             ("q1", "first entry", "round 0")),
            ("scope-settled", "scope_settled: premature close", False,
             ("q1", "round-0", "scope-settled")),
            ("debate", "round 1, party 'main agent': jumping ahead", True,
             ("q1", "round 1", "scope-settled")),
        )
        for mode, summary, record_scope, identifiers in cases:
            with self.subTest(mode=mode, record_scope=record_scope):
                if record_scope:
                    self._record("debate", "round 0, party 'main agent': stance")
                result = self._record(mode, summary, expect_success=False)
                self.assertEqual(result.returncode, 1, result.stderr)
                for identifier in identifiers:
                    self.assertIn(identifier, result.stderr)



    def test_full_round0_then_round1_succeeds(self):
        self._record("debate", "round 0, party 'main agent': stance")
        self._record("scope-settled",
                      "scope_settled: topic X, scope Y, principles Z, cutoff W")
        self._record("debate", "round 1, party 'main agent': real position")

        result = self._task("session", "read", self.run_id, "--question", "q1")
        self.assertIn("round 0, party 'main agent'", result.stdout)
        self.assertIn("scope_settled:", result.stdout)
        self.assertIn("round 1, party 'main agent'", result.stdout)

    def test_scope_settled_does_not_close_the_question(self):
        self._record("debate", "round 0, party 'main agent': stance")
        self._record("scope-settled",
                      "scope_settled: topic X, scope Y, principles Z, cutoff W")

        result = self._task("session", "close", self.run_id, "succeeded",
                             expect_success=False)
        self.assertIn("q1", result.stderr)
        self.assertEqual(result.returncode, 1, result.stderr)


if __name__ == "__main__":
    unittest.main()
