import json
import shutil
import unittest

from cli_output_test_support import MACHINE, SETTLEMENT, CliOutputTestCase


class CliOutputTest(CliOutputTestCase):
    # --- mode -------------------------------------------------------------

    def test_session_validate_returns_strict_json_summary(self):
        for case, stored, content, status, problems in (
            ('stored', True, SETTLEMENT, 0, ()),
            ('settlement-file', False, SETTLEMENT, 0, ()),
            ('grouped-problems', False, 'task_type: custom\nsession_dir: /wrong\n', 1,
             ('task_type', 'approach')),
        ):
            with self.subTest(case=case):
                run_id = f'{case}-run'
                settlement = self.tmp / f'{case}.txt'
                settlement.write_text(content)
                if stored:
                    init = self._task('session', 'init', run_id, '--dir', str(self.session_dir),
                                      '--settlement-file', str(settlement))
                    self.assertEqual(init.returncode, 0, init.stderr)
                args = () if stored else ('--settlement-file', str(settlement))
                result = self._task('session', 'validate', run_id, '--dir', str(self.session_dir),
                                    *args, '--json' if not problems else '--prose')
                self.assertEqual(result.returncode, status, result.stderr)
                if problems:
                    for problem in problems:
                        self.assertIn(problem, result.stderr)
                    self.assertNotIn('session_dir', result.stderr)
                else:
                    data = json.loads(result.stdout)
                    self.assertEqual(data['run_id'], run_id)
                    self.assertTrue(data['valid'])
                    self.assertEqual(data['fields']['task_type'], 'ticket-to-pr')
                    self.assertEqual(data['fields']['state_machine'], 'smoke')

    def test_session_validate_refuses_party_config_id_missing_from_roster(self):
        for case, config, status, problems in (
            ('known-party', '    independent-reviewer:\n      mechanism: native_subagent\n', 0, ()),
            ('unknown-party', '    independnt-reviewer:\n      mechanism: native_subagent\n', 1,
             ('independnt-reviewer', 'not in debate_roster')),
            ('quoted-enabled', "    independent-reviewer:\n      enabled: 'no'\n", 1, ('enabled',)),
        ):
            with self.subTest(case=case):
                result = self._validate_party_config(config, case)
                self.assertEqual(result.returncode, status, result.stderr)
                for problem in problems:
                    self.assertIn(problem, result.stderr)

    def test_session_init_refuses_a_settlement_that_validate_refuses(self):
        for case, old, new, field in (
            ('prose-goal', 'goal:\n  succeeded: output contract holds\n  failed: never\n',
             'goal: output contract holds\n', 'goal'),
            ('missing-assessment', 'request_assessment: fixture assessment\n', '', 'request_assessment'),
        ):
            with self.subTest(case=case):
                settlement = self.tmp / f'{case}.txt'
                settlement.write_text(SETTLEMENT.replace(old, new))
                result = self._task('session', 'init', case, '--dir', str(self.session_dir),
                                    '--settlement-file', str(settlement), '--prose')
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(field, result.stderr)
                self.assertFalse((self.session_dir / f'{case}.md').exists())

    def test_session_init_refuses_prose_permitted_mutations(self):
        for case, field, old, value, message in (
            ('prose', 'permitted_mutations', '[run tests]', 'run tests', 'must be a non-empty list'),
            ('empty', 'permitted_mutations', '[run tests]', '[]', 'must be a non-empty list'),
            ('blank', 'permitted_mutations', '[run tests]', '[""]', 'must be a non-empty list'),
            ('open-questions', 'no_further_questions', 'true', 'false', 'must be true'),
        ):
            with self.subTest(case=case):
                settlement = self.tmp / f'{case}.txt'
                settlement.write_text(SETTLEMENT.replace(f'  {field}: {old}\n', f'  {field}: {value}\n'))
                result = self._task('session', 'init', case, '--dir', str(self.session_dir),
                                    '--settlement-file', str(settlement), '--prose')
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(f'autonomy.{field}', result.stderr)
                self.assertIn(message, result.stderr)
                self.assertFalse((self.session_dir / f'{case}.md').exists())

    def test_state_json_lists_transitions(self):
        moved = self._task("state", "transition", self.run_id, "--dir",
                           str(self.session_dir), "--to", "succeeded",
                           "--reason", "done", "--prose")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        data = json.loads(self._session("read", "--section", "state").stdout)
        self.assertEqual(data["current"], "succeeded")
        [transition] = data["transitions"]
        self.assertEqual((transition["from"], transition["to"]), ("clarify", "succeeded"))
        self.assertRegex(transition["at"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        self.assertTrue(transition["line"].startswith(f"- {transition['at']} clarify"))

    def test_read_json_shapes(self):
        whole = json.loads(self._session("read").stdout)
        self.assertEqual(set(whole), {"run_id", "title", "sections", "closed"})
        self.assertIsNone(whole["closed"])
        self.assertIn("task_type: ticket-to-pr", whole["sections"]["settlement"])
        self.assertEqual(whole["sections"]["todos"], [])
        todo = self._session("update-todo", "write tests")
        self.assertEqual(json.loads(todo.stdout), {"todo": "write tests", "status": "added"})
        self.assertEqual(json.loads(self._session("read", "--open-only").stdout),
                         {"run_id": self.run_id, "open_todos": ["- [ ] write tests"]})
        last = json.loads(self._session("read", "--last", "2").stdout)
        self.assertEqual((last["decisions"], last["decisions_total"]), ([], 0))
        self.assertEqual(json.loads(self._session("read", "--question", "q1").stdout),
                         {"run_id": self.run_id, "question": "q1", "decisions": []})


    # --- refusals ---------------------------------------------------------

    def test_explicit_json_refusal_is_one_json_error_object(self):
        for source, flags, env in (
            ('flag', ('--json',), {}), ('environment', (), {'BOOTGEAR_OUTPUT': 'json'}),
        ):
            with self.subTest(source=source):
                result = self._task('session', 'read', self.run_id, '--dir', str(self.session_dir),
                                    '--last', '0', *flags, **env)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                error = json.loads(result.stderr)['error']
                self.assertEqual(error['command'], 'session read')
                self.assertIn('--last', error['message'])
                self.assertEqual(error['example'], f'{self.prog} session read --dir <session-dir> --section state')
                self.assertIn('session recall', error['commands'])
                self.assertLessEqual(len(error['commands']), 5)
                self.assertNotIn('session read', error['commands'])
                self.assertEqual(set(error['examples']), set(self.frequent))

    # --- one refusal per scan ---------------------------------------------

    def test_record_decision_reports_every_problem_once(self):
        result = self._session("record-decision", "--mode", "solo", "--question", "q9",
                               "--summary", "AMENDMENT session_dir: a -> b", "--prose")
        self.assertEqual(result.returncode, 1)
        self.assertIn("record-decision (2):", result.stderr)
        self.assertIn("--question is only for debate modes", result.stderr)
        self.assertIn("'session_dir' cannot be recorded as an AMENDMENT", result.stderr)

    # --- caller-relative paths --------------------------------------------

    def test_relative_dir_and_path_resolve_against_caller_cwd(self):
        caller = self.tmp / "caller"
        caller.mkdir()
        (caller / "machine.yaml").write_text(MACHINE)
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        shutil.copytree(self.session_dir, caller / "rel-session")
        read = self._json_task("session", "read", self.run_id, "--dir", "rel-session",
                               "--section", "state", cwd=elsewhere,
                               GEAR_CALLER_CWD=str(caller))
        self.assertEqual(read.returncode, 0, read.stderr)
        self.assertEqual(json.loads(read.stdout)["current"], "clarify")
        validated = self._json_task("state", "validate", "machine.yaml", cwd=elsewhere,
                                    GEAR_CALLER_CWD=str(caller))
        self.assertEqual(validated.returncode, 0, validated.stderr)
        self.assertEqual(json.loads(validated.stdout),
                         {"path": str((caller / "machine.yaml").resolve()), "ok": True, "problems": []})

    # --- next steps -------------------------------------------------------

    def test_next_question_id_names_round_0(self):
        with self.subTest(stage='round-zero'):
            data = json.loads(self._session('next-question-id').stdout)
            self.assertEqual(data['question'], 'q1')
            self.assertIn('--question q1', data['next'])
            self.assertIn('round 0,', data['next'])
        self._session('record-decision', '--mode', 'debate', '--question', 'q1',
                      '--summary', "round 0, party 'a': scope")
        with self.subTest(stage='round-one'):
            result = self._session('record-decision', '--mode', 'scope-settled',
                                   '--question', 'q1', '--summary', 'scope_settled: done')
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertTrue(data['line'].endswith('[scope-settled] [q1] scope_settled: done'))
            self.assertIn('--question q1', data['next'])
            self.assertIn('round 1,', data['next'])
        with self.subTest(stage='solo'):
            result = self._session('record-decision', '--mode', 'solo', '--summary', 'pick A')
            self.assertNotIn('next', json.loads(result.stdout))


if __name__ == "__main__":
    unittest.main()
