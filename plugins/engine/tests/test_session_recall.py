"""Tests for the aggregate session recall command."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from gear_commands import TASK as TASK_COMMAND
from settlement_fixture import valid_settlement

PLUGIN_DIR = Path(__file__).resolve().parents[1]

MACHINE = """\
name: recall
nodes:
  clarify:
    next: [succeeded]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""


class SessionRecallTest(unittest.TestCase):
    def setUp(self):
        self.session_dir = Path(tempfile.mkdtemp(prefix="engine-recall-test-"))
        self.addCleanup(shutil.rmtree, self.session_dir, ignore_errors=True)
        settlement_file = self.session_dir / "settlement.yaml"
        settlement_file.write_text(valid_settlement(MACHINE))
        self.run_id = "recall-test"
        self._task("session", "init", self.run_id,
                   "--settlement-file", str(settlement_file))

    def _task(self, *args):
        result = subprocess.run(
            [*TASK_COMMAND, *args, "--dir", str(self.session_dir)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_recall_prints_required_recovery_views(self):
        self._task("session", "record-decision", self.run_id,
                   "--mode", "solo", "--summary", "settlement confirmed")
        self._task("session", "update-todo", self.run_id, "verify state")
        self._task("session", "record-pitch", self.run_id, "recall command added")

        output = self._task("session", "recall", self.run_id)

        self.assertNotIn("state_machine:", output)
        self.assertIn("settlement confirmed", output)
        self.assertIn("- [ ] verify state", output)
        self.assertIn("clarify", output)
        self.assertIn("recall command added", output)
        self.assertIn("session read", output)

    def test_recovery_keeps_results_and_open_positions_without_prior_rounds(self):
        for question, summary in [
            ("q1", "round 0, party 'reader': prior proposal"),
            ("q1", "scope_settled: first issue"),
            ("q1", "round 1, party 'reader': prior position"),
            ("q1", "unanimous_convergence: settled result"),
            ("q2", "round 0, party 'other': abandoned scope"),
            ("q2", "round 0, party 'reader': earlier scope"),
            ("q2", "scope_settled: second issue"),
            ("q2", "round 1, party 'reader': current position"),
            ("q2", "round 2, party 'reader': UNAVAILABLE (no access)"),
            ("q2", "scope_settled: second issue"),
        ]:
            mode = "scope-settled" if summary.startswith("scope_settled") else "debate"
            self._task("session", "record-decision", self.run_id,
                       "--mode", mode, "--question", question, "--summary", summary)
        normal = self._task("session", "recall", self.run_id)
        self.assertNotIn("prior position", normal)
        self.assertNotIn("settled result", normal)
        self.assertNotIn("abandoned scope", normal)
        self.assertIn("current position", normal)
        self.assertIn("UNAVAILABLE (no access)", normal)
        self.assertIn("second issue", normal)
        self.assertNotIn("earlier scope", normal)
        recovery = self._task("session", "recall", self.run_id, "--recover")
        for value in ("settled result", "current position", "goal:", "principles:", "run tests", "independent-reviewer"):
            self.assertIn(value, recovery)
        self.assertNotIn("prior proposal", recovery)
        self.assertNotIn("state_machine:", recovery)

    def test_recall_flags_latest_amendment_per_field_after_a_decision(self):
        for summary in ("AMENDMENT goal: first -> interim", "AMENDMENT debate_round_cap: 2 -> 3",
                        "AMENDMENT goal: interim -> final", "AMENDMENT review_skill: review -> []", "recorded progress"):
            self._task("session", "record-decision", self.run_id, "--mode", "solo", "--summary", summary)
        normal = self._task("session", "recall", self.run_id)
        self.assertIn("recorded progress", normal)
        self.assertIn("AMENDMENT goal: interim -> final", normal)
        self.assertIn("AMENDMENT debate_round_cap: 2 -> 3", normal)
        self.assertNotIn("first -> interim", normal)
        recovery = self._task("session", "recall", self.run_id, "--recover")
        self.assertIn("first -> interim", recovery)
        self.assertIn("AMENDMENT review_skill: review -> []", recovery)
        self.assertIn("review_skill: review", recovery.splitlines())


if __name__ == "__main__":
    unittest.main()
