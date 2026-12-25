import json
import unittest
from pathlib import Path

from session_task_fields_test_support import (
    TASK_TYPES,
    UNKNOWN_TASK_TYPES,
    SettlementCase,
)


class TaskTypeTest(SettlementCase):
    def test_validator_accepts_the_six_task_types(self):
        extras = {'triage': 'triage_cutoff: product\n', 'design-doc': 'work_dir: ~/notes\n'}
        for task_type in (*TASK_TYPES, *UNKNOWN_TASK_TYPES):
            with self.subTest(task_type=task_type):
                result = self._validate(task_type, extras.get(task_type, ''))
                self.assertEqual(result.returncode, int(task_type not in TASK_TYPES), result.stderr)
                if task_type not in TASK_TYPES:
                    self.assertIn('task_type', result.stderr)
                    choices = next(line.rsplit(':', 1)[-1] for line in result.stderr.splitlines()
                                   if TASK_TYPES[0] in line)
                    self.assertEqual({value.strip() for value in choices.split(',')}, set(TASK_TYPES))


class StateMachineScalarTest(SettlementCase):
    def _quoted_machine(self, task_type: str = "ticket-to-pr") -> Path:
        body = self._settlement(task_type).split("state_machine: |\n", 1)[0]
        path = self.tmp / "quoted-machine.yaml"
        path.write_text(body + f"state_machine: {json.dumps(self.machine)}\n")
        return path

    def test_init_refuses_quoted_machine_before_writing_and_allows_correction(self):
        source = self._quoted_machine("triage")
        args = ("session", "init", "quoted-run", "--dir", str(self.session_dir),
                "--settlement-file", str(source), "--prose")
        refused = self._task(*args)
        self.assertEqual(refused.returncode, 1, refused.stderr)
        self.assertIn("  state_machine (1):\n", refused.stderr)
        self.assertIn("must use a literal YAML block", refused.stderr)
        self.assertFalse((self.session_dir / "quoted-run.md").exists())
        validated = self._task("session", "validate", "quoted-run", "--dir", str(self.session_dir),
                               "--settlement-file", str(source), "--prose")
        self.assertEqual(validated.returncode, 1, validated.stderr)
        self.assertIn("state_machine: |", validated.stderr)
        self.assertIn("triage_cutoff", validated.stderr)

        source.write_text(self._settlement("ticket-to-pr"))
        accepted = self._task(*args)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        current = self._task("state", "current", "quoted-run",
                             "--dir", str(self.session_dir), "--prose")
        self.assertEqual(current.returncode, 0, current.stderr)
        self.assertIn("current: clarify", current.stdout)


class TriageCutoffTest(SettlementCase):
    def _one_user_file(self, root: Path) -> Path:
        path = root / ".bootgear" / "config" / "cutoff-one-user.yaml"
        path.parent.mkdir(parents=True)
        path.write_text("cutoff: {}\n")
        return path

    def test_triage_cutoff_refusals(self):
        for case, task_type, extra, status, identifiers in (
            ('missing', 'triage', '', 1, ('triage_cutoff',)),
            ('unknown', 'triage', 'triage_cutoff: strict\n', 1, ('triage_cutoff', 'strict', 'product', 'one-user')),
            ('product', 'triage', 'triage_cutoff: product\n', 0, ()),
            ('wrong-type', 'ticket-to-pr', 'triage_cutoff: product\n', 1, ('triage_cutoff', 'ticket-to-pr')),
            ('grouped', 'ticket-to-pr', 'triage_cutoff: strict\ndebate_mode: sometimes\n', 1,
             ('triage_cutoff', 'ticket-to-pr', 'strict', 'product', 'one-user', 'debate_mode')),
        ):
            with self.subTest(case=case):
                result = self._validate(task_type, extra)
                self.assertEqual(result.returncode, status, result.stderr)
                for identifier in identifiers:
                    self.assertIn(identifier, result.stderr)

    def test_one_user_reads_the_gear_caller_cwd(self):
        self._one_user_file(self.session_dir)
        elsewhere = self.tmp / 'elsewhere'
        elsewhere.mkdir()
        for case, project_file, status in (('session-decoy', False, 1), ('caller-project', True, 0)):
            with self.subTest(case=case):
                if project_file:
                    self._one_user_file(self.project)
                result = self._validate('triage', 'triage_cutoff: one-user\n', cwd=elsewhere,
                                        GEAR_CALLER_CWD=str(self.project))
                self.assertEqual(result.returncode, status, result.stderr)
                if status:
                    self.assertIn('triage_cutoff', result.stderr)
                    self.assertIn('one-user', result.stderr)

    def test_init_applies_the_one_user_check(self):
        settlement = self.tmp / "init-one-user.txt"
        settlement.write_text(self._settlement("triage", "triage_cutoff: one-user\n"))
        args = ("session", "init", "triage-run", "--dir", str(self.session_dir),
                "--settlement-file", str(settlement), "--prose")
        refused = self._task(*args)
        self.assertEqual(refused.returncode, 1, refused.stderr)
        self.assertIn("'one-user' needs", refused.stderr)
        self.assertFalse((self.session_dir / "triage-run.md").exists())
        self._one_user_file(self.project)
        accepted = self._task(*args)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)


class WorkDirTest(SettlementCase):

    def _init(self, run_id: str, task_type: str, extra: str = ""):
        settlement = self.tmp / f"init-{run_id}.txt"
        settlement.write_text(self._settlement(task_type, extra))
        return self._task("session", "init", run_id, "--dir", str(self.session_dir),
                          "--settlement-file", str(settlement), "--prose")

    def test_work_dir_refuses_a_value_that_is_not_an_absolute_path(self):
        for case, value, status in (
            ('missing', None, 1), ('blank', '""', 1), ('relative', 'notes/drafts', 1),
            ('list', '[a, b]', 1), ('home', '"~/notes"', 0),
            ('absolute', json.dumps(str(self.tmp / 'notes')), 0),
        ):
            with self.subTest(case=case):
                result = self._validate('design-doc', '' if value is None else f'work_dir: {value}\n')
                self.assertEqual(result.returncode, status, result.stderr)
                if status:
                    self.assertIn('work_dir', result.stderr)
                    if value is not None:
                        self.assertIn('absolute', result.stderr.splitlines()[-1])
                        self.assertNotIn('required', result.stderr.splitlines()[-1])
                    else:
                        self.assertIn('design-doc', result.stderr)

    def test_init_keeps_a_settled_work_dir(self):
        for case, task_type, extra, status in (
            ('missing', 'design-doc', '', 1),
            ('settled', 'design-doc', 'work_dir: ~/notes\n', 0),
            ('other-type', 'ticket-to-pr', '', 0),
        ):
            with self.subTest(case=case):
                result = self._init(case, task_type, extra)
                self.assertEqual(result.returncode, status, result.stderr)
                path = self.session_dir / f'{case}.md'
                if status:
                    self.assertIn('work_dir', result.stderr)
                    self.assertFalse(path.exists())
                elif extra:
                    self.assertIn('\nwork_dir: ~/notes\n', path.read_text())
                    self.assertEqual(path.read_text().count('work_dir:'), 1)
                else:
                    self.assertNotIn('work_dir:', path.read_text())


if __name__ == "__main__":
    unittest.main()
