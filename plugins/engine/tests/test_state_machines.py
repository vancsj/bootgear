"""CLI contract tests for shared built-ins and Bootgear project machines."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml
from engine.operations import expand
from gear_commands import TASK as TASK_COMMAND

PLUGIN_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN_DIR.parents[1]
TASK_TYPES = ("ticket-writing", "ticket-to-pr", "triage", "change-review", "design-doc", "artefact-review")
# design-doc has no Bootgear override.
OVERRIDE_TYPES = ("change-review", "ticket-to-pr", "triage", "ticket-writing")
# Machines whose review node runs spec-review: (review node, drafting node, debate node, exit).
# A ready review with `inline` patches leaves the drafting node by the exit.
SPEC_REVIEW_GRAPHS = {
    "ticket-to-pr": ("spec-review", "spec", "spec-debate", "impl"),
    "design-doc": ("spec-review", "spec", "spec-debate", "succeeded"),
    "ticket-writing": ("ticket-review", "ticket", "ticket-debate", "succeeded"),
}

GATE_ARGV = ["spec-feedback", "gate", "--task-folder", "{task_folder}", "--slate", "{slate}",
             "--converge-dir", "{converge_dir}", "--observations", "{observations}",
             "--checks", "{checks}"]
INTAKE_ARGV = ["spec-feedback", "intake", "--task-folder", "{task_folder}",
               "--observations", "{observations}", "--destination", "spec-review"]


class SharedStateMachineTest(unittest.TestCase):
    def _task(self, *args):
        return subprocess.run(
            [*TASK_COMMAND, *args],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "BOOTGEAR_OUTPUT": "prose"},
        )

    def _assert_valid_diagram(self, path):
        validated = self._task("state", "validate", str(path))
        self.assertEqual(validated.returncode, 0, validated.stderr)
        self.assertIn(": ok", validated.stdout)

        diagram = self._task("state", "diagram", str(path))
        self.assertEqual(diagram.returncode, 0, diagram.stderr)
        self.assertTrue(diagram.stdout.startswith("stateDiagram-v2\n"))
        self.assertIn("[*] --> clarify", diagram.stdout)
        self.assertIn("succeeded --> [*]", diagram.stdout)

    def test_feedback_subgraphs_bind_intake_and_gate_both_ready_exits(self):
        for directory, prefix in ((PLUGIN_DIR / "state-machines", ""),
                                  (REPO_ROOT / ".bootgear/config", "state-machine-")):
            for kind, resume in (("ticket-to-pr", "impl"), ("change-review", "fix")):
                path = directory / f"{prefix}{kind}.yaml"
                with self.subTest(path=str(path)):
                    nodes = expand(yaml.safe_load(path.read_text()))["nodes"]
                    for name in ("spec", "spec-review", "spec-debate"):
                        self.assertIn(name, nodes)
                    self.assertEqual(nodes["spec-debate"]["next"], ["spec"])
                    if kind == "change-review":
                        self.assertEqual(nodes["spec-review"]["max_visits"], 5)
                    else:
                        self.assertNotIn("max_visits", nodes["spec-review"])
                    for name in ("spec", "spec-review"):
                        argv = nodes[name]["reminder"]["exit_checks"][resume]["argv"]
                        self.assertEqual(argv, GATE_ARGV)
                    entries = (("impl", "spec-review"), ("fix", "spec-review")) if kind == "ticket-to-pr" else (("fix", "spec"), ("fix", "spec-review"))
                    for source, destination in entries:
                        self.assertIn(destination, nodes[source]["next"])
                        argv = nodes[source]["reminder"]["exit_checks"][destination]["argv"]
                        expected = [*INTAKE_ARGV[:-1], destination]
                        if (source, kind) == ("impl", "ticket-to-pr"):
                            expected.append("--store-limit-reached")
                        self.assertEqual(argv, expected)
                    if kind == "change-review":
                        self.assertNotIn("review", nodes["review"]["next"])
                        self.assertNotIn("max_visits", nodes["review"])
                        self.assertEqual(nodes["fix"]["next"], ["review", "spec", "spec-review"])
                        self.assertIn("fix", nodes["review"]["next"])
                        self.assertIn("fix", nodes["review-debate"]["next"])
                        self.assertEqual(nodes["fix"]["max_visits"], 4)
                        self.assertEqual(nodes["review-debate"]["max_visits"], 3)

    def test_every_v1_task_type_has_a_valid_shared_builtin(self):
        for source, directory, prefix, kinds in (
            ('builtin', PLUGIN_DIR / 'state-machines', '', TASK_TYPES),
            ('project', REPO_ROOT / '.bootgear/config', 'state-machine-', OVERRIDE_TYPES),
        ):
            for kind in kinds:
                with self.subTest(source=source, kind=kind):
                    self._assert_valid_diagram(directory / f'{prefix}{kind}.yaml')

    def test_spec_review_is_the_only_gate_before_the_exit(self):
        for machine_path, (review_name, draft, debate, exit_node) in self._spec_review_machines():
            with self.subTest(machine=str(machine_path)):
                nodes = expand(yaml.safe_load(machine_path.read_text()))['nodes']
                review = nodes[review_name]
                self.assertEqual(nodes[draft]['next'], [review_name, exit_node])
                capped = machine_path.stem.endswith('ticket-to-pr')
                if capped:
                    self.assertNotIn('max_visits', review)
                else:
                    self.assertEqual(review['max_visits'], 5)
                self.assertIn(exit_node, review['next'])
                for name, node in nodes.items():
                    if name not in (draft, review_name, *(('spec-cap',) if capped else ())):
                        self.assertNotIn(exit_node, node.get('next', []), f"node '{name}'")
                self.assertEqual(nodes[debate]['next'], [draft])
                self.assertEqual(list(review['reminder']['exit_checks']),
                                 [exit_node, draft, debate] if capped else [exit_node])
        for source, directory, prefix, exit_node in (
            ('builtin', PLUGIN_DIR / 'state-machines', '', 'succeeded'),
            ('project', REPO_ROOT / '.bootgear/config', 'state-machine-', 'disposition'),
        ):
            with self.subTest(source=source, kind='triage'):
                nodes = expand(yaml.safe_load((directory / f'{prefix}triage.yaml').read_text()))['nodes']
                self.assertEqual(nodes['triage-review']['next'], ['triage', 'triage-debate', exit_node])
                self.assertIn(exit_node, nodes['triage-review']['reminder']['exit_checks'])
                if source == 'project':
                    self.assertEqual(nodes['disposition']['next'], ['succeeded'])
        for machine_path in self._ticket_writing_machines():
            nodes = expand(yaml.safe_load(machine_path.read_text()))['nodes']
            for name in ('spec', 'spec-review', 'spec-debate'):
                self.assertNotIn(name, nodes, machine_path)

    @staticmethod
    def _machine_dirs():
        return [
            REPO_ROOT / "plugins" / "engine" / "state-machines",
            REPO_ROOT / ".bootgear" / "config",
        ]

    def _spec_review_machines(self):
        """(path, graph) for each machine whose review node runs spec-review."""
        return [
            (machine_dir / f"{prefix}{task_type}.yaml", graph)
            for machine_dir, prefix in zip(self._machine_dirs(), ("", "state-machine-"))
            for task_type, graph in SPEC_REVIEW_GRAPHS.items()
            if prefix == "" or task_type in OVERRIDE_TYPES
        ]

    def _ticket_writing_machines(self):
        return [
            machine_dir / f"{prefix}ticket-writing.yaml"
            for machine_dir, prefix in zip(self._machine_dirs(), ("", "state-machine-"))
        ]

    def _pr_review_machines(self):
        return [
            PLUGIN_DIR / "state-machines" / "change-review.yaml",
            REPO_ROOT / ".bootgear" / "config" / "state-machine-change-review.yaml",
        ]

    def test_pr_review_with_fix_removed_still_validates(self):
        for path in self._pr_review_machines():
            machine = expand(yaml.safe_load(path.read_text()))
            nodes = machine["nodes"]
            removed = {"fix", "spec", "spec-review", "spec-debate"}
            for name in removed:
                nodes.pop(name, None)
            for node in nodes.values():
                if "next" in node:
                    node["next"] = [name for name in node["next"] if name not in removed]
                reminder = node.get("reminder", {})
                for key in ("branches", "exit_checks"):
                    if key in reminder:
                        reminder[key] = {name: value for name, value in reminder[key].items()
                                         if name not in removed}
                        if not reminder[key]:
                            reminder.pop(key)
            with tempfile.TemporaryDirectory(prefix="engine-change-review-no-fix-") as tmp:
                stripped = Path(tmp) / "change-review.yaml"
                stripped.write_text(yaml.safe_dump(machine, sort_keys=False))
                result = self._task("state", "validate", str(stripped))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_every_non_terminal_node_has_a_reminder_leave(self):
        paths = [
            PLUGIN_DIR / "state-machines" / f"{task_type}.yaml"
            for task_type in TASK_TYPES
        ] + [
            REPO_ROOT / ".bootgear" / "config" / f"state-machine-{task_type}.yaml"
            for task_type in OVERRIDE_TYPES
        ]
        self.assertEqual(len(paths), 10)
        for path in paths:
            machine = expand(yaml.safe_load(path.read_text()))
            for name, node in machine["nodes"].items():
                if (node or {}).get("terminal"):
                    continue
                leave = ((node or {}).get("reminder") or {}).get("leave")
                self.assertTrue(
                    isinstance(leave, str) and leave.strip(),
                    f"{path} node '{name}' has no reminder.leave",
                )


if __name__ == "__main__":
    unittest.main()
