"""CLI-level tests for the `started:` field in `## state`.

Drives the public Gear `engine task` route against a scratch ledger, the same
contract other tests in this suite use. Covers `cmd_transition` preserving
the `started:` header line in `## state`: rebuilding the section
positionally would fold it into the transition log and reorder it on the
first transition.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from gear_commands import TASK as TASK_COMMAND
from settlement_fixture import record_readings, valid_settlement

PLUGIN_DIR = Path(__file__).resolve().parents[1]

MACHINE = """\
name: smoke
nodes:
  clarify:
    next: [impl]
  impl:
    next: [succeeded]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""

SETTLEMENT = valid_settlement(MACHINE)

_STARTED_RE = re.compile(r"(?m)^started: (\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s*$")


class StateStartedTest(unittest.TestCase):
    def setUp(self):
        self.session_dir = Path(tempfile.mkdtemp(prefix="engine-state-started-test-"))
        self.addCleanup(shutil.rmtree, self.session_dir, ignore_errors=True)
        settlement_file = self.session_dir / "settlement.txt"
        settlement_file.write_text(SETTLEMENT)
        self.run_id = "test-run"
        self._task("session", "init", self.run_id,
                   "--settlement-file", str(settlement_file))

    def _task(self, *args, expect_success=True):
        result = subprocess.run(
            [*TASK_COMMAND, *args, "--dir", str(self.session_dir)],
            capture_output=True, text=True, check=False,
            env={**os.environ, "BOOTGEAR_OUTPUT": "prose"},
        )
        if expect_success:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def _state_section(self):
        return self._task("session", "read", self.run_id,
                           "--section", "state").stdout

    def test_started_survives_two_transitions_and_log_order_is_preserved(self):
        record_readings(self.session_dir, self.run_id)
        initial = self._state_section()
        self.assertRegex(initial, r'(?m)^current: clarify\s*$')
        match = _STARTED_RE.search(initial)
        self.assertIsNotNone(match)
        assert match is not None
        before = match.group(1)
        expected_log = []
        for source, destination, reason in (
            ('clarify', 'impl', 'first'),
            ('impl', 'succeeded', 'second'),
        ):
            with self.subTest(destination=destination):
                self._task('state', 'transition', self.run_id, '--to', destination, '--reason', reason)
                state = self._state_section()
                lines = state.splitlines()
                self.assertEqual(lines[0], f'current: {destination}')
                match = _STARTED_RE.search(state)
                self.assertIsNotNone(match)
                assert match is not None
                self.assertEqual(match.group(1), before)
                expected_log.append(f'{source} -> {destination} ({reason})')
                log = [line for line in lines if line.startswith('- ')]
                self.assertEqual(len(log), len(expected_log))
                for actual, expected in zip(log, expected_log):
                    self.assertIn(expected, actual)
                    self.assertNotIn('started:', actual)


if __name__ == "__main__":
    unittest.main()
