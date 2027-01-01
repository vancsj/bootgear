"""Session ID defaults and next-command paths for the Engine CLI."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bootgear_cli import clikit, runtime
from gear_commands import HOST
from gear_commands import TASK as TASK_COMMAND
from settlement_fixture import valid_settlement

PLUGIN_DIR = Path(__file__).resolve().parents[1]
MACHINE = """\
name: identity-fixture
nodes:
  clarify:
    next: [succeeded]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""
SESSION_ENV = "PI_SESSION_ID" if HOST == "pi" else "CODEX_SESSION_ID"


class SessionIdentityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="engine-session-identity-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.project = self.tmp / "project"
        self.project.mkdir()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.data = self.tmp / "data"
        runtimes = self.data / "bootgear" / "runtimes"
        runtimes.parent.mkdir(parents=True)
        (runtimes.parent / "python").write_text(f"{sys.executable}\n")
        runtimes.symlink_to(runtime.environment_path().parent, target_is_directory=True)
        self.default_dir = self.home / ".bootgear" / "session"
        self.custom_dir = self.tmp / "custom-session"
        self.settlement_file = self.tmp / "settlement.txt"
        self.settlement_file.write_text(valid_settlement(MACHINE))

    def _env(self, **extra):
        env = {key: value for key, value in os.environ.items()
               if key not in ("BOOTGEAR_OUTPUT", "BOOTGEAR_PROG", "BOOTGEAR_SESSION_ID",
                              "CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID", "GEAR_CALLER_CWD",
                              "PI_SESSION_ID", "PI_SESSION_FILE", "VIRTUAL_ENV")}
        env.update({"BOOTGEAR_OUTPUT": "prose", "HOME": str(self.home),
                    "XDG_DATA_HOME": str(self.data)})
        env.update(extra)
        return env

    def _task(self, *args, **env):
        return subprocess.run([*TASK_COMMAND, *args], capture_output=True, text=True,
                              check=False, cwd=self.project, env=self._env(**env))

    def _init(self, run_id, *, default_dir=False):
        args = ["session", "init", run_id]
        if not default_dir:
            args.extend(("--dir", str(self.custom_dir)))
        args.extend(("--settlement-file", str(self.settlement_file), "--prose"))
        result = self._task(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.default_dir if default_dir else self.custom_dir

    def _read(self, *args, **env):
        return self._task("session", "read", *args, "--prose", **env)

    def test_custom_session_dir_is_registered_for_runtime_hooks(self):
        self._init('custom-run')
        registration = self.default_dir / '.active/custom-run.json'
        self.assertEqual(json.loads(registration.read_text()), {'session_dir': str(self.custom_dir.resolve())})
        transitioned = self._task('state', 'transition', 'custom-run', '--dir', str(self.custom_dir),
                                  '--to', 'failed', '--reason', 'test')
        self.assertEqual(transitioned.returncode, 0, transitioned.stderr)
        closed = self._task('session', 'close', 'custom-run', '--dir', str(self.custom_dir),
                            '--outcome', 'failed', '--reason', 'test')
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertFalse(registration.exists())

    def test_native_identity_initializes_transitions_recalls_and_closes(self):
        native = {"PI_SESSION_ID" if HOST == "pi" else SESSION_ENV: "native-lifecycle"}
        initialized = self._task("session", "init", "--settlement-file", str(self.settlement_file), **native)
        self.assertEqual(initialized.returncode, 0, initialized.stderr)
        recalled = self._task("session", "recall", **native)
        self.assertEqual(recalled.returncode, 0, recalled.stderr)
        self.assertIn("-- current node --\nclarify", recalled.stdout)
        self.assertTrue((self.default_dir / "native-lifecycle.md").is_file())
        transitioned = self._task("state", "transition", "--to", "succeeded", "--reason", "verified", **native)
        self.assertEqual(transitioned.returncode, 0, transitioned.stderr)
        closed = self._task("session", "close", "--outcome", "succeeded", **native)
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertTrue((self.default_dir / "native-lifecycle.md").read_text().endswith("succeeded\n"))

    def test_explicit_positional_id_wins_over_both_environment_ids(self):
        for run_id in ('explicit-id', 'shared-id', 'claude-id'):
            self._init(run_id)
        for case, positional, expected in (
            ('explicit', ('explicit-id',), 'explicit-id'),
            ('shared', (), 'shared-id'),
            ('blank', ('',), 'shared-id'),
        ):
            with self.subTest(case=case):
                result = self._read(*positional, '--dir', str(self.custom_dir),
                                    BOOTGEAR_SESSION_ID='shared-id', CLAUDE_CODE_SESSION_ID='claude-id')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'# session: {expected}', result.stdout)

    def test_declared_host_picks_its_session_variable(self):
        for host in ('claude', 'codex', 'pi'):
            self._init(f'{host}-id')
        cases = [
            ('declared-host', ('session', 'read'),
             {'CLAUDE_CODE_SESSION_ID': 'claude-id', 'CODEX_SESSION_ID': 'codex-id', 'PI_SESSION_ID': 'pi-id'},
             f'# session: {HOST}-id'),
            ('claude-only', ('state', 'current'), {'CLAUDE_CODE_SESSION_ID': 'claude-id'},
             None if HOST == 'pi' else 'STATE    current: clarify'),
            ('codex-only', ('state', 'current'), {'CODEX_SESSION_ID': 'codex-id'},
             None if HOST == 'pi' else 'STATE    current: clarify'),
            ('missing-session', ('session', 'read'), {}, None),
            ('missing-state', ('state', 'current'), {}, None),
        ]
        for case, command, env, expected in cases:
            with self.subTest(case=case):
                result = self._task(*command, '--dir', str(self.custom_dir), '--prose', **env)
                if expected is None:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(clikit.missing_session('<run-id>'), result.stderr)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(expected, result.stdout)

    def test_environment_id_with_later_operands_uses_named_options(self):
        run_id = 'operand-id'
        directory = self._init(run_id)
        ledger = directory / f'{run_id}.md'
        native = {SESSION_ENV: run_id}
        for command, option in (('update-todo', '--text'), ('record-pitch', '--text'), ('close', '--outcome')):
            with self.subTest(command=command, input='missing'):
                before = ledger.read_bytes()
                result = self._task('session', command, '--dir', str(directory), '--prose', **native)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(option, result.stderr)
                self.assertIn('missing', result.stderr)
                self.assertEqual(ledger.read_bytes(), before)
        for command, section in (('update-todo', 'todos'), ('record-pitch', 'pitches')):
            for value, problems in (
                ('my todo', ('run-id', 'my todo', '--text')),
                ('lint', ('lint.md', 'init', '--text')),
            ):
                with self.subTest(command=command, invalid=value):
                    before = ledger.read_bytes()
                    result = self._task('session', command, value, '--dir', str(directory), '--prose', **native)
                    self.assertNotEqual(result.returncode, 0)
                    for problem in problems:
                        self.assertIn(problem, result.stderr)
                    self.assertEqual(ledger.read_bytes(), before)
            for style, args, env, text in (
                ('named', ('--text', 'from environment'), native, 'from environment'),
                ('positional', (run_id, 'keep positional'), {}, 'keep positional'),
            ):
                with self.subTest(command=command, style=style):
                    result = self._task('session', command, *args, '--dir', str(directory), '--prose', **env)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    read = self._read(run_id, '--dir', str(directory), '--section', section)
                    self.assertIn(text, read.stdout)
        moved = self._task('state', 'transition', run_id, '--dir', str(directory), '--to', 'succeeded',
                           '--reason', 'done', '--prose')
        self.assertEqual(moved.returncode, 0, moved.stderr)
        closed = self._task('session', 'close', '--outcome', 'succeeded', '--dir', str(directory), '--prose',
                            BOOTGEAR_SESSION_ID=run_id)
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertTrue(ledger.read_text().endswith('succeeded\n'))

    def test_next_commands_omit_default_dir_and_keep_custom_dir(self):
        for default_dir, inherited in ((True, False), (False, False), (True, True), (False, True)):
            with self.subTest(default_dir=default_dir, inherited=inherited):
                run_id = f'next-{default_dir}-{inherited}'
                directory = self._init(run_id, default_dir=default_dir)
                identity = () if inherited else (run_id,)
                env = {SESSION_ENV: run_id} if inherited else {}
                flags = () if default_dir else ('--dir', str(directory))
                self._task('session', 'record-decision', *identity, *flags, '--mode', 'debate', '--question', 'q1',
                           '--summary', "round 0, party 'main-agent': scope", '--prose', **env)
                decision = self._task('session', 'record-decision', *identity, *flags, '--mode', 'scope-settled',
                                      '--question', 'q1', '--summary', 'scope_settled: topic and cutoff', '--prose', **env)
                self.assertEqual(decision.returncode, 0, decision.stderr)
                moved = self._task('state', 'transition', *identity, *flags, '--to', 'succeeded',
                                   '--reason', 'done', '--prose', **env)
                self.assertEqual(moved.returncode, 0, moved.stderr)
                current = self._task('state', 'current', *identity, *flags, '--prose', **env)
                self.assertEqual(current.returncode, 0, current.stderr)
                commands = (decision.stdout.strip().splitlines()[-1], current.stdout.strip().splitlines()[-1])
                for command in commands:
                    self.assertEqual('--dir' in command, not default_dir)
                    self.assertEqual(run_id in command, not inherited)
                    if not default_dir:
                        self.assertIn(f'--dir {directory}', command)
                settled = self._task('session', 'record-decision', *identity, *flags, '--mode', 'debate',
                                     '--question', 'q1', '--summary', 'unanimous_convergence: q1 is settled after round 0',
                                     '--prose', **env)
                self.assertEqual(settled.returncode, 0, settled.stderr)
                closing = commands[1].split(' session close', 1)[1].split()
                closed = self._task('session', 'close', *closing, '--prose', **env)
                self.assertEqual(closed.returncode, 0, closed.stderr)


if __name__ == "__main__":
    unittest.main()
