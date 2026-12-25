"""CLI-level tests for a node's `reminder.leave_check` program gate.

Drives the registered Gear command against scratch ledgers. The check
program is a scratch shell script found through PATH.
"""
import os
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from gear_commands import HOST
from settlement_fixture import valid_settlement
from state_validate_fixture import validate_reminder

PLUGIN_DIR = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = PLUGIN_DIR.parents[1]

GEAR = REPOSITORY_ROOT / "plugins" / "cli" / "bin" / "gear"
TASK_COMMAND = [str(GEAR), "--host", HOST, "engine", "task"]
PROGRAM = "engine-test-leave-check"


def _machine(program=PROGRAM):
    return f"""\
name: gated
nodes:
  clarify:
    next: [gate]
  gate:
    reminder:
      leave: "The check passed."
      leave_check: [{program}, "{{slate}}", --dir, "{{converge_dir}}"]
    next: [done]
  done:
    next: [succeeded]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""


# Records its argv one per line (and its output mode beside it), prints
# CHECK_LINES numbered lines, then sleeps CHECK_SLEEP seconds (in a child, so
# a timeout must kill the group) and exits CHECK_EXIT.
CHECK_SCRIPT = """\
#!/bin/sh
: > "$CHECK_ARGV_FILE"
printf '%s' "${BOOTGEAR_OUTPUT:-}" > "$CHECK_ARGV_FILE.mode"
printf '%s|%s|%s' "${CLAUDE_CODE_SESSION_ID:-}" "${CODEX_SESSION_ID:-}" "${PI_SESSION_ID:-}" > "$CHECK_ARGV_FILE.session"
for a in "$@"; do printf '%s\\n' "$a" >> "$CHECK_ARGV_FILE"; done
i=1
while [ "$i" -le "${CHECK_LINES:-0}" ]; do echo "line $i"; i=$((i + 1)); done
echo "to stderr" >&2
if [ -n "${CHECK_SLEEP:-}" ]; then sleep "$CHECK_SLEEP"; fi
exit "${CHECK_EXIT:-0}"
"""


def _write_program(directory: Path, name: str, body: str = CHECK_SCRIPT) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class LeaveCheckSchemaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="engine-leave-check-schema-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _validate(self, reminder_lines):
        return validate_reminder(self.tmp, TASK_COMMAND, reminder_lines)

    def test_invalid_values_are_each_listed(self):
        cases = (
            ("leave_check: []", ("`reminder.leave_check`", "list")),
            ("leave_check: converge", ("`reminder.leave_check`", "list")),
            ('leave_check: [converge, ""]', ("reminder.leave_check[1]", "non-empty")),
            ("leave_check: [converge, 3]", ("reminder.leave_check[1]", "non-empty")),
            ('leave_check: [converge, "{Slate}"]', ("reminder.leave_check[1]", "{Slate}")),
            ('leave_check: [converge, "{a-b}"]', ("reminder.leave_check[1]", "{a-b}")),
            ('leave_check: [converge, "{slate"]', ("reminder.leave_check[1]", "{slate")),
            ('leave_check: [converge, "x}"]', ("reminder.leave_check[1]", "x}")),
        )
        cases = (*cases, ("leave_check: [converge, gate]", ("`reminder.leave_check`", "`reminder.leave`")))
        for line, identifiers in cases:
            with self.subTest(line=line):
                result = self._validate([line] if line == "leave_check: [converge, gate]" else ['leave: "done"', line])
                self.assertEqual(result.returncode, 1, result.stdout)
                for identifier in identifiers:
                    self.assertIn(identifier, result.stdout)


class _LeaveCheckLedger(unittest.TestCase):
    task_command = TASK_COMMAND

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="engine-leave-check-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.session_dir = self.tmp / "session"
        self.session_dir.mkdir()
        self.bin_dir = self.tmp / "bin"
        _write_program(self.bin_dir, PROGRAM)
        self.argv_file = self.tmp / "argv.txt"
        self.env = {
            **os.environ,
            "PATH": f"{self.bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "CHECK_ARGV_FILE": str(self.argv_file),
            "BOOTGEAR_OUTPUT": "prose",
        }
        for key in ("CHECK_EXIT", "CHECK_SLEEP", "CHECK_LINES",
                    "ENGINE_LEAVE_CHECK_TIMEOUT", "PLUGIN_ROOT"):
            self.env.pop(key, None)
        self.run_id = "test-run"
        self.ledger = self.session_dir / f"{self.run_id}.md"

    def _init(self, machine=None):
        settlement = self.tmp / "settlement.txt"
        settlement.write_text(valid_settlement(machine or _machine()))
        result = self._task("session", "init", self.run_id,
                            "--settlement-file", str(settlement))
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self._move("gate")
        self.assertEqual(result.returncode, 0, result.stderr)

    def _task(self, *args, **env):
        return subprocess.run(
            [*self.task_command, *args, "--dir", str(self.session_dir)],
            capture_output=True, text=True, check=False,
            env={**self.env, **env},
        )

    def _move(self, dest, *extra, **env):
        return self._task("state", "transition", self.run_id, "--to", dest,
                          "--reason", f"to {dest}", *extra, **env)

    def _leave(self, *extra, dest="done", **env):
        return self._move(dest, "--confirm-leave", *extra, **env)

    def _assert_refused_unchanged(self, *extra, dest="done", confirm=True, **env):
        before = self.ledger.read_bytes()
        if confirm:
            result = self._leave(*extra, dest=dest, **env)
        else:
            result = self._move(dest, *extra, **env)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.ledger.read_bytes(), before)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def _log_lines(self):
        return [line for line in self.ledger.read_text().splitlines()
                if line.startswith("- ")]


class LeaveCheckTransitionTest(_LeaveCheckLedger):
    def test_pass_substitutes_args_without_a_shell_and_logs_the_argv(self):
        self._init()
        slate = "slate one; $(echo pwned) `id`"
        result = self._leave("--leave-arg", f"slate={slate}",
                             "--leave-arg", "converge_dir=/abs/dir")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv_file.read_text().splitlines(),
                         [slate, "--dir", "/abs/dir"])
        resolved = shutil.which(PROGRAM, path=self.env["PATH"])
        self.assertTrue(self._log_lines()[-1].endswith(
            f"gate -> done (to done) [leave_check exit 0: {resolved} {slate} "
            f"--dir /abs/dir]"), self._log_lines()[-1])
        self.assertIn("current: done", self.ledger.read_text())

    def test_check_prints_prose_whatever_the_callers_mode(self):
        self._init()
        result = self._leave("--leave-arg", "slate=s", "--leave-arg", "converge_dir=/d",
                             BOOTGEAR_OUTPUT="json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(f"{self.argv_file}.mode").read_text(), "prose")

    def test_nonzero_exit_is_refused_quoting_the_last_40_lines(self):
        self._init()
        for status in ('1', '3'):
            with self.subTest(exit=status):
                result = self._assert_refused_unchanged(
                    '--leave-arg', 'slate=s', '--leave-arg', 'converge_dir=/d',
                    CHECK_EXIT=status, CHECK_LINES='50')
                self.assertIn(f"'gate' leave_check exited {status}", result.stderr)
                self.assertIn('line 50', result.stderr)
                self.assertIn('line 12', result.stderr)
                self.assertNotIn('line 11\n', result.stderr)
                self.assertIn('to stderr', result.stderr)

    def test_timeout_is_refused(self):
        self._init()
        started = time.monotonic()
        result = self._assert_refused_unchanged(
            "--leave-arg", "slate=s", "--leave-arg", "converge_dir=/d",
            CHECK_SLEEP="30", CHECK_LINES="1", ENGINE_LEAVE_CHECK_TIMEOUT="1")
        self.assertLess(time.monotonic() - started, 20)
        self.assertIn("'gate' leave_check timed out after 1s", result.stderr)
        self.assertIn("line 1", result.stderr)

    def test_missing_program_is_refused_without_a_traceback(self):
        self._init(_machine(program="engine-no-such-leave-check-program"))
        result = self._assert_refused_unchanged(
            "--leave-arg", "slate=s", "--leave-arg", "converge_dir=/d")
        self.assertIn("leave_check program 'engine-no-such-leave-check-program' "
                      "not found — install the plugin that provides it",
                      result.stderr)

    def test_missing_extra_and_empty_args_are_refused(self):
        self._init()
        cases = {
                ("--leave-arg", "slate=", "--leave-arg", "other=x"):
                    "3 problem(s) found",
            ("--leave-arg", "slate=s"):
                "placeholder '{converge_dir}' has no --leave-arg converge_dir=<value>",
            ("--leave-arg", "slate=s", "--leave-arg", "converge_dir=/d",
             "--leave-arg", "other=x"):
                "--leave-arg 'other' matches no placeholder",
            ("--leave-arg", "slate=", "--leave-arg", "converge_dir=/d"):
                "--leave-arg 'slate' has an empty value",
            ("--leave-arg", "slate", "--leave-arg", "converge_dir=/d"):
                "--leave-arg 'slate' is not name=value",
            ("--leave-arg", "slate=--help", "--leave-arg", "converge_dir=/d"):
                "--leave-arg 'slate' starts with '-'",
        }
        for extra, expected in cases.items():
            with self.subTest(extra=extra):
                result = self._assert_refused_unchanged(*extra)
                self.assertIn(expected, result.stderr)
                self.assertFalse(self.argv_file.exists())

    def test_leave_arg_on_a_node_without_leave_check_is_refused(self):
        self._init()
        self.assertEqual(self._leave("--leave-arg", "slate=s",
                                     "--leave-arg", "converge_dir=/d").returncode, 0)
        result = self._assert_refused_unchanged("--leave-arg", "slate=s",
                                                dest="succeeded", confirm=False)
        self.assertIn("has no leave_check", result.stderr)

    def test_failed_is_legal_without_the_check(self):
        self._init()
        result = self._move("failed", CHECK_EXIT="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.argv_file.exists())
        self.assertIn("current: failed", self.ledger.read_text())
        self.assertNotIn("[leave_check", self._log_lines()[-1])

    def test_passing_check_without_confirm_leave_is_refused(self):
        self._init()
        result = self._assert_refused_unchanged(
            "--leave-arg", "slate=s", "--leave-arg", "converge_dir=/d",
            confirm=False)
        self.assertIn("Pass --confirm-leave", result.stderr)


def _exit_machine(program=PROGRAM):
    return f"""\
name: gated
nodes:
  clarify:
    next: [gate]
  gate:
    reminder:
      leave: "The check passed."
      exit_checks:
        done:
          argv: [{program}, "{{slate}}", --dir, "{{converge_dir}}"]
          on_refuse: retry
      branches:
        done: "The check passed."
        retry: "The check refused."
    next: [done, retry]
  retry:
    max_visits: 1
    reminder:
      do: "Fix the refused check."
      branches:
        gate: "The fix is ready."
    next: [gate]
  done:
    next: [succeeded]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""


class ExitCheckTransitionTest(_LeaveCheckLedger):
    def _init_exit(self, machine=None):
        settlement = self.tmp / "settlement.txt"
        settlement.write_text(valid_settlement(machine or _exit_machine()))
        result = self._task("session", "init", self.run_id,
                            "--settlement-file", str(settlement))
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self._move("gate")
        self.assertEqual(result.returncode, 0, result.stderr)

    def _leave_named(self, **env):
        return self._leave("--leave-arg", "slate=s1", "--leave-arg", "converge_dir=/abs/dir",
                           **env)

    def _refuse(self):
        return self._leave_named(CHECK_EXIT="1", CHECK_LINES="2")

    def test_named_exit_runs_its_check_and_passes(self):
        self._init_exit()
        result = self._leave_named()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv_file.read_text().splitlines(), ["s1", "--dir", "/abs/dir"])
        self.assertIn("current: done", self.ledger.read_text())

    def test_other_exit_runs_no_check(self):
        self._init_exit()
        self.argv_file.unlink(missing_ok=True)
        result = self._move("retry", "--confirm-leave")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.argv_file.exists())
        self.assertIn("current: retry", self.ledger.read_text())

    def test_refused_named_exit_routes_to_its_fallback(self):
        for capped in (True, False):
            with self.subTest(capped=capped):
                self.run_id = f'fallback-{capped}'
                self.ledger = self.session_dir / f'{self.run_id}.md'
                self.argv_file.unlink(missing_ok=True)
                machine = _exit_machine()
                if not capped:
                    machine = machine.replace('    max_visits: 1\n', '')
                self._init_exit(machine)
                result = self._refuse()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('current: retry', self.ledger.read_text())
                self.assertIn("gate -> retry (to done; 'gate' leave_check exited 1", self._log_lines()[-1])
                self.assertIn('REFUSED', result.stdout)
                self.assertIn('| line 2', result.stdout)
                self.assertNotIn('max_visits', result.stderr)

    def test_refused_exit_without_fallback_stops_the_run(self):
        self._init_exit(_exit_machine().replace("          on_refuse: retry\n", ""))
        before = self.ledger.read_bytes()
        result = self._refuse()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("'gate' leave_check exited 1", result.stderr)
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_refusal_into_a_spent_fallback_is_refused(self):
        self._init_exit()
        self.assertEqual(self._refuse().returncode, 0)
        self.assertEqual(self._move("gate").returncode, 0)
        before = self.ledger.read_bytes()
        result = self._refuse()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("fallback 'retry' has max_visits: 1", result.stderr)
        self.assertEqual(self.ledger.read_bytes(), before)


def _session_dir_machine(kind):
    check = f'[{PROGRAM}, --dir, "{{session_dir}}"]'
    if kind == "leave_check":
        reminder = f'leave: "ok"\n      leave_check: {check}'
        nexts = "[done]"
        other = ""
    else:
        reminder = f'leave: "ok"\n      exit_checks:\n        done:\n          argv: {check}'
        nexts = "[done, other]"
        other = "  other:\n    next: [succeeded]\n"
    return f"""\
name: gated
nodes:
  clarify:
    next: [gate]
  gate:
    reminder:
      {reminder}
    next: {nexts}
  done:
    next: [succeeded]
{other}  succeeded:
    terminal: true
  failed:
    terminal: true
"""


class SessionDirPlaceholderTest(_LeaveCheckLedger):
    """`{session_dir}` is filled by the engine, like `{task_folder}`."""

    def _init_kind(self, kind):
        self._init(_session_dir_machine(kind))

    def _check_receives_session_dir(self, kind):
        variable = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_SESSION_ID", "pi": "PI_SESSION_ID"}[HOST]
        self._init_kind(kind)
        result = self._leave(**{variable: "host-session-7"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv_file.read_text().splitlines(),
                         ["--dir", str(self.session_dir.resolve())])
        values = Path(f"{self.argv_file}.session").read_text().split("|")
        self.assertEqual(values[("claude", "codex", "pi").index(HOST)], "host-session-7")

    def _caller_leave_arg_is_refused(self, kind):
        self._init_kind(kind)
        result = self._assert_refused_unchanged(
            "--leave-arg", "session_dir=x", "--leave-arg", "other=y")
        self.assertIn("2 problem(s) found", result.stderr)
        self.assertIn("session_dir is reserved; omit the caller override", result.stderr)
        self.assertIn("--leave-arg 'other' matches no placeholder", result.stderr)
        self.assertNotIn("'session_dir' matches no placeholder", result.stderr)
        self.assertFalse(self.argv_file.exists())

    def test_leave_check_receives_the_session_dir_and_host_session_variable(self):
        for kind in ('leave_check', 'exit_checks'):
            with self.subTest(kind=kind):
                self.run_id = kind
                self.ledger = self.session_dir / f'{self.run_id}.md'
                self.argv_file.unlink(missing_ok=True)
                self._check_receives_session_dir(kind)

    def test_caller_leave_arg_is_refused_for_a_leave_check(self):
        for kind in ('leave_check', 'exit_checks'):
            with self.subTest(kind=kind):
                self.run_id = kind
                self.ledger = self.session_dir / f'{self.run_id}.md'
                self.argv_file.unlink(missing_ok=True)
                self._caller_leave_arg_is_refused(kind)


class ExitChecksSchemaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="engine-exit-checks-schema-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _validate(self, reminder_lines, nexts=("succeeded",)):
        return validate_reminder(self.tmp, TASK_COMMAND, reminder_lines, nexts)

    def test_valid_forms_pass(self):
        cases = {
            "single exit leave_check": (['leave: "done"', 'leave_check: [converge, gate, "{slate}", --dir, "{converge_dir}"]'],
                                        ("succeeded",)),
            "named exit with fallback": (
                ['leave: "done"',
                 "exit_checks: {succeeded: {argv: [converge, gate], on_refuse: retry}}"],
                ("succeeded", "retry")),
        }
        for kind in ('leave_check', 'exit_checks'):
            check = 'leave_check: [converge, gate, "{session_dir}"]' if kind == 'leave_check' else 'exit_checks: {succeeded: {argv: [converge, gate, "{session_dir}"]}}'
            cases[f'{kind} session directory'] = (['leave: "done"', check], ('succeeded',))
        for label, (lines, nexts) in cases.items():
            with self.subTest(case=label):
                result = self._validate(lines, nexts)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_invalid_forms_are_refused(self):
        cases = {
            "leave_check on a node with two exits": (
                ['leave: "done"', "leave_check: [converge, gate]"], ("succeeded", "retry"),
                ("reminder.leave_check", "reminder.exit_checks")),
            "exit named outside next": (
                ['leave: "done"', "exit_checks: {nowhere: {argv: [converge]}}"], ("succeeded",),
                ("reminder.exit_checks", "nowhere", "next")),
            "fallback outside next": (
                ['leave: "done"', "exit_checks: {succeeded: {argv: [converge], on_refuse: retry}}"],
                ("succeeded",), ("on_refuse", "retry")),
            "exit_checks without leave": (
                ["exit_checks: {succeeded: {argv: [converge]}}"], ("succeeded",),
                ("reminder.exit_checks", "`reminder.leave`")),
            "empty argv and unknown key": (
                ['leave: "done"', "exit_checks: {succeeded: {argv: [], timeout: 3}}"],
                ("succeeded",), ("reminder.exit_checks.succeeded.argv", "timeout")),
            "both keys": (
                ['leave: "done"', "leave_check: [converge, gate]",
                 "exit_checks: {succeeded: {argv: [converge]}}"], ("succeeded",),
                ("reminder.leave_check", "reminder.exit_checks", "cannot", "both")),
            "bad placeholder": (
                ['leave: "done"', 'exit_checks: {succeeded: {argv: [converge, "{Slate}"]}}'],
                ("succeeded",), ("reminder.leave_check[1]", "{Slate}")),
            "fallback is the checked exit": (
                ['leave: "done"',
                 "exit_checks: {succeeded: {argv: [converge], on_refuse: succeeded}}"],
                ("succeeded", "retry"), ("reminder.exit_checks.succeeded.on_refuse",)),
            "fallback is another gated exit": (
                ['leave: "done"',
                 ("exit_checks: {succeeded: {argv: [converge], on_refuse: retry}, "
                  "retry: {argv: [converge]}}")],
                ("succeeded", "retry"), ("on_refuse", "retry", "own", "exit check")),
            "list-valued on_refuse is refused, not a crash": (
                ['leave: "done"',
                 "exit_checks: {succeeded: {argv: [converge], on_refuse: [retry]}}"],
                ("succeeded", "retry"), ("on_refuse", "retry", "next")),
        }
        for label, (lines, nexts, identifiers) in cases.items():
            with self.subTest(case=label):
                result = self._validate(lines, nexts)
                self.assertEqual(result.returncode, 1, result.stdout)
                for identifier in identifiers:
                    self.assertIn(identifier, result.stdout)


if __name__ == "__main__":
    unittest.main()
