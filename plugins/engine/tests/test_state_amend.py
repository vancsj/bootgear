"""CLI-level tests for mid-run state machine amendment.

Drives the host `task` wrapper as a subprocess against scratch ledgers:
`state amend` appends to `## machines`, `state show` prints the machine in
force, `state transition` enforces it, and ledgers without the section (or
with a column-0 `## machines` line inside settlement) keep working.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml
from engine.operations import expand
from gear_commands import TASK as TASK_COMMAND
from settlement_fixture import valid_settlement

PLUGIN_DIR = Path(__file__).resolve().parents[1]

V1 = """\
name: amendable
nodes:
  clarify:
    next: [work]
  work:
    next: [succeeded]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""

# Adds `fix`, keeps `work -> succeeded`.
V2 = """\
name: amendable
nodes:
  clarify:
    next: [work]
  work:
    reminder:
      do: "Work, then fix or finish."
      branches:
        fix: "A correction is needed."
        succeeded: "Done."
    next: [fix, succeeded]
  fix:
    next: [work]
  succeeded:
    terminal: true

  failed:
    terminal: true
"""

# Removes `work -> succeeded`; `succeeded` is reached through `fix`.
V2_NO_FINISH = """\
name: amendable
nodes:
  clarify:
    next: [work]
  work:
    next: [fix]
  fix:
    next: [work, succeeded]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""

# Valid, but drops `work`.
NO_WORK = """\
name: amendable
nodes:
  clarify:
    next: [fix]
  fix:
    next: [succeeded]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""

# `work` carries a leave gate.
GATED = V1.replace("  work:\n    next: [succeeded]\n",
                   "  work:\n    reminder:\n      leave: \"work is recorded\"\n"
                   "    next: [succeeded]\n")

# Valid, but `succeeded` is unreachable from `work`.
WORK_LOOPS = """\
name: amendable
nodes:
  clarify:
    next: [work, succeeded]
  work:
    next: [fix]
  fix:
    next: [work]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""

# V2 with block scalars whose trailing newlines and indented blank lines a
# raw-text copy would not round-trip.
V2_BLOCK = V2 + "description: |+\n  a\n     \n  b\n\n\n"

# `giveup` can only end the run `failed`.
FAIL_ONLY = """\
name: amendable
nodes:
  clarify:
    next: [work, giveup]
  work:
    next: [succeeded]
  giveup:
    next: [failed]
  succeeded:
    terminal: true
  failed:
    terminal: true
"""


def _task(*args):
    return subprocess.run([*TASK_COMMAND, *args], capture_output=True,
                          text=True, check=False,
                          env={**os.environ, "BOOTGEAR_OUTPUT": "prose"})


def _settlement(machine: str, extra: str = "") -> str:
    return valid_settlement(machine, approach="amend test",
                            succeeded="amend works", extra=extra)


class StateAmendTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="engine-state-amend-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.dir = str(self.tmp)
        self.ledger = self.tmp / "run.md"

    def _ok(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def _refused(self, result, *needles):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        for needle in needles:
            self.assertIn(needle, result.stderr)
        return result

    def _init(self, machine=V1):
        settlement = self.tmp / "settlement.txt"
        settlement.write_text(_settlement(machine))
        self._ok(_task("session", "init", "run", "--dir", self.dir,
                       "--settlement-file", str(settlement)))

    def _machine(self, text, name="machine.yaml"):
        path = self.tmp / name
        path.write_text(text)
        return str(path)

    def _amend(self, text, reason="add fix", name="machine.yaml"):
        return _task("state", "amend", "run", "--dir", self.dir,
                     "--machine-file", self._machine(text, name), "--reason", reason)

    def _transition(self, dest, reason="next"):
        return _task("state", "transition", "run", "--dir", self.dir,
                     "--to", dest, "--reason", reason)

    def _show(self):
        return json.loads(self._ok(_task("state", "show", "run", "--dir", self.dir,
                                         "--json")).stdout)

    def _at_work(self, machine=V1):
        self._init(machine)
        self._ok(self._transition("work"))

    def test_amend_then_transition_into_a_node_only_v2_has(self):
        self._at_work()
        self._refused(self._transition("fix"), "'fix' is not a node")
        result = self._ok(self._amend(V2))
        self.assertIn("AMENDED  state_machine v1 -> v2 at work (added: fix; "
                      "removed: none; edges changed: work)", result.stdout)
        self.assertIn("do: Work, then fix or finish.", result.stdout)
        self._ok(self._transition("fix"))
        self._ok(self._transition("work"))
        text = self.ledger.read_text()
        self.assertIn("[solo] AMENDMENT state_machine: v1 -> v2 (added: fix; removed: "
                      "none; full machine in ## machines), add fix", text)
        self.assertIn("\n## machines\n- v2 ", text)
        self.assertIn(" at work (add fix)\n  name: amendable\n", text)
        self.assertNotIn("\n\n    failed:", text)
        self._ok(self._amend(V2_NO_FINISH, "route finishing through fix", "v3.yaml"))
        shown = self._show()
        self.assertEqual((shown["version"], shown["source"]), (3, "## machines v3"))
        self.assertEqual(self.ledger.read_text().count("\n## machines\n"), 1)
        self._ok(self._transition("fix"))
        self._ok(self._transition("succeeded"))
        self._ok(_task("session", "close", "run", "--dir", self.dir, "succeeded"))
        text = self.ledger.read_text()
        self.assertLess(text.index("\n## machines\n"), text.index("\n## closed\n"))
        self._ok(_task("session", "read", "run", "--dir", self.dir))

    def test_an_edge_removed_in_v2_is_refused(self):
        self._at_work()
        self._ok(self._amend(V2_NO_FINISH, "route finishing through fix"))
        self._refused(self._transition("succeeded"),
                      "work", "succeeded")
        self._ok(self._transition("fix"))
        self._ok(self._transition("succeeded"))

    def test_an_invalid_machine_is_refused_with_its_problems(self):
        self._at_work()
        dangling = V2.replace('  fix:\n    next: [work]\n', '  fix:\n    next: [nowhere]\n')
        for case, machine, problems in (
            ('dangling-edge', dangling, ('--machine-file', "`next:` destination 'nowhere' is not a defined node")),
            ('missing-current', NO_WORK, ('work', 'node')),
            ('no-success-path', WORK_LOOPS, ('work', 'succeeded', 'path')),
        ):
            with self.subTest(case=case):
                before = self.ledger.read_bytes()
                self._refused(self._amend(machine), *problems)
                self.assertEqual(self.ledger.read_bytes(), before)
                self.assertNotIn('## machines', self.ledger.read_text())

    def test_a_closed_ledger_is_refused(self):
        self._at_work()
        self._ok(self._transition('succeeded'))
        for case, closed, machine, problems in (
            ('open-terminal', False, V2.replace('  work:\n', '  work:\n    max_visits: 3\n'),
             ('succeeded', 'terminal')),
            ('closed', True, V2, ('is closed',)),
        ):
            with self.subTest(case=case):
                if closed:
                    self._ok(_task('session', 'close', 'run', '--dir', self.dir, 'succeeded'))
                before = self.ledger.read_bytes()
                self._refused(self._amend(machine), *problems)
                self.assertEqual(self.ledger.read_bytes(), before)

    def test_a_reason_containing_an_arrow_is_refused(self):
        self._at_work()
        self._refused(self._amend(V2, "work -> fix"), "--reason", "' -> '")

    def test_show_before_and_after(self):
        self._at_work()
        for version, source in ((1, 'settlement'), (2, '## machines v2')):
            with self.subTest(version=version):
                if version == 2:
                    self._ok(self._amend(V2))
                shown = self._show()
                self.assertEqual((shown['version'], shown['source'], shown['current']),
                                 (version, source, 'work'))
                self.assertEqual('fix' in shown['machine']['nodes'], version == 2)
                read = json.loads(self._ok(_task('session', 'read', 'run', '--dir', self.dir, '--json')).stdout)
                machines = read['sections']['machines']
                if version == 1:
                    self.assertEqual(machines, [])
                else:
                    self.assertTrue(machines[0].startswith('- v2 '))
                    self.assertTrue(machines[0].endswith(' at work (add fix)'))
                    self.assertIn('  name: amendable', machines)
                    self.assertNotIn('current: work', machines)
        self._ok(self._transition('succeeded'))
        self._ok(_task('session', 'close', 'run', '--dir', self.dir, 'succeeded'))
        self._ok(_task('session', 'read', 'run', '--dir', self.dir))

    def test_record_decision_refuses_a_state_machine_amendment(self):
        self._at_work()
        self._refused(_task("session", "record-decision", "run", "--dir", self.dir,
                            "--mode", "solo", "--summary",
                            "AMENDMENT state_machine: v1 -> v2"),
                      "state amend run --dir", "--machine-file")

    def test_init_refuses_a_column_0_machines_line_in_settlement(self):
        settlement = self.tmp / "settlement.txt"
        settlement.write_text(_settlement(V1, "## machines\n"))
        self._refused(_task("session", "init", "run", "--dir", self.dir,
                            "--settlement-file", str(settlement)),
                      "reads as a ledger section heading")

    def test_amend_json_keys_and_next(self):
        self._at_work()
        path = self._machine(V2)
        result = self._ok(_task("state", "amend", "run", "--dir", self.dir,
                                "--machine-file", path, "--reason", "add fix", "--json"))
        data = json.loads(result.stdout)
        self.assertEqual(set(data), {"from_version", "to_version", "current", "added",
                                     "removed", "edges_changed", "reminder", "next", "notices"})
        self.assertTrue(data["notices"])
        self.assertEqual((data["from_version"], data["to_version"], data["current"]),
                         (1, 2, "work"))
        self.assertEqual((data["added"], data["removed"], data["edges_changed"]),
                         (["fix"], [], ["work"]))
        self.assertEqual(data["next"], "Work, then fix or finish.")
        self.assertEqual(data["reminder"]["do"], "Work, then fix or finish.")

    def test_a_block_scalar_machine_re_amended_identically_is_refused(self):
        self._at_work()
        self._ok(self._amend(V2_BLOCK))
        self.assertEqual(self._show()["machine"], yaml.safe_load(V2_BLOCK))
        self._refused(self._amend(V2_BLOCK), "identical to the machine in force (v2)")

    def test_amend_refuses_changing_the_current_nodes_gate(self):
        self._at_work(GATED)
        changed = GATED.replace("work is recorded", "anything goes")
        self._refused(self._amend(changed), "changes 'work''s `reminder.leave`",
                      "once the run has left 'work'")
        self._refused(self._amend(V1), "changes 'work''s `reminder.leave`")
        self._refused(self._amend(V2), "changes 'work''s `reminder.leave`")

    def test_a_fail_only_node_is_still_enterable(self):
        self._init(FAIL_ONLY)
        self._ok(self._transition("giveup"))
        self._ok(self._transition("failed"))


class PrReviewWalkTest(unittest.TestCase):
    """The built-in change-review graph, leave gates stripped: every fix has a
    legal edge back to review, and fix's own max_visits bounds the loop."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="engine-state-change-review-walk-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        machine = expand(yaml.safe_load((PLUGIN_DIR / "state-machines" / "change-review.yaml").read_text()))
        for node in machine["nodes"].values():
            reminder = node.get("reminder") or {}
            reminder.pop("leave", None)
            reminder.pop("leave_check", None)
            reminder.pop("exit_checks", None)
        settlement = self.tmp / "settlement.txt"
        settlement.write_text(_settlement(yaml.safe_dump(machine, sort_keys=False)))
        result = _task("session", "init", "run", "--dir", str(self.tmp),
                       "--settlement-file", str(settlement))
        self.assertEqual(result.returncode, 0, result.stderr)

    def _to(self, dest):
        return _task("state", "transition", "run", "--dir", str(self.tmp),
                     "--to", dest, "--reason", "walk")

    def test_four_fixes_each_return_to_review_and_a_fifth_is_capped(self):
        walk = ["inspect", "review", "review-debate", "review"] + ["fix", "review"] * 4
        for dest in walk:
            result = self._to(dest)
            self.assertEqual(result.returncode, 0, f"{dest}: {result.stderr}")
        refused = self._to("fix")
        self.assertNotEqual(refused.returncode, 0, refused.stdout)
        self.assertIn("'fix'", refused.stderr)
        self.assertRegex(refused.stderr, r"\bmax_visits:\s*4\b")
        self.assertEqual(self._to("succeeded").returncode, 0)

if __name__ == "__main__":
    unittest.main()
