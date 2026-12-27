import json
import subprocess
import time
import unittest

from gear_commands import TASK as TASK_COMMAND
from gear_commands import display
from settlement_fixture import record_readings
from state_nudge_hook_test_support import StateNudgeHookTestCase, state_nudge_reminder


class StateNudgeHookTest(StateNudgeHookTestCase):

    def test_home_ledger_found_when_cwd_session_dir_holds_other_runs(self):
        project = self.session_dir / 'project'
        project_session = project / '.bootgear/session'
        project_session.mkdir(parents=True)
        ledger = self.session_dir / f'{self.run_id}.md'
        contents = ledger.read_bytes()
        local = project_session / f'{self.run_id}.md'
        local.write_bytes(contents)
        old = time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time() - 600))
        self._backdate_started(local, old)
        marker = self.session_dir / f'.{self.run_id}.state_nudge_state'
        ledger.unlink()
        for case, home in (('project-decoy', False), ('home-run', True)):
            with self.subTest(case=case):
                if home:
                    ledger.write_bytes(contents)
                    self._backdate_started(ledger, old)
                    self._force_stale()
                out = self._run_hook(cwd=str(project))
                self.assertFalse((project_session / f'.{self.run_id}.state_nudge_state').exists())
                if home:
                    self.assertIn("hasn't recorded a", out['hookSpecificOutput']['additionalContext'])
                    self.assertTrue(marker.exists())
                else:
                    self.assertEqual(out, {})

    def test_unbroken_stall_escalates_once_then_silent(self):
        """A genuine stall (same identity, no transition) must escalate
        exactly once after the repeat interval, then go silent. A debounce
        gate that blocks any second nudge with an unchanged activity epoch
        would make this case unreachable."""
        ledger_path, marker_path = self._setup_home_ledger()
        self.assertEqual(self._run_hook(cwd=str(self.session_dir)), {})
        marker = json.loads(marker_path.read_text())
        marker["last_checked_at"] = 0.0
        marker_path.write_text(json.dumps(marker))

        old_ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 600))
        self._backdate_started(ledger_path, old_ts)

        first = self._run_hook(cwd=str(self.session_dir))
        self.assertIn("hookSpecificOutput", first)
        self.assertNotIn("already flagged", first["hookSpecificOutput"]["additionalContext"])
        self.assertIn("hasn't recorded a", first["hookSpecificOutput"]["additionalContext"])
        self.assertIn(f"`{display('engine', 'task')} state transition`", first["hookSpecificOutput"]["additionalContext"])
        marker = json.loads(marker_path.read_text())
        self.assertEqual(len(marker["nudges"]), 1)
        self.assertEqual(marker["nudges"][0]["node"], "clarify")
        self.assertEqual(marker["nudges"][0]["transition_index"], 0)
        self.assertFalse(marker["escalated_for_identity"])

        # Still the same identity, only past the recheck window, and just
        # inside a hardcoded 10-minute repeat interval (identity_first_nudged_at
        # backdated to 10 real minutes ago, not left at its real just-set
        # value). Hardcoded rather than derived from
        # `_ESCALATE_AFTER_SECONDS` itself: an expectation derived from the
        # same constant can never catch a regression to that constant (a
        # backdate of `_ESCALATE_AFTER_SECONDS - 60` would go negative if
        # the constant dropped to 1 second, and any negative elapsed time
        # is still "less than" a 1-second interval). 10 minutes is comfortably below
        # the real 15-minute interval and comfortably above a broken
        # near-zero one, so this pins the interval's actual configured
        # value, not just "not literally instant."
        marker = json.loads(marker_path.read_text())
        marker["last_checked_at"] = 0.0
        marker["identity_first_nudged_at"] = time.time() - 10 * 60
        marker_path.write_text(json.dumps(marker))
        quiet = self._run_hook(cwd=str(self.session_dir))
        self.assertEqual(quiet, {})

        # Past the repeat interval: the one escalation fires.
        marker = json.loads(marker_path.read_text())
        marker["last_checked_at"] = 0.0
        marker["identity_first_nudged_at"] = 0.0
        marker_path.write_text(json.dumps(marker))
        second = self._run_hook(cwd=str(self.session_dir))
        self.assertIn("hookSpecificOutput", second, self.last_hook_result.stderr)
        context = second["hookSpecificOutput"]["additionalContext"]
        self.assertIn("already flagged", context)
        self.assertIn(f"`{display('engine', 'task')} state transition`", context)

        marker = json.loads(marker_path.read_text())
        self.assertEqual(len(marker["nudges"]), 2)
        self.assertTrue(marker["escalated_for_identity"])

        # Same identity, past recheck window again: silence.
        marker["last_checked_at"] = 0.0
        marker_path.write_text(json.dumps(marker))
        third = self._run_hook(cwd=str(self.session_dir))
        self.assertEqual(third, {})

    def test_same_minute_transition_pair_is_new_identity(self):
        for case, destinations, prior_node, escalated in (
            ('changed-node', ('impl',), 'clarify', False),
            ('same-minute-cycle', ('impl', 'fix', 'impl'), 'impl', False),
            ('escalated-cycle', ('impl', 'fix', 'impl'), 'impl', True),
        ):
            with self.subTest(case=case):
                self.run_id = 'test-run' if case == 'changed-node' else case
                if not (self.session_dir / f'{self.run_id}.md').exists():
                    subprocess.run([*TASK_COMMAND, 'session', 'init', self.run_id,
                                    '--settlement-file', str(self.session_dir / 'settlement.txt'),
                                    '--dir', str(self.session_dir)], capture_output=True, text=True,
                                   check=True, env=self._hook_env())
                record_readings(self.session_dir, self.run_id)
                ledger, marker_path = self._setup_home_ledger()
                old = time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time() - 600))
                self._backdate_started(ledger, old)
                for destination in destinations:
                    subprocess.run([*TASK_COMMAND, 'state', 'transition', self.run_id,
                                    '--to', destination, '--reason', 'move', '--dir', str(self.session_dir)],
                                   capture_output=True, text=True, check=True)
                ledger.write_text((self.session_dir / f'{self.run_id}.md').read_text())
                self._backdate_transitions(ledger, old)
                epoch = state_nudge_reminder._parse_minute_ts(old)
                marker_path.write_text(json.dumps({
                    'last_checked_at': 0.0,
                    'last_nudged_identity': [prior_node, epoch, 0 if prior_node == 'clarify' else 1],
                    'identity_first_nudged_at': 0.0, 'escalated_for_identity': escalated,
                    'nudges': [{'at': 0.0, 'node': prior_node, 'activity': epoch, 'transition_index': 1}]
                              if escalated else [],
                }))
                out = self._run_hook(cwd=str(self.session_dir))
                self.assertIn('hookSpecificOutput', out)
                self.assertNotIn('already flagged', out['hookSpecificOutput']['additionalContext'])
                marker = json.loads(marker_path.read_text())
                self.assertEqual(marker['last_nudged_identity'], ['impl', epoch, len(destinations)])
                self.assertEqual(marker['nudges'][-1]['transition_index'], len(destinations))
                self.assertFalse(marker['escalated_for_identity'])


if __name__ == "__main__":
    unittest.main()
