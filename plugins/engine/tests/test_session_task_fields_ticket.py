import json
import shlex
from pathlib import Path

import yaml
from session_task_fields_test_support import (
    BODY,
    LEAVE_MACHINE,
    TICKET_WRITING,
    LedgerCase,
)


class TicketPathTest(LedgerCase):

    def test_stored_ticket_path_refusals(self):
        for case, kind, stored, status, problems in (
            ('missing', 'ticket-writing', None, 0, ()),
            ('canonical', 'ticket-writing', 'canonical', 0, ()),
            ('foreign-absolute', 'ticket-writing', str(self.tmp / 'elsewhere/issue.md'), 1, ('must equal',)),
            ('wrong-task', 'ticket-to-pr', 'drafts/issue.md', 1,
             ('ticket_path', 'ticket-to-pr', 'must be an absolute path', 'must equal')),
        ):
            with self.subTest(case=case):
                value = str(self._ticket(case)) if stored == 'canonical' else stored
                extra = '' if value is None else f'ticket_path: {json.dumps(value)}'
                self._ledger(case, kind, extra)
                result = self._validate_ledger(case)
                self.assertEqual(result.returncode, status, result.stderr)
                for problem in problems:
                    self.assertIn(problem, result.stderr)

    def test_init_and_validate_refuse_a_ticket_path_in_the_settlement(self):
        for field, value in (
            ('ticket_path', str(self._ticket('tw-run'))),
            ('owned_artifacts', [str(self._ticket('tw-run'))]),
        ):
            with self.subTest(field=field):
                stored = f'{field}: {json.dumps(value)}\n'
                for command in ('init', 'validate'):
                    with self.subTest(command=command):
                        result = (self._init('tw-run', 'ticket-writing', stored) if command == 'init'
                                  else self._validate('ticket-writing', stored))
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn(field, result.stderr)
                        self.assertIn('is written only by `session write-ticket`', result.stderr)
                        self.assertFalse((self.session_dir / 'tw-run.md').exists())


class WriteTicketTest(LedgerCase):
    def _ticket_run(self, run_id: str = "tw-run") -> Path:
        ledger = self._ledger(run_id, "ticket-writing")
        moved = self._task("state", "transition", run_id, "--dir", str(self.session_dir),
                           "--to", "ticket", "--reason", "draft the body", "--prose")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        return ledger

    def _write(self, run_id: str, body: str, *flags: str):
        body_file = self.tmp / f"body-{run_id}.md"
        body_file.write_text(body)
        return self._task("session", "write-ticket", run_id, "--dir", str(self.session_dir),
                          "--body-file", str(body_file), "--prose", *flags)

    def _stored(self, run_id: str) -> dict:
        text = (self.session_dir / f"{run_id}.md").read_text()
        return yaml.safe_load(text.split("## settlement\n", 1)[1].split("\n## decisions\n", 1)[0])

    def _last_line(self, stream: str) -> str:
        return stream.strip().splitlines()[-1].strip()

    def test_project_template_controls_drafts_and_rewrites(self):
        (self.project / '.git').mkdir()
        template = self.project / '.github/ISSUE_TEMPLATE/ticket.md'
        template.parent.mkdir(parents=True)
        template.write_text('---\nname: Ticket\n---\n<!-- ## Hidden -->\n## Context\n'
                            '<!-- Rename this heading to `Parent Story` for a story. -->\n'
                            '## TL;DR\n## Scope\n## Acceptance Criteria\n## Details\n'
                            '<!-- Optional sections. Keep one only when it has content. -->\n## Outcome\n')
        nested = self.project / 'nested'
        nested.mkdir()
        self._ticket_run()
        body = '## Context\nA gap.\n## TL;DR\n- Close it.\n## Scope\nHere.\n## Acceptance Criteria\n- Works.\n## Details\nNone.\n'
        source = self.tmp / 'nested-body.md'
        for heading in ('Context', 'Parent Story'):
            with self.subTest(heading=heading):
                text = body.replace('## Context', f'## {heading}')
                source.write_text(text)
                result = self._task('session', 'write-ticket', 'tw-run', '--dir', str(self.session_dir),
                                    '--body-file', str(source), cwd=nested)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self._ticket('tw-run').read_text(), text)

    def test_write_creates_the_body_and_records_ownership(self):
        self._ticket_run()
        ticket = self._ticket('tw-run')
        for action, text in (('created', BODY), ('rewritten', BODY.replace('drops rows', 'drops the last row'))):
            with self.subTest(action=action):
                result = self._write('tw-run', text)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(ticket.read_text(), text)
                stored = self._stored('tw-run')
                self.assertEqual(stored['ticket_path'], str(ticket))
                self.assertEqual(stored['owned_artifacts'], [str(ticket)])
                self.assertEqual(result.stdout.splitlines()[0], f'TICKET   {action} {ticket}')
                self.assertIn('next: ', result.stdout)
                self.assertIn('state transition tw-run', result.stdout)
                self.assertIn('--to ticket-review', result.stdout)
                validated = self._validate_ledger('tw-run')
                self.assertEqual(validated.returncode, 0, validated.stderr)

    def test_unowned_body_is_refused_and_left_unchanged(self):
        ledger = self._ticket_run()
        ticket = self._ticket("tw-run")
        ticket.parent.mkdir()
        ticket.write_text("written by a host tool\n")
        before = ledger.read_text()
        result = self._write("tw-run", BODY)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("this run does not own it", self._last_line(result.stderr))
        self.assertEqual(ticket.read_text(), "written by a host tool\n")
        self.assertEqual(ledger.read_text(), before)

    def test_body_missing_a_heading_is_refused_and_not_written(self):
        incomplete = BODY.replace('## Verification notes\n', 'Verification notes\n')
        mixed = BODY.replace('## Problem', '# problem').replace('## Outcome', '### OUTCOME').replace(
            '## Acceptance criteria', '###### Acceptance Criteria')
        for case, text, body_option, status, problems in (
            ('one-heading', incomplete, True, 1, ('Verification notes',)),
            ('two-headings', incomplete.replace('## Scope\n', '## Scope of work\n'), True, 1,
             ('Scope', 'Verification notes')),
            ('mixed-headings', mixed, True, 0, ()),
            ('unreadable', None, True, 1, ('cannot read --body-file',)),
            ('missing-option', None, False, 2, ('--body-file',)),
        ):
            with self.subTest(case=case):
                ledger = self._ticket_run(case)
                before = ledger.read_bytes()
                source = self.tmp / f'{case}.txt'
                if text is not None:
                    source.write_text(text)
                flags = ('--body-file', str(source)) if body_option else ()
                result = self._task('session', 'write-ticket', case, '--dir', str(self.session_dir),
                                    *flags, '--prose')
                self.assertEqual(result.returncode, status, result.stderr)
                for problem in problems:
                    self.assertIn(problem, result.stderr)
                if status:
                    self.assertFalse(self._ticket(case).exists())
                    self.assertEqual(ledger.read_bytes(), before)
                else:
                    self.assertEqual(self._ticket(case).read_text(), text)

    def test_other_task_types_are_refused(self):
        self._ledger("pr-run", "ticket-to-pr")
        result = self._write("pr-run", BODY)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("only a ticket-writing run has one, not 'ticket-to-pr'",
                      self._last_line(result.stderr))
        self.assertFalse(self._ticket("pr-run").parent.exists())

    def test_init_force_refuses_a_ledger_after_a_write(self):
        ledger = self._ticket_run()
        self.assertEqual(self._write("tw-run", BODY).returncode, 0)
        before = ledger.read_text()
        result = self._init("tw-run", "ticket-writing", "", "--force")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("lists owned artifacts", self._last_line(result.stderr))
        self.assertEqual(ledger.read_text(), before)


class WriteTicketNextStepTest(LedgerCase):
    """The `next:` line that `session write-ticket` prints runs as printed once
    the node's leave condition holds."""

    def _next_after_write(self, *nodes: str, run_id="tw-run") -> str:
        self._ledger(run_id, "ticket-writing")
        for node in nodes:
            moved = self._task("state", "transition", run_id, "--dir", str(self.session_dir),
                               "--to", node, "--reason", f"enter {node}", "--confirm-leave",
                               "--prose")
            self.assertEqual(moved.returncode, 0, moved.stderr)
        body_file = self.tmp / "body.md"
        body_file.write_text(BODY + "\n## Open interpretations\nNone.\n")
        written = self._task("session", "write-ticket", run_id, "--dir", str(self.session_dir),
                             "--body-file", str(body_file), "--prose")
        self.assertEqual(written.returncode, 0, written.stderr)
        last = written.stdout.strip().splitlines()[-1]
        self.assertTrue(last.startswith("next: "), written.stdout)
        return last.removeprefix("next: ")

    def _run_printed(self, command: str):
        argv = shlex.split(command)
        self.assertEqual(argv[:len(self.task_command)], self.task_command)
        args = argv[len(self.task_command):]
        return self._task(*("the body is written" if arg == "<why>" else arg for arg in args))

    def test_next_step_runs_on_the_ticket_writing_machine(self):
        for case, machine, nodes, confirm, expected in (
            ('ticket-writing', TICKET_WRITING.read_text(), ('inspect', 'ticket'), False, 'STATE    current: ticket'),
            ('leave-gated', LEAVE_MACHINE, ('ticket',), True, 'STATE    ticket -> ticket-review'),
        ):
            with self.subTest(case=case):
                self.machine = machine
                command = self._next_after_write(*nodes, run_id=case)
                self.assertEqual('--confirm-leave' in command, confirm)
                followed = self._run_printed(command)
                self.assertEqual(followed.returncode, 0, f'{command}\n{followed.stderr}')
                self.assertIn(expected, followed.stdout)


class OwnedArtifactsTest(LedgerCase):
    def test_stored_owned_artifacts_must_be_a_list_of_absolute_paths(self):
        for case, value, status in (
            ('relative', '[drafts/issue.md]', 1),
            ('empty', '[]', 0),
            ('absolute', json.dumps([str(self._ticket('tw-run'))]), 0),
        ):
            with self.subTest(case=case):
                self._ledger(case, 'ticket-writing', f'owned_artifacts: {value}')
                result = self._validate_ledger(case)
                self.assertEqual(result.returncode, status, result.stderr)
                if status:
                    self.assertIn('owned_artifacts', result.stderr)
                    self.assertIn('must be a list of absolute paths', result.stderr)

    def test_init_force_overwrites_a_ledger_that_owns_nothing(self):
        for stored in ("", "owned_artifacts: []"):
            with self.subTest(stored=stored):
                (self.session_dir / "tw-run.md").unlink(missing_ok=True)
                self._ledger("tw-run", "ticket-writing", stored)
                result = self._init("tw-run", "ticket-writing", "", "--force")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("owned_artifacts", (self.session_dir / "tw-run.md").read_text())
