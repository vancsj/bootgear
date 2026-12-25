import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from host_adapter_test_support import (
    PLUGIN_DIR,
    HostContext,
    host_adapter,
    normalize_event,
    policy,
    session_paths,
)


class QuestionBoundaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="engine-question-boundary-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.default_dir = self.home / ".bootgear" / "session"
        self.custom_dir = self.tmp / "task" / "session"
        self.custom_dir.mkdir(parents=True)
        self.ledgers = {}
        for host in ("claude", "codex"):
            session_id = f"question-run-{host}"
            ledger = self.custom_dir / f"{session_id}.md"
            ledger.write_text(
                f"# session: {session_id}\n\n"
                "## settlement\n"
                "autonomy:\n  no_further_questions: true\n  permitted_mutations: [tests]\n\n"
                "## state\ncurrent: inspect\nstarted: 2026-11-15 00:00\n",
                encoding="utf-8",
            )
            self.ledgers[host] = ledger
            session_paths.register_session_path(session_id, self.custom_dir, self.default_dir)
            self.addCleanup(session_paths.unregister_session_path, session_id,
                            self.custom_dir, self.default_dir)

    def _event(self, host, *, record_prompt=False):
        tool_name, matcher = ("AskUserQuestion", "^AskUserQuestion$") if host == "claude" else (
            "request_user_input", "^request_user_input$")
        questions = [{
            "header": "Record" if record_prompt else "Question",
            "question": ("Confirm the canonical record shown above?" if record_prompt
                         else "Should scripts run with uv?"),
            "options": [
                {"label": "Confirm (Recommended)", "description": "Write this record."},
                {"label": "Correct", "description": "Show a new preview."},
            ],
        }]
        if host == "codex":
            questions[0]["id"] = "question"
        payload = {
            "session_id": self.ledgers[host].stem,
            "cwd": str(self.tmp),
            "hook_event_name": "PreToolUse",
            "tool_name": tool_name,
            "tool_input": {"questions": questions},
            "tool_use_id": "tool-use-1",
        }
        if host == "codex":
            payload["turn_id"] = "turn-1"
            payload["permission_mode"] = "default"
        return normalize_event(host, payload, matcher, "question_boundary")

    def _context(self, event):
        return HostContext(
            host=event.host,
            plugin_root=PLUGIN_DIR,
            source_dir=PLUGIN_DIR / "src",
            hook_dir=PLUGIN_DIR / "hooks",
            cwd=str(self.tmp),
            session_id=event.session_id,
            event=event.hook_event_name,
            matcher_pattern=event.manifest_matcher_pattern,
            matcher_value=event.matcher_value,
            handler_kind=event.handler_kind,
        )

    def _ask(self, host, *, record_prompt=False):
        event = self._event(host, record_prompt=record_prompt)
        intent = host_adapter.dispatch_and_apply(event, self._context(event))
        return host_adapter.render(intent, event)

    def test_question_reminds_then_allows_one_revised_retry_on_both_hosts(self):
        for host in ('claude', 'codex'):
            marker = self.custom_dir / f'.{self.ledgers[host].stem}.question_state'
            for case, initial, times, prompts, expected in (
                ('one-retry', None, [100.0, 101.0, 102.0], [False, True, False], ['deny', 'observe', 'deny']),
                ('expired-window', None, [100.0, 131.0, 161.0], [False, False, False], ['deny', 'deny', 'observe']),
                ('old-record-marker', '{"kind":"canonical_record","phase":"execute"}', [100.0], [True], ['deny']),
            ):
                with self.subTest(host=host, case=case):
                    marker.unlink(missing_ok=True)
                    if initial:
                        marker.write_text(initial)
                    with patch.object(Path, 'home', return_value=self.home), patch.object(
                        policy.time, 'monotonic', side_effect=times
                    ):
                        results = [self._ask(host, record_prompt=prompt) for prompt in prompts]
                    self.assertEqual([result.kind for result in results], expected)
                    reason = json.loads(results[0].stdout)['hookSpecificOutput']['permissionDecisionReason']
                    for text in ('Engine run', 'no_further_questions', '30 seconds'):
                        self.assertIn(text, reason)

    def test_overlapping_calls_share_one_retry_on_both_hosts(self):
        def ask(host, barrier):
            barrier.wait(timeout=5)
            return self._ask(host).kind

        for host in ("claude", "codex"):
            with self.subTest(host=host), patch.object(Path, "home", return_value=self.home):
                self.assertEqual(self._ask(host).kind, "deny")
                barrier = threading.Barrier(2)
                with ThreadPoolExecutor(max_workers=2) as pool:
                    decisions = list(pool.map(ask, (host, host), (barrier, barrier)))
                self.assertCountEqual(decisions, ["observe", "deny"])

    def test_question_without_an_active_run_is_allowed_on_both_hosts(self):
        for host in ('claude', 'codex'):
            ledger = self.ledgers[host]
            for state, record_prompt in (('closed', False), ('missing', True)):
                with self.subTest(host=host, state=state):
                    if state == 'closed':
                        ledger.write_text(f'# session: {ledger.stem}\n\n## closed\noutcome: succeeded\n')
                    else:
                        session_paths.unregister_session_path(ledger.stem, self.custom_dir, self.default_dir)
                        ledger.unlink()
                    event = self._event(host, record_prompt=record_prompt)
                    with patch.object(Path, 'home', return_value=self.home):
                        intent = host_adapter.dispatch_and_apply(event, self._context(event))
                    self.assertEqual(intent.kind, 'observe')

    def test_missing_registered_ledger_fails_closed(self):
        from host_adapter_test_support import AdapterError
        for host in ('claude', 'codex'):
            with self.subTest(host=host):
                ledger = self.ledgers[host]
                contents = ledger.read_bytes()
                ledger.unlink()
                event = self._event(host)
                with self.subTest(stage='missing'), patch.object(Path, 'home', return_value=self.home):
                    intent = host_adapter.dispatch_and_apply(event, self._context(event))
                    self.assertEqual(host_adapter.render(intent, event).kind, 'deny')
                ledger.write_bytes(contents)
                for number in (13, 36):
                    with self.subTest(errno=number), patch.object(Path, 'home', return_value=self.home), patch.object(
                        Path, 'is_file', side_effect=OSError(number, 'stat failed')
                    ), patch.object(policy, '_ledger_path', return_value=ledger):
                        with self.assertRaises(AdapterError) as caught:
                            policy._question_boundary(event, self._context(event))
                        self.assertIn('ledger', str(caught.exception))
