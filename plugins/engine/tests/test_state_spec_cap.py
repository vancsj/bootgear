"""Walks of the shipped ticket-to-pr machines through the spec round limit.

Drives the host `task` wrapper against scratch ledgers. The round check, the
impl gate and the intake check are the real programs, resolved through Gear.
The scratch task folder holds a requirements file with the locked headings
and one raw evidence file.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from gear_commands import HOST, SPEC_FEEDBACK
from gear_commands import TASK as TASK_COMMAND
from settlement_fixture import valid_settlement

PLUGIN_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN_DIR.parents[1]
SESSION_VARIABLE = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_SESSION_ID", "pi": "PI_SESSION_ID"}[HOST]
REQUIREMENTS = """\
# Requirements

## Goal

Ship the feature.

## Acceptance checks

- AC1 holds.

## Contracts

- C1 holds.
"""


class _Walk(unittest.TestCase):
    machine_path: Path
    validation: str

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="engine-spec-cap-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.session_dir = self.tmp / "session"
        self.session_dir.mkdir()
        self.task_folder = self.tmp / "task"
        self.task_folder.mkdir()
        self.requirements = self.task_folder / "requirements.md"
        self.requirements.write_text(REQUIREMENTS)
        self.evidence = self.tmp / "raw.txt"
        self.evidence.write_text("the code needs a second state\n")
        self.observations = self.tmp / "observations.json"
        self.observations.write_text(json.dumps(
            {"observations": [{"id": "O1", "evidence_paths": [str(self.evidence)]}]}))
        self.run_id = "walk-run"
        self.ledger = self.session_dir / f"{self.run_id}.md"
        self.env = {**os.environ, "BOOTGEAR_OUTPUT": "prose", SESSION_VARIABLE: self.run_id}
        for key in ("BOOTGEAR_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID"):
            self.env.pop(key, None)
        self.env[SESSION_VARIABLE] = self.run_id
        settlement = valid_settlement(self.machine_path.read_text())
        settlement = re.sub(r"^task_folder: .*$", f"task_folder: {json.dumps(str(self.task_folder))}",
                            settlement, count=1, flags=re.MULTILINE)
        settlement_file = self.tmp / "settlement.txt"
        settlement_file.write_text(settlement)
        result = self._task("session", "init", self.run_id, "--settlement-file", str(settlement_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        self._record_readings()

    def _record_readings(self):
        reading_file = self.tmp / "reading.json"
        reading_file.write_text(json.dumps({"request": "Ship the feature.", "reading": "Ship the feature.", "interpretations": []}))
        self.env["BOOTGEAR_COORDINATION_PARTICIPANT"] = "planning-reader"
        recorded = self._task("reading", "record", self.run_id, "--input", str(reading_file))
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        reading_file.write_text(json.dumps({"reading": "Ship the feature.", "interpretations": [], "choices": [], "overall": "equal"}))
        self.env["BOOTGEAR_COORDINATION_PARTICIPANT"] = ":host"
        compared = self._task("reading", "compare", self.run_id, "--input", str(reading_file))
        self.assertEqual(compared.returncode, 0, compared.stderr)

    def _task(self, *args):
        return subprocess.run([*TASK_COMMAND, *args, "--dir", str(self.session_dir)],
                              capture_output=True, text=True, check=False, env=self.env)

    def _feedback(self, *args):
        return subprocess.run([*SPEC_FEEDBACK, *args, "--task-folder", str(self.task_folder)],
                              capture_output=True, text=True, check=False, env=self.env)

    def _move(self, dest, *extra, reason=None):
        return self._task("state", "transition", self.run_id, "--to", dest,
                          "--reason", reason or f"to {dest}", "--confirm-leave", *extra)

    def _go(self, *nodes):
        for node in nodes:
            result = self._move(node)
            self.assertEqual(result.returncode, 0, f"to {node}: {result.stdout}{result.stderr}")

    def _current(self):
        found = re.search(r"^current: (\S+)", self.ledger.read_text(), re.MULTILINE)
        assert found is not None, "ledger has no current node"
        return found.group(1)

    def _refused(self, dest, *extra):
        before = self.ledger.read_bytes()
        result = self._move(dest, *extra)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.ledger.read_bytes(), before)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def _lock(self):
        result = self._feedback("invariants", "lock")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def _file(self, *ids):
        for oid in ids:
            result = self._feedback("file", "--id", oid, "--evidence-path", str(self.evidence))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def _to_spec_review(self):
        self._go("inspect", "spec", "spec-review")

    def _two_rounds(self, exit_node):
        """From `spec-review` (round 1) to the second loop-back; the run lands in `spec-cap`."""
        self._go(exit_node)
        if exit_node == "spec-debate":
            self._go("spec")
        self._go("spec-review")
        result = self._move(exit_node)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._current(), "spec-cap")
        self.assertIn(f"spec-review -> spec-cap (to {exit_node}", self.ledger.read_text())
        return result

    def _enter_impl_from_the_start(self):
        self._to_spec_review()
        self._two_rounds("spec")
        self._go("impl")

    def _excursion_to_impl(self, entry, *extra):
        """Enter `spec-review` from `entry`, run two rounds, and leave through `spec-cap`."""
        result = self._move("spec-review", *extra)
        self.assertEqual(result.returncode, 0, f"{entry} -> spec-review: {result.stdout}{result.stderr}")
        self._two_rounds("spec")
        self._go("impl")

    def _intake(self):
        return ("--leave-arg", f"observations={self.observations}")

    def _loop_back_ends_in_spec_cap_then_impl(self, exit_node):
        self._to_spec_review()
        self._two_rounds(exit_node)
        self._go("impl")
        self.assertEqual(self._current(), "impl")

    def test_second_loop_back_to_spec_debate_lands_in_spec_cap_then_impl(self):
        self._loop_back_ends_in_spec_cap_then_impl("spec-debate")

    def test_forced_entry_into_spec_cap_after_round_one_refuses_impl_and_allows_spec(self):
        self._to_spec_review()
        self._go("spec-cap")
        result = self._refused("impl")
        self.assertIn("round 1", result.stderr)
        self.assertIn("do not make this move", result.stderr)
        self._go("spec")
        self.assertEqual(self._current(), "spec")

    def test_at_the_limit_spec_cap_refuses_spec_and_allows_impl(self):
        self._to_spec_review()
        self._go("spec", "spec-review")
        reason = "ready review with inline patches"
        result = self._move("spec", reason=reason)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._current(), "spec-cap")
        self.assertIn(f"spec-review -> spec-cap ({reason};", self.ledger.read_text())
        result = self._refused("spec")
        self.assertIn("round 2", result.stderr)
        self.assertIn("do not start another round", result.stderr)
        self._go("impl")
        self.assertEqual(self._current(), "impl")

    def test_spec_review_reaches_impl_only_through_its_gate(self):
        self._to_spec_review()
        self._refused("impl")
        self.assertEqual(self._current(), "spec-review")

    def test_a_new_excursion_after_impl_allows_two_rounds_and_lands_in_spec_cap(self):
        self._enter_impl_from_the_start()
        for entry in ('fix', 'impl'):
            with self.subTest(entry=entry):
                if entry == 'fix':
                    self._lock()
                    self._go(self.validation, 'fix')
                else:
                    self._file('O1', 'O2', 'O3', 'O4')
                    result = self._refused('spec-review', *self._intake())
                    self.assertIn('store limit not reached', result.stderr)
                    self._file('O5')
                self._excursion_to_impl(entry, *self._intake())
        self.assertEqual(self._current(), 'impl')

    def test_impl_refuses_the_validation_exit_until_the_invariants_match_the_lock(self):
        self._enter_impl_from_the_start()
        result = self._refused(self.validation)
        self.assertIn("lock", result.stderr)
        self._lock()
        self.requirements.write_text(REQUIREMENTS.replace("Ship the feature.", "Ship another feature."))
        result = self._refused(self.validation)
        self.assertIn("Goal", result.stderr)
        self._lock()
        self._go(self.validation)
        self.assertEqual(self._current(), self.validation)
        self.run_id = 'observation-run'
        self.ledger = self.session_dir / f'{self.run_id}.md'
        self.env[SESSION_VARIABLE] = self.run_id
        initialized = self._task('session', 'init', self.run_id,
                                 '--settlement-file', str(self.tmp / 'settlement.txt'))
        self.assertEqual(initialized.returncode, 0, initialized.stderr)
        self._record_readings()
        self._enter_impl_from_the_start()
        self._lock()
        self._file("O1")
        result = self._refused(self.validation)
        self.assertIn("observation O1", result.stderr)
        self.assertIn("is open", result.stderr)


class BuiltinWalkTest(_Walk):
    machine_path = PLUGIN_DIR / "state-machines" / "ticket-to-pr.yaml"
    validation = "test-code"


class OverrideWalkTest(_Walk):
    machine_path = REPO_ROOT / ".bootgear" / "config" / "state-machine-ticket-to-pr.yaml"
    validation = "quality"


del _Walk

if __name__ == "__main__":
    unittest.main()
