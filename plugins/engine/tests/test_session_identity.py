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
        self._init("custom-run")

        registration = self.default_dir / ".active" / "custom-run.json"
        self.assertEqual(json.loads(registration.read_text()),
                         {"session_dir": str(self.custom_dir.resolve())})

    def test_native_identity_initializes_transitions_recalls_and_closes(self):
        native = {"PI_SESSION_ID" if HOST == "pi" else SESSION_ENV: "native-lifecycle"}
        initialized = self._task("session", "init", "--settlement-file", str(self.settlement_file), **native)
        self.assertEqual(initialized.returncode, 0, initialized.stderr)
        recalled = self._task("session", "recall", **native)
        self.assertEqual(recalled.returncode, 0, recalled.stderr)
        self.assertIn("current: clarify", recalled.stdout)
        self.assertTrue((self.default_dir / "native-lifecycle.md").is_file())
        transitioned = self._task("state", "transition", "--to", "succeeded", "--reason", "verified", **native)
        self.assertEqual(transitioned.returncode, 0, transitioned.stderr)
        closed = self._task("session", "close", "--outcome", "succeeded", **native)
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertTrue((self.default_dir / "native-lifecycle.md").read_text().endswith("succeeded\n"))

    def test_custom_session_path_registration_is_removed_when_closed(self):
        self._init("custom-run")
        registration = self.default_dir / ".active" / "custom-run.json"
        transitioned = self._task("state", "transition", "custom-run", "--dir",
                                  str(self.custom_dir), "--to", "failed", "--reason", "test")
        self.assertEqual(transitioned.returncode, 0, transitioned.stderr)
        closed = self._task("session", "close", "custom-run", "--dir", str(self.custom_dir),
                            "--outcome", "failed", "--reason", "test")
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertFalse(registration.exists())

    def test_explicit_positional_id_wins_over_both_environment_ids(self):
        self._init("explicit-id")
        self._init("shared-id")
        self._init("claude-id")

        result = self._read("explicit-id", "--dir", str(self.custom_dir),
                            BOOTGEAR_SESSION_ID="shared-id",
                            CLAUDE_CODE_SESSION_ID="claude-id")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("# session: explicit-id", result.stdout)

    def test_shared_environment_id_is_used_when_positional_id_is_omitted(self):
        self._init("shared-id")
        self._init("claude-id")

        result = self._read("--dir", str(self.custom_dir),
                            BOOTGEAR_SESSION_ID="shared-id",
                            CLAUDE_CODE_SESSION_ID="claude-id")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("# session: shared-id", result.stdout)

    def test_claude_session_variable_alone_gives_the_run_id(self):
        self._init("claude-id")

        result = self._task("state", "current", "--dir", str(self.custom_dir), "--prose",
                            CLAUDE_CODE_SESSION_ID="claude-id")

        if HOST == "pi":
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(clikit.missing_session("<run-id>"), result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("STATE    current: clarify", result.stdout)

    def test_session_and_state_report_a_missing_run_id_without_any_environment_id(self):
        for args in (("session", "read", "--dir", str(self.custom_dir)),
                     ("state", "current", "--dir", str(self.custom_dir))):
            with self.subTest(args=args):
                result = self._task(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(clikit.missing_session("<run-id>"), result.stderr)

    def test_codex_session_variable_alone_gives_the_run_id(self):
        self._init("codex-id")

        result = self._task("state", "current", "--dir", str(self.custom_dir), "--prose",
                            CODEX_SESSION_ID="codex-id")

        if HOST == "pi":
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(clikit.missing_session("<run-id>"), result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("STATE    current: clarify", result.stdout)

    def test_declared_host_picks_its_session_variable(self):
        self._init("claude-id")
        self._init("codex-id")
        self._init("pi-id")

        result = self._read("--dir", str(self.custom_dir),
                            CLAUDE_CODE_SESSION_ID="claude-id", CODEX_SESSION_ID="codex-id", PI_SESSION_ID="pi-id")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"# session: {HOST}-id", result.stdout)

    def test_explicit_positional_form_with_later_operands_still_works(self):
        self._init("positional-id")

        todo = self._task("session", "update-todo", "positional-id", "keep positional",
                          "--dir", str(self.custom_dir), "--prose")
        pitch = self._task("session", "record-pitch", "positional-id", "keep pitch",
                           "--dir", str(self.custom_dir), "--prose")
        self.assertEqual(todo.returncode, 0, todo.stderr)
        self.assertEqual(pitch.returncode, 0, pitch.stderr)

        todo_read = self._read("positional-id", "--dir", str(self.custom_dir),
                               "--section", "todos")
        pitch_read = self._read("positional-id", "--dir", str(self.custom_dir),
                                "--section", "pitches")
        self.assertIn("keep positional", todo_read.stdout)
        self.assertIn("keep pitch", pitch_read.stdout)

    def test_environment_id_with_later_operands_uses_named_options(self):
        self._init("implicit-id")
        todo = self._task("session", "update-todo", "--text", "from environment",
                          "--dir", str(self.custom_dir), "--prose",
                          BOOTGEAR_SESSION_ID="implicit-id")
        pitch = self._task("session", "record-pitch", "--text", "from environment",
                           "--dir", str(self.custom_dir), "--prose",
                           BOOTGEAR_SESSION_ID="implicit-id")
        self.assertEqual(todo.returncode, 0, todo.stderr)
        self.assertEqual(pitch.returncode, 0, pitch.stderr)

        closed_dir = self._init("implicit-close")
        moved = self._task("state", "transition", "implicit-close", "--dir", str(closed_dir),
                           "--to", "succeeded", "--reason", "done", "--prose")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        closed = self._task("session", "close", "--outcome", "succeeded",
                            "--dir", str(closed_dir), "--prose",
                            BOOTGEAR_SESSION_ID="implicit-close")
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertTrue((closed_dir / "implicit-close.md").read_text().endswith("succeeded\n"))

    def test_next_commands_omit_default_dir_and_keep_custom_dir(self):
        for default_dir in (True, False):
            with self.subTest(default_dir=default_dir):
                directory = self._init(f"next-{default_dir}", default_dir=default_dir)
                dir_args = [] if default_dir else ["--dir", str(directory)]
                self._task("session", "record-decision", f"next-{default_dir}", *dir_args,
                           "--mode", "debate", "--question", "q1",
                           "--summary", "round 0, party 'main-agent': scope", "--prose")
                decision = self._task("session", "record-decision", f"next-{default_dir}",
                                      *dir_args, "--mode", "scope-settled", "--question", "q1",
                                      "--summary", "scope_settled: topic and cutoff", "--prose")
                self.assertEqual(decision.returncode, 0, decision.stderr)
                decision_next = decision.stdout.strip().splitlines()[-1]
                self.assertIn("session record-decision next-", decision_next)

                state_id = f"state-{default_dir}"
                self._init(state_id, default_dir=default_dir)
                moved = self._task("state", "transition", state_id, *dir_args,
                                   "--to", "succeeded", "--reason", "done", "--prose")
                self.assertEqual(moved.returncode, 0, moved.stderr)
                current = self._task("state", "current", state_id, *dir_args, "--prose")
                self.assertEqual(current.returncode, 0, current.stderr)
                state_next = current.stdout.strip().splitlines()[-1]
                self.assertIn(f"session close {state_id}", state_next)

                for command in (decision_next, state_next):
                    if default_dir:
                        self.assertNotIn("--dir", command)
                    else:
                        self.assertIn(f"--dir {directory}", command)

    def test_missing_operands_name_their_options(self):
        self._init("operand-id")
        for args, message in ((("session", "update-todo"), "missing text — pass --text <text>"),
                              (("session", "record-pitch"), "missing text — pass --text <text>"),
                              (("session", "close"), "missing outcome — pass --outcome succeeded|failed")):
            with self.subTest(args=args):
                result = self._task(*args, "--dir", str(self.custom_dir), "--prose",
                                    **{SESSION_ENV: "operand-id"})
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stderr.strip().splitlines()[-1], message)

    def test_text_in_the_run_id_slot_names_the_text_option(self):
        self._init("text-id")
        for command in ("update-todo", "record-pitch"):
            with self.subTest(command=command):
                result = self._task("session", command, "my todo", "--dir", str(self.custom_dir),
                                    "--prose", **{SESSION_ENV: "text-id"})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("invalid run-id 'my todo'", result.stderr)
                self.assertIn("pass text with --text <text>", result.stderr)

    def test_empty_positional_id_reads_the_environment_id(self):
        self._init("environment-id")

        result = self._read("", "--dir", str(self.custom_dir), **{SESSION_ENV: "environment-id"})

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("# session: environment-id", result.stdout)

    def test_word_in_the_run_id_slot_beside_the_environment_ledger_names_the_text_option(self):
        self._init("word-id")
        for command in ("update-todo", "record-pitch"):
            with self.subTest(command=command):
                result = self._task("session", command, "lint", "--dir", str(self.custom_dir),
                                    "--prose", **{SESSION_ENV: "word-id"})
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(result.stderr.strip().splitlines()[-1].endswith(
                    "lint.md — run `init` first; pass text with --text <text>"), result.stderr)

    def test_unknown_run_id_without_an_environment_ledger_gives_no_text_hint(self):
        result = self._task("session", "update-todo", "lint", "--dir", str(self.custom_dir),
                            "--prose", **{SESSION_ENV: "absent-id"})
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr.strip().splitlines()[-1].endswith(
            "lint.md — run `init` first"), result.stderr)

    def test_positional_text_help_says_it_needs_an_explicit_run_id(self):
        for command in ("update-todo", "record-pitch"):
            with self.subTest(command=command):
                result = self._task("session", command, "--help")
                self.assertEqual(result.returncode, 0, result.stderr)
                usage = " ".join(result.stdout.split())
                self.assertEqual(usage.count("only after an explicit run_id; otherwise use --text"), 1,
                                 usage)

    def test_next_commands_omit_the_environment_run_id(self):
        for default_dir in (True, False):
            with self.subTest(default_dir=default_dir):
                run_id = f"env-{default_dir}"
                directory = self._init(run_id, default_dir=default_dir)
                dir_args = [] if default_dir else ["--dir", str(directory)]
                moved = self._task("state", "transition", *dir_args, "--to", "succeeded",
                                   "--reason", "done", "--prose", **{SESSION_ENV: run_id})
                self.assertEqual(moved.returncode, 0, moved.stderr)
                state_next = moved.stdout.strip().splitlines()[-1]
                dir_part = "" if default_dir else f" --dir {directory}"
                self.assertTrue(state_next.endswith(f" session close{dir_part} --outcome succeeded"),
                                state_next)

                closed = self._task("session", "close", *state_next.split(" session close", 1)[1].split(),
                                    "--prose", **{SESSION_ENV: run_id})
                self.assertEqual(closed.returncode, 0, closed.stderr)


if __name__ == "__main__":
    unittest.main()
