import json
import shlex

from bootgear_cli import clikit
from cli_output_test_support import (
    SETTLEMENT,
    CliOutputTestCase,
)


def test_examples_parse_and_cover_every_leaf():
    from engine import cli

    parser = cli.build_parser()
    assert set(cli.EXAMPLES) == set(clikit.leaf_commands(parser))
    for leaf, example in cli.EXAMPLES.items():
        args = parser.parse_args(shlex.split(example))
        assert f"{args.group} {args.cmd}" == leaf, example


class CliOutputTest(CliOutputTestCase):
    def test_unreadable_inputs_are_refused_without_traceback(self):
        missing = self._task("session", "init", "fresh-run", "--dir", str(self.session_dir),
                             "--settlement-file", str(self.tmp / "missing.txt"), "--prose")
        self.assertEqual(missing.returncode, 1)
        self.assertNotIn("Traceback", missing.stderr)
        self.assertIn("cannot init", missing.stderr)
        self.assertLess(missing.stderr.index("example: "), missing.stderr.index("cannot init"))
        self.assertFalse((self.session_dir / "fresh-run.md").exists())
        for mode in (0o555, 0o000):
            locked = self.tmp / f"locked-{mode:o}"
            locked.mkdir()
            locked.chmod(mode)
            self.addCleanup(locked.chmod, 0o755)
            target = locked if mode == 0o555 else locked / "inner"
            denied = self._task("session", "init", "fresh-run", "--dir", str(target),
                                "--settlement-file", str(self.tmp / "settlement.txt"), "--prose")
            self.assertEqual(denied.returncode, 1, denied.stderr)
            self.assertNotIn("Traceback", denied.stderr)
            self.assertIn("cannot init", denied.stderr)
            self.assertIn("Permission denied", denied.stderr)
        binary = self.tmp / "binary.yaml"
        binary.write_bytes(b"\xff\xfe\x00")
        invalid = self._task("state", "validate", str(binary), "--prose")
        self.assertEqual(invalid.returncode, 1)
        self.assertNotIn("Traceback", invalid.stderr)
        self.assertIn("cannot read", invalid.stdout)

    def test_wrapper_pipe_default_is_prose(self):
        for case, flags, exported in (
            ('default', (), {}),
            ('explicit-prose', ('--prose',), {}),
            ('prose-over-export', ('--prose',), {'BOOTGEAR_OUTPUT': 'json'}),
        ):
            with self.subTest(case=case):
                result = self._task('session', 'read', self.run_id, '--dir', str(self.session_dir),
                                    '--section', 'state', *flags, cwd=self.tmp, **exported)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(result.stdout.startswith('current: clarify\n'), result.stdout)

    def test_recall_json(self):
        self._session('update-todo', 'write tests')
        for stage, terminal, closed in (
            ('open', False, False), ('terminal', True, False), ('closed', True, True),
        ):
            with self.subTest(stage=stage):
                if stage == 'terminal':
                    self._transition('succeeded')
                if closed:
                    result = self._session('close', 'succeeded')
                    self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(self._session('recall').stdout)
                self.assertEqual(set(data), {'run_id', 'settlement', 'decisions', 'open_todos',
                                             'state', 'current_node', 'recent_pitches', 'readings'})
                self.assertIn('task_type: ticket-to-pr', data['settlement'])
                self.assertEqual(data['open_todos'], ['- [ ] write tests'])
                self.assertEqual((data['decisions'], data['recent_pitches']), ([], []))
                current = data['current_node']
                self.assertEqual(current['terminal'], terminal)
                self.assertEqual(current['current'], 'succeeded' if terminal else 'clarify')
                expected = None if closed else (
                    f'{self.prog} session close {self.run_id} --dir {self.session_dir.resolve()} --outcome succeeded'
                    if terminal else 'check the output contract')
                self.assertEqual(current.get('next'), expected)
                prose = self._session('recall', '--prose').stdout
                self.assertIn('-- open todos --\n- [ ] write tests\n', prose)
                self.assertIn(f"-- current node --\n{current['current']}\n", prose)
                if terminal:
                    self.assertIn('terminal:', prose)
                else:
                    self.assertEqual(current['reminder']['do'], 'check the output contract')
                    self.assertTrue(prose.startswith('-- settlement --\ntask_type: ticket-to-pr\n'))
                if expected:
                    self.assertIn(expected, prose)
                elif closed:
                    section = prose.split('-- current node --\n', 1)[1].split('-- recent pitches', 1)[0]
                    self.assertNotIn('next: ', section)

    def test_json_mode_state_fields(self):
        result = self._exported_session("read", "--section", "state")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["run_id"], self.run_id)
        self.assertEqual(data["section"], "state")
        self.assertEqual(data["current"], "clarify")
        self.assertRegex(data["started"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        self.assertEqual(data["transitions"], [])
        self.assertEqual(data["lines"][0], "current: clarify")

    def test_recall_survives_unusable_machine(self):
        self._init_run_raw("no-machine", SETTLEMENT.split("state_machine: |")[0])
        result = self._json_task("session", "recall", "no-machine", "--dir",
                                 str(self.session_dir))
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertIsNone(data["current_node"])
        self.assertIn("task_type: ticket-to-pr", data["settlement"])
        prose = self._task("session", "recall", "no-machine", "--dir",
                           str(self.session_dir), "--prose").stdout
        self.assertIn("-- current node --\n(unavailable: ", prose)
