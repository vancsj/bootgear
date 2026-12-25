import concurrent.futures
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
HOOK = PLUGIN_DIR / "hooks" / "adapter.py"


class StopRecallReminderTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="codex-stop-reminder-test-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.project = self.root / "project"
        self.project.mkdir()
        self.home = self.root / "home"
        self.ledger_dir = self.home / ".bootgear" / "session"
        self.ledger_dir.mkdir(parents=True)
        self.run_id = "test-run"
        self.ledger = self.ledger_dir / f"{self.run_id}.md"
        self.ledger.write_text("## settlement\ngoal: test\n## state\ncurrent: impl\n")
        self.marker = self.ledger_dir / f".{self.run_id}.stop_reminder_state"

    def _run_hook(self, event: str, turn_id: str = "turn-1", **extra) -> dict:
        payload = {
            "hook_event_name": event,
            "session_id": self.run_id,
            "turn_id": turn_id,
            "stop_hook_active": False,
            "cwd": str(self.project),
            **extra,
        }
        if event == "PostToolUse":
            payload.update(tool_name="exec_command", tool_use_id="fixture-tool", tool_input={})
        env = os.environ.copy()
        env["HOME"] = str(self.home)
        env["BOOTGEAR_HOST"] = "codex"
        env["PLUGIN_ROOT"] = str(PLUGIN_DIR)
        result = subprocess.run(
            ["python3", str(HOOK), "--handler", "stop_reminder", "--matcher-pattern", ".*" if event == "PostToolUse" else ""],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def test_home_ledger_found_when_cwd_session_dir_holds_other_runs(self):
        cwd_session = self.project / '.bootgear/session'
        cwd_session.mkdir(parents=True)
        (cwd_session / 'other-run.md').write_text('## state\ncurrent: impl\n')
        for case, home in (('home-run', True), ('project-decoy', False)):
            with self.subTest(case=case):
                if not home:
                    self.ledger.rename(cwd_session / f'{self.run_id}.md')
                output = self._run_hook('Stop')
                if home:
                    self.assertEqual(output['decision'], 'block')
                    self.assertTrue(self.marker.exists())
                else:
                    self.assertEqual(output, {})
                    self.assertFalse((cwd_session / f'.{self.run_id}.stop_reminder_state').exists())

    def test_stop_blocks_once_with_a_recall_reason(self):
        contents = self.ledger.read_text()
        for active in (False, True):
            with self.subTest(active=active):
                self.run_id = f'active-{active}'
                self.ledger = self.ledger_dir / f'{self.run_id}.md'
                self.ledger.write_text(contents)
                self.marker = self.ledger_dir / f'.{self.run_id}.stop_reminder_state'
                output = self._run_hook('Stop', stop_hook_active=active)
                if active:
                    self.assertEqual(output, {})
                else:
                    self.assertEqual(output['decision'], 'block')
                    self.assertIn('call recall', output['reason'])
                    self.assertNotIn('systemMessage', output)
                    self.assertNotIn('hookSpecificOutput', output)
                self.assertTrue(json.loads(self.marker.read_text())['turns'][0]['stop_seen'])
                if not active:
                    state = json.loads(self.marker.read_text())
                    state['nudge_count'] = 1
                    state['last_nudge_at'] = time.time()
                    self.marker.write_text(json.dumps(state))
                    self.assertEqual(self._run_hook('Stop', 'turn-2'), {})

    def test_missing_stop_falls_back_once_on_next_turn(self):
        contents = self.ledger.read_text()
        for stopped in (False, True):
            with self.subTest(stopped=stopped):
                self.run_id = f'fallback-{stopped}'
                self.ledger = self.ledger_dir / f'{self.run_id}.md'
                self.ledger.write_text(contents)
                self.marker = self.ledger_dir / f'.{self.run_id}.stop_reminder_state'
                if stopped:
                    self.assertEqual(self._run_hook('Stop', 'turn-1')['decision'], 'block')
                else:
                    self.assertEqual(self._run_hook('PostToolUse', 'turn-1'), {})
                    self.assertEqual(self._run_hook('PostToolUse', 'turn-1'), {})
                fallback = self._run_hook('PostToolUse', 'turn-2')
                if stopped:
                    self.assertEqual(fallback, {})
                else:
                    self.assertEqual(fallback['hookSpecificOutput']['hookEventName'], 'PostToolUse')
                    state = json.loads(self.marker.read_text())
                    self.assertTrue(state['turns'][0]['fallback_reminded'])
                self.assertEqual(self._run_hook('PostToolUse', 'turn-2'), {})

    def test_missing_closed_and_malformed_inputs_are_silent(self):
        self.ledger.unlink()
        self.assertEqual(self._run_hook("Stop"), {})
        self.ledger.write_text("## closed\n")
        self.assertEqual(self._run_hook("Stop", "turn-2"), {})
        self.ledger.write_text("## state\ncurrent: impl\n")
        self.assertEqual(self._run_hook("Other", "turn-3"), {})
        self.assertEqual(self._run_hook("Stop", ""), {})
        self.assertFalse(self.marker.exists())

    def test_sessions_have_separate_markers(self):
        other_run = "other-run"
        (self.ledger_dir / f"{other_run}.md").write_text(self.ledger.read_text())

        self.assertIn("decision", self._run_hook("Stop"))
        original_run = self.run_id
        self.run_id = other_run
        self.marker = self.ledger_dir / f".{other_run}.stop_reminder_state"
        self.assertIn("decision", self._run_hook("Stop"))
        self.run_id = original_run
        self.assertTrue((self.ledger_dir / f".{original_run}.stop_reminder_state").exists())

    def test_concurrent_new_turn_fallback_updates_are_atomic(self):
        self.assertEqual(self._run_hook("PostToolUse", "turn-1"), {})

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            outputs = list(pool.map(
                lambda _: self._run_hook("PostToolUse", "turn-2"), range(8)
            ))

        emitted = [output for output in outputs if output]
        self.assertEqual(len(emitted), 1)
        json.loads(self.marker.read_text())


if __name__ == "__main__":
    unittest.main()
