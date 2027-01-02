import json
import shlex
import subprocess

from cli_output_test_support import SETTLEMENT, CliOutputTestCase, _env


class CliOutputTest(CliOutputTestCase):
    def test_overall_reading_decision_and_grouped_invalid_rows(self):
        source = self.tmp / "reading-input.json"
        source.write_text(json.dumps({"request": "Read state.", "reading": "Read state.", "interpretations": []}))
        record = ("reading", "record", self.run_id, "--dir", str(self.session_dir), "--input", str(source), "--json")
        self.assertEqual(self._reading_task(*record, BOOTGEAR_COORDINATION_PARTICIPANT="reader").returncode, 0)
        path = self.session_dir / f"{self.run_id}.readings.json"
        before = path.read_bytes()
        source.write_text(json.dumps({"reading": "Delete state.", "interpretations": [], "choices": []}))
        compare = ("reading", "compare", self.run_id, "--dir", str(self.session_dir), "--input", str(source), "--json")
        refused = self._reading_task(*compare, BOOTGEAR_COORDINATION_PARTICIPANT=":host")
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(path.read_bytes(), before)
        source.write_text(json.dumps({"reading": "Read state.", "interpretations": [{}, {}], "overall": "equal", "choices": [{}, {}]}))
        refused = self._reading_task(*compare, BOOTGEAR_COORDINATION_PARTICIPANT=":host")
        for label in ("interpretations[0]", "interpretations[1]", "choices[0]", "choices[1]"):
            self.assertIn(label, refused.stderr)
        self.assertEqual(path.read_bytes(), before)

    def _reading_task(self, *args, **env):
        return self._task(*args, BOOTGEAR_SESSION_ID="reading-test-session", **env)

    def test_readers_can_omit_outer_whitespace_but_cannot_change_the_request(self):
        source = self.tmp / "reading.json"
        path = self.session_dir / f"{self.run_id}.readings.json"
        args = ("reading", "record", self.run_id, "--dir", str(self.session_dir), "--input", str(source), "--json")

        def record(reader, text):
            source.write_text(json.dumps({"request": text, "reading": "Read state."}))
            return self._reading_task(*args, BOOTGEAR_COORDINATION_PARTICIPANT=reader)

        original = "  Read saved state.\n"
        for reader, text in (("first", original), ("second", original.strip()), ("third", "\tRead saved state.\r\n")):
            result = record(reader, text)
            self.assertEqual(result.returncode, 0, result.stderr)
        before = path.read_bytes()
        state = json.loads(before)
        self.assertEqual(state["request"], original)
        self.assertEqual(len(state["readers"]), 3)
        self.assertEqual(state["history"], [])
        for changed in ("Delete saved state.", "Read  saved state."):
            self.assertNotEqual(record("another", changed).returncode, 0)
            self.assertEqual(path.read_bytes(), before)

    def test_reading_conflicts_keep_choices_in_recall_and_close(self):
        self._init_run("reading-choice", SETTLEMENT)
        source = self.tmp / "reader-choice.json"
        source.write_text(json.dumps({"request": "Handle saved state. Leave saved state unchanged.", "reading": "Read and write state.", "family": "test-author",
                                      "interpretations": [{"quote": "saved state", "reading": "Read and write state."}]}))
        recorded = self._reading_task("reading", "record", "reading-choice", "--dir", str(self.session_dir),
                              "--input", str(source), "--json", BOOTGEAR_COORDINATION_PARTICIPANT="fresh-reader")
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        source.write_text(source.read_text().replace('"test-author"', '"test-other"'))
        other = self._reading_task("reading", "record", "reading-choice", "--dir", str(self.session_dir),
                                  "--input", str(source), "--json", BOOTGEAR_COORDINATION_PARTICIPANT="other-family-reader")
        self.assertEqual(other.returncode, 0, other.stderr)
        self.assertNotIn("fresh-reader", other.stdout)
        compare = self.tmp / "comparison-choice.json"
        data = {"reading": "Read state.", "family": "test-author", "interpretations": [{"quote": "saved state", "reading": "Read state."}], "choices": [], "overall": "different"}
        compare.write_text(json.dumps(data))
        args = ("reading", "compare", "reading-choice", "--dir", str(self.session_dir), "--input", str(compare), "--json")
        refused = self._reading_task(*args, BOOTGEAR_COORDINATION_PARTICIPANT=":host")
        self.assertNotEqual(refused.returncode, 0)
        data["choices"] = [{"quote": "saved state", "chosen": "Read state.", "alternatives": ["Read and write state."],
                            "basis": "private-basis-marker", "uncertainty": "write behavior remains unspecified",
                            "conflict": {"quote": "Leave saved state unchanged.", "input": "A state update arrives.",
                                         "decided_by": "resolve", "change": "Ask to permit writes."}}]
        data["resolution"] = {key: value for key, value in data["choices"][0].items() if key not in {"quote", "conflict"}}
        compare.write_text(json.dumps(data))
        result = self._reading_task(*args, BOOTGEAR_COORDINATION_PARTICIPANT=":host")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["comparison"]["reader"]["family"], "test-other")
        exported = self._task("session", "read", "reading-choice", "--dir", str(self.session_dir), "--section", "settlement", "--prose")
        self.assertNotIn("private-basis-marker", exported.stdout)
        import yaml
        context = yaml.safe_load(exported.stdout)["review_context"]
        self.assertEqual(context["conflicts"][0]["quotes"], ["saved state", "Leave saved state unchanged."])
        self.assertEqual(context["conflicts"][0]["chosen"], "Read state.")
        self.assertFalse(context["reduction_returned"])
        decision = self._task("session", "record-decision", "reading-choice", "--dir", str(self.session_dir),
                              "--mode", "solo", "--summary", "whole-design-return: use the smaller complete design", "--json")
        self.assertEqual(decision.returncode, 0, decision.stderr)
        exported = self._task("session", "read", "reading-choice", "--dir", str(self.session_dir), "--section", "settlement", "--prose")
        self.assertTrue(yaml.safe_load(exported.stdout)["review_context"]["reduction_returned"])
        recall = self._task("session", "recall", "reading-choice", "--dir", str(self.session_dir), "--json")
        self.assertEqual(json.loads(recall.stdout)["readings"]["choices"], data["choices"])
        end = self._task("state", "transition", "reading-choice", "--dir", str(self.session_dir),
                         "--to", "succeeded", "--reason", "done", "--json")
        self.assertEqual(end.returncode, 0, end.stderr)
        closed = self._task("session", "close", "reading-choice", "--dir", str(self.session_dir),
                            "--outcome", "succeeded", "--json")
        self.assertEqual(json.loads(closed.stdout)["readings"]["choices"], data["choices"])

    def test_missing_readings_warn_on_repair_and_later_implementation(self):
        from settlement_fixture import valid_settlement

        machine = ("name: repair\nnodes:\n  clarify: {next: [fix, impl]}\n"
                   "  fix: {next: [impl]}\n  impl: {next: [fix, succeeded]}\n"
                   "  succeeded: {terminal: true}\n  failed: {terminal: true}\n")
        self._init_run("reading-cycle", valid_settlement(machine))
        move = ("state", "transition", "reading-cycle", "--dir", str(self.session_dir),
                "--reason", "move", "--confirm-leave", "--json", "--to")
        repair = self._task(*move, "fix")
        self.assertEqual(repair.returncode, 0, repair.stderr)
        self.assertTrue(json.loads(repair.stdout)["reading_warning"])
        self.assertNotEqual(self._task(*move, "impl").returncode, 0)
        forced = self._task(*move, "impl", "--force")
        self.assertEqual(forced.returncode, 0, forced.stderr)
        for node in ("fix", "impl"):
            result = self._task(*move, node)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["to"], node)
            self.assertTrue(json.loads(result.stdout)["reading_warning"])

    def test_independent_readings_work_without_a_review_slate_and_gate_code(self):
        from settlement_fixture import valid_settlement

        machine = ("name: direct\nreview_reason: confirmed direct workflow\nnodes:\n"
                   "  clarify:\n    uses: clarify\n    next: {done: build}\n"
                   "  build:\n    uses: author\n    input: change\n    next: {done: succeeded}\n"
                   "  succeeded: {terminal: true}\n  failed: {terminal: true}\n")
        self._init_run("reading-run", valid_settlement(machine))
        transition = ("state", "transition", "reading-run", "--dir", str(self.session_dir),
                      "--to", "build", "--reason", "permission granted", "--confirm-leave", "--json")
        before = (self.session_dir / "reading-run.md").read_bytes()
        refused = self._task(*transition)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual((self.session_dir / "reading-run.md").read_bytes(), before)
        source = self.tmp / "reader.json"
        source.write_text(json.dumps({"request": "Handle saved state.", "reading": "Accept saved state.",
                                      "interpretations": []}))
        read = self._reading_task("reading", "record", "reading-run", "--dir", str(self.session_dir),
                          "--input", str(source), "--json", BOOTGEAR_COORDINATION_PARTICIPANT="fresh-reader")
        self.assertEqual(read.returncode, 0, read.stdout + read.stderr)
        compare = self.tmp / "comparison.json"
        compare.write_text(json.dumps({"reading": "Accept saved state.", "interpretations": [], "choices": [], "overall": "equal"}))
        compared = self._reading_task("reading", "compare", "reading-run", "--dir", str(self.session_dir),
                              "--input", str(compare), "--json", BOOTGEAR_COORDINATION_PARTICIPANT=":host")
        self.assertEqual(compared.returncode, 0, compared.stdout + compared.stderr)
        self.assertTrue(json.loads(compared.stdout)["ready"])
        result = self._task(*transition, BOOTGEAR_COORDINATION_PARTICIPANT=":host")
        self.assertEqual(result.returncode, 0, result.stderr)
        self._init_run("reading-force", valid_settlement(machine))
        forced = self._task("state", "transition", "reading-force", "--dir", str(self.session_dir),
                            "--to", "build", "--reason", "human waives the reading", "--confirm-leave", "--force", "--json")
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertIn("request-readings", json.loads(forced.stdout)["bypassed"])
        self.assertFalse((self.session_dir / "reading-force.readings.json").exists())
        self.assertIn("request-readings", (self.session_dir / "reading-force.md").read_text())

    def test_reading_cannot_use_the_author_as_the_only_reader_or_set_actor_metadata(self):
        source = self.tmp / "own-reading.json"
        data = {"request": "Handle saved state.", "reading": "Read saved state.", "interpretations": []}
        source.write_text(json.dumps(data))
        args = ("reading", "record", self.run_id, "--dir", str(self.session_dir), "--input", str(source), "--json")
        recorded = self._reading_task(*args, BOOTGEAR_COORDINATION_PARTICIPANT=":host")
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        path = self.session_dir / f"{self.run_id}.readings.json"
        before = path.read_bytes()
        for fields in ({"reader": "other-reader"}, {"actor": "other-reader"}, {"event": "compare"}):
            source.write_text(json.dumps({**data, **fields}))
            refused = self._reading_task(*args, BOOTGEAR_COORDINATION_PARTICIPANT=":host")
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(path.read_bytes(), before)
        source.write_text(json.dumps({"reading": "Read saved state.", "interpretations": [], "choices": []}))
        compared = self._reading_task("reading", "compare", self.run_id, "--dir", str(self.session_dir),
                              "--input", str(source), "--json", BOOTGEAR_COORDINATION_PARTICIPANT=":host")
        self.assertNotEqual(compared.returncode, 0)
        self.assertEqual(path.read_bytes(), before)

    def test_current_prints_a_runnable_transition_with_leave_confirmation(self):
        content = SETTLEMENT.replace("      do: check the output contract\n",
                                     "      do: check the output contract\n      leave: the output contract holds\n")
        self._init_run("leave-guidance", content)
        data = self._current_json("leave-guidance")
        command = data["transitions"]["succeeded"]
        self.assertIn("--confirm-leave", command)
        self.assertNotIn("--confirm-leave", data["transitions"]["failed"])
        result = self._task("state", "transition", "leave-guidance", "--dir", str(self.session_dir),
                            "--to", "succeeded", "--reason", "checked", "--confirm-leave", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_session_init_help_exposes_the_autonomy_mapping(self):
        result = self._task("session", "init", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for key in ("autonomy:", "no_further_questions:", "permitted_mutations:"):
            self.assertIn(key, result.stdout)

    def test_transition_to_succeeded_names_close(self):
        pitch = self._session('record-pitch', 'shipped')
        self.assertTrue(json.loads(pitch.stdout)['line'].endswith(' — shipped'))
        before = self.ledger.read_bytes()
        refused = self._task('state', 'transition', self.run_id, '--dir', str(self.session_dir),
                             '--to', 'succeeded', '--prose')
        self.assertEqual(refused.returncode, 2)
        self.assertIn('--reason', refused.stderr)
        self.assertEqual(self.ledger.read_bytes(), before)
        for outcome, mode in (('succeeded', '--json'), ('failed', '--prose')):
            with self.subTest(outcome=outcome, mode=mode):
                self.run_id = f'terminal-{outcome}'
                self._init_run(self.run_id, SETTLEMENT)
                result = self._task('state', 'transition', self.run_id, '--dir', str(self.session_dir),
                                    '--to', outcome, '--reason', 'done', mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                close = f'{self.prog} session close {self.run_id} --dir {self.session_dir.resolve()} --outcome {outcome}'
                if mode == '--json':
                    data = json.loads(result.stdout)
                    self.assertEqual((data['from'], data['to'], data['reminder']), ('clarify', outcome, None))
                    self.assertIn('goal', data['confirm'])
                    self.assertIn(outcome, data['confirm'])
                    self.assertEqual(data['next'], close)
                else:
                    self.assertIn(f'clarify -> {outcome}', result.stdout)
                    self.assertIn('goal', result.stdout)
                    self.assertIn(f'next: {close}', result.stdout)
                    self.assertIn('--reason', result.stdout)

    def test_state_current_prints_node_and_full_reminder(self):
        for case, content, reminder in (
            ('with-reminder', SETTLEMENT, 'check the output contract'),
            ('bare-strip-block', SETTLEMENT.replace('      reminder:\n        do: check the output contract\n', '')
             .replace('state_machine: |\n', 'state_machine: |-\n'), None),
        ):
            with self.subTest(case=case):
                self._init_run(case, content)
                data = self._current_json(case)
                self.assertEqual((data['current'], data['terminal']), ('clarify', False))
                self.assertEqual(data['destinations'], ['succeeded', 'failed'])
                prose = self._current(case, '--prose')
                self.assertEqual(prose.returncode, 0, prose.stderr)
                self.assertIn('STATE    current: clarify', prose.stdout)
                self.assertIn('destinations: succeeded, failed', prose.stdout)
                if reminder:
                    self.assertEqual(set(data['reminder']), {'do', 'branches', 'leave', 'leave_check', 'exit_checks'})
                    self.assertEqual(data['reminder']['do'], reminder)
                    self.assertEqual(data['next'], reminder)
                    self.assertIn(f'do: {reminder}', prose.stdout)
                else:
                    self.assertIsNone(data['reminder'])
                    self.assertNotIn('next', data)
                    self.assertIn('no reminder:', prose.stdout)

    def test_state_current_reads_the_amended_machine(self):
        machine = self.tmp / "amended.yaml"
        machine.write_text(
            "name: smoke\n"
            "nodes:\n"
            "  clarify:\n"
            "    next: [succeeded]\n"
            "    reminder:\n"
            "      do: check the amended contract with the debate skill\n"
            "  succeeded:\n"
            "    terminal: true\n"
            "  failed:\n"
            "    terminal: true\n")
        amended = self._task("state", "amend", self.run_id, "--dir", str(self.session_dir),
                             "--machine-file", str(machine), "--reason", "r", "--prose")
        self.assertEqual(amended.returncode, 0, amended.stderr)
        self.assertEqual(self._current_json()["reminder"]["do"],
                         "check the amended contract with the debate skill")

    def test_terminal_node_with_reminder_has_no_next_once_closed(self):
        for case, reminder in (('bare-terminal', None), ('reminded-terminal', 'report the pitch')):
            with self.subTest(case=case):
                content = SETTLEMENT
                if reminder:
                    content = content.replace('    succeeded:\n      terminal: true\n',
                        f'    succeeded:\n      terminal: true\n      reminder:\n        do: {reminder}\n')
                self.run_id = case
                self._init_run(case, content)
                self._transition('succeeded')
                close = f'{self.prog} session close {case} --dir {self.session_dir.resolve()} --outcome succeeded'
                for closed in (False, True):
                    with self.subTest(closed=closed):
                        if closed:
                            result = self._session('close', 'succeeded')
                            self.assertEqual(result.returncode, 0, result.stderr)
                        data = self._current_json(case)
                        self.assertEqual((data['current'], data['terminal']), ('succeeded', True))
                        self.assertEqual(data['reminder']['do'] if reminder else data['reminder'], reminder)
                        self.assertEqual(data.get('next'), None if closed else close)
                        prose = self._current(case, '--prose')
                        self.assertEqual(prose.returncode, 0, prose.stderr)
                        self.assertEqual('next:' in prose.stdout, not closed)
                        recalled = json.loads(self._session('recall').stdout)['current_node']
                        self.assertEqual(recalled.get('next'), None if closed else close)

    def test_close_from_a_non_terminal_names_a_runnable_transition(self):
        indirect = SETTLEMENT.replace('next: [succeeded]', 'next: [review]').replace(
            '    succeeded:\n', '    review:\n      next: [succeeded]\n    succeeded:\n')
        gated = SETTLEMENT.replace('        do: check the output contract\n',
            '        do: check the output contract\n        leave: the contract holds\n')
        for case, content, outcome, status, message in (
            ('direct-success', SETTLEMENT, 'succeeded', 0, ''),
            ('direct-failure', SETTLEMENT, 'failed', 0, ''),
            ('indirect', indirect, 'succeeded', 1, 'legal destinations'),
            ('gated', gated, 'succeeded', 1, '--confirm-leave'),
        ):
            with self.subTest(case=case):
                self.run_id = case
                self._init_run(case, content)
                self.ledger = self.session_dir / f'{case}.md'
                before = self.ledger.read_bytes()
                refused = self._session(*self._close_args(outcome), '--prose')
                self.assertEqual(refused.returncode, 1, refused.stderr)
                self.assertEqual(self.ledger.read_bytes(), before)
                line = refused.stderr.splitlines()[-1]
                for value in ('close', outcome, 'clarify'):
                    self.assertIn(value, line)
                argv = shlex.split(line.split(' — run: ', 1)[1])
                prefix = shlex.split(self.prog)
                self.assertEqual(argv[:len(prefix)], prefix)
                args = [value if not value.startswith('<') else 'r' for value in argv[len(prefix):]]
                fixed = subprocess.run([*self.task_command, *args], capture_output=True, text=True,
                                       check=False, env=_env())
                self.assertEqual(fixed.returncode, status, fixed.stderr)
                if status:
                    self.assertIn(message, fixed.stderr)
                    self.assertEqual(self.ledger.read_bytes(), before)
                else:
                    closed = self._session(*self._close_args(outcome))
                    self.assertEqual(closed.returncode, 0, closed.stderr)
                    self.assertIn('## closed', self.ledger.read_text())

    def test_close_after_the_other_terminal_names_a_runnable_close(self):
        for ended, outcome in (('failed', 'succeeded'), ('succeeded', 'failed')):
            with self.subTest(ended=ended):
                self.run_id = f'closed-{ended}'
                self._init_run(self.run_id, SETTLEMENT)
                self.ledger = self.session_dir / f'{self.run_id}.md'
                self._transition(ended)
                argv = self._refused_close_fix(outcome, ended)
                self.assertEqual(argv[1:3], ['session', 'close'])
                self.assertEqual(argv[-2:] if ended == 'succeeded' else argv[-4:-2], ['--outcome', ended])
                self.assertIn('## closed\n', self.ledger.read_text())
                self.assertIn(f' — {ended}', self.ledger.read_text())

    def test_close_without_a_current_line_is_a_malformed_ledger(self):
        text = self.ledger.read_text()
        self.ledger.write_text(text.replace("current: clarify\n", ""))
        result = self._session("close", "succeeded", "--prose")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("'## state' has no 'current: <node>' line", result.stderr)
        self.assertNotIn(" — run: ", result.stderr)
        self.assertNotIn("## closed", self.ledger.read_text())


    # --- refusals, not tracebacks or result objects -----------------------

    def test_diagram_of_invalid_machine_is_a_refusal(self):
        machine = self.tmp / "bad.yaml"
        machine.write_text("name: bad\nnodes:\n  clarify:\n    next: [nowhere]\n")
        prose = self._task("state", "diagram", str(machine), "--prose")
        self.assertEqual(prose.returncode, 1)
        self.assertEqual(prose.stdout, "")
        self.assertIn("nowhere", prose.stderr)
        self._assert_refusal_lines(prose.stderr, "state diagram", "state diagram <machine.yaml>")
        piped = self._json_task("state", "diagram", str(machine))
        self.assertEqual(piped.returncode, 1)
        self.assertEqual(piped.stdout, "")
        error = json.loads(piped.stderr)["error"]
        self.assertEqual(error["command"], "state diagram")
        self.assertTrue(error["problems"][0]["items"])
