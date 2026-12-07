"""CLI contract tests for shared built-ins and Bootgear project machines."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml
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
ROUNDS_ARGV = ["task", "state", "rounds", "--node", "spec-review", "--limit", "2",
               "--entry-node", "impl", "--dir", "{session_dir}"]
IMPL_GATE_ARGV = ["spec-feedback", "impl-gate", "--task-folder", "{task_folder}"]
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
                    nodes = yaml.safe_load(path.read_text())["nodes"]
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
                        self.assertIn("fix", nodes["review"]["next"])
                        self.assertIn("fix", nodes["review-debate"]["next"])
                        self.assertEqual(nodes["fix"]["max_visits"], 4)
                        self.assertEqual(nodes["review-debate"]["max_visits"], 3)

    def _ticket_to_pr_machines(self):
        return [
            (PLUGIN_DIR / "state-machines" / "ticket-to-pr.yaml", "test-code"),
            (REPO_ROOT / ".bootgear/config/state-machine-ticket-to-pr.yaml", "quality"),
        ]

    def test_spec_review_loop_backs_run_the_round_check_and_fall_back_to_spec_cap(self):
        for path, _ in self._ticket_to_pr_machines():
            with self.subTest(path=str(path)):
                nodes = yaml.safe_load(path.read_text())["nodes"]
                checks = nodes["spec-review"]["reminder"]["exit_checks"]
                self.assertIn("spec-cap", nodes["spec-review"]["next"])
                self.assertIn("spec-cap", nodes["spec-review"]["reminder"]["branches"])
                self.assertNotIn("spec-cap", checks)
                for destination in ("spec", "spec-debate"):
                    self.assertEqual(checks[destination],
                                     {"argv": ROUNDS_ARGV, "on_refuse": "spec-cap"}, destination)
                self.assertEqual(checks["impl"], {"argv": GATE_ARGV})

    def test_spec_cap_exits_are_gated_by_the_round_check_in_both_directions(self):
        for path, _ in self._ticket_to_pr_machines():
            with self.subTest(path=str(path)):
                cap = yaml.safe_load(path.read_text())["nodes"]["spec-cap"]
                self.assertEqual(cap["next"], ["impl", "spec"])
                self.assertNotIn("max_visits", cap)
                self.assertEqual(cap["reminder"]["exit_checks"], {
                    "impl": {"argv": [*ROUNDS_ARGV, "--at-limit"]},
                    "spec": {"argv": ROUNDS_ARGV}})
                do = cap["reminder"]["do"]
                for word in ("choices", "inline", "revise", "deferred [spec-review]"):
                    self.assertIn(word, do)
                self.assertIn("no review", do.lower())

    def test_impl_gates_its_validation_exit_and_its_spec_review_exit(self):
        for path, validation in self._ticket_to_pr_machines():
            with self.subTest(path=str(path)):
                impl = yaml.safe_load(path.read_text())["nodes"]["impl"]
                checks = impl["reminder"]["exit_checks"]
                self.assertEqual(impl["next"], [validation, "spec-review"])
                self.assertEqual(checks[validation], {"argv": IMPL_GATE_ARGV})
                self.assertEqual(checks["spec-review"],
                                 {"argv": [*INTAKE_ARGV, "--store-limit-reached"]})
                do = impl["reminder"]["do"]
                self.assertIn("impl loop in the execute skill", do)
                self.assertIn("main is the spec-author", do)

    def test_every_v1_task_type_has_a_valid_shared_builtin(self):
        for task_type in TASK_TYPES:
            self._assert_valid_diagram(
                PLUGIN_DIR / "state-machines" / f"{task_type}.yaml"
            )

    def test_every_v1_task_type_has_a_valid_bootgear_override(self):
        for task_type in OVERRIDE_TYPES:
            self._assert_valid_diagram(
                REPO_ROOT / ".bootgear" / "config" / f"state-machine-{task_type}.yaml"
            )

    def test_spec_review_is_the_only_gate_before_the_exit(self):
        for machine_path, (review_name, draft, debate, exit_node) in self._spec_review_machines():
            with self.subTest(machine=str(machine_path)):
                nodes = yaml.safe_load(machine_path.read_text())["nodes"]
                review = nodes[review_name]
                self.assertEqual(nodes[draft]["next"], [review_name, exit_node])
                capped = machine_path.stem.endswith("ticket-to-pr")
                if capped:
                    self.assertNotIn("max_visits", review)
                else:
                    self.assertEqual(review["max_visits"], 5)
                self.assertIn(exit_node, review["next"])
                for name, node in nodes.items():
                    if name not in (draft, review_name, *(("spec-cap",) if capped else ())):
                        self.assertNotIn(exit_node, node.get("next", []), f"node '{name}'")
                branch = nodes[draft]["reminder"]["branches"][exit_node]
                self.assertIn(f"ready {review_name}", branch)
                self.assertIn("`inline`", branch)
                self.assertEqual(nodes[debate]["next"], [draft])
                checked = [exit_node, draft, debate] if capped else [exit_node]
                self.assertEqual(list(review["reminder"]["exit_checks"]), checked)
        for machine_path in self._ticket_writing_machines():
            nodes = yaml.safe_load(machine_path.read_text())["nodes"]
            for name in ("spec", "spec-review", "spec-debate"):
                self.assertNotIn(name, nodes, machine_path)

    def test_triage_and_ticket_writing_overrides_keep_the_builtin_graph(self):
        for task_type in ("ticket-writing",):
            with self.subTest(task_type=task_type):
                builtin = yaml.safe_load(
                    (PLUGIN_DIR / "state-machines" / f"{task_type}.yaml").read_text())["nodes"]
                override = yaml.safe_load(
                    (REPO_ROOT / ".bootgear" / "config" / f"state-machine-{task_type}.yaml")
                    .read_text())["nodes"]
                self.assertEqual(set(override), set(builtin))
                self.assertEqual(self._edges(override), self._edges(builtin))
                for name, node in builtin.items():
                    reminder = node.get("reminder") or {}
                    self.assertEqual((override[name].get("reminder") or {}).get("exit_checks"),
                                     reminder.get("exit_checks"), f"node '{name}'")
        builtin = yaml.safe_load((PLUGIN_DIR / "state-machines" / "triage.yaml").read_text())
        override = yaml.safe_load(
            (REPO_ROOT / ".bootgear" / "config" / "state-machine-triage.yaml").read_text())
        # The bootgear triage override adds only `disposition`, on the exit that the gate names.
        self.assertEqual(set(override["nodes"]), set(builtin["nodes"]) | {"disposition"})
        for name in ("triage", "triage-debate"):
            self.assertEqual(override["nodes"][name], builtin["nodes"][name], f"node '{name}'")
        review = override["nodes"]["triage-review"]
        self.assertEqual(review["next"], ["triage", "triage-debate", "disposition"])
        self.assertEqual(review["reminder"]["exit_checks"]["disposition"],
                         builtin["nodes"]["triage-review"]["reminder"]["exit_checks"]["succeeded"])
        self.assertEqual(override["nodes"]["disposition"]["next"], ["succeeded"])
        self.assertEqual(override["nodes"]["disposition"]["next"], ["succeeded"])

    def test_no_machine_states_the_handback_precedence_line(self):
        for machine_dir in self._machine_dirs():
            for machine_path in machine_dir.glob("*.yaml"):
                self.assertNotIn("blocked > revise > choices > ready", machine_path.read_text(), machine_path)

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

    @staticmethod
    def _edges(nodes):
        return {(name, dest) for name, node in nodes.items() for dest in node.get("next", [])}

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

    def test_pr_review_fixes_in_a_fix_node_with_no_review_self_loop(self):
        for path in self._pr_review_machines():
            nodes = yaml.safe_load(path.read_text())["nodes"]
            self.assertNotIn("review", nodes["review"]["next"], path)
            self.assertIn("fix", nodes["review"]["next"], path)
            self.assertIn("fix", nodes["review-debate"]["next"], path)
            self.assertEqual(nodes["fix"]["next"], ["review", "spec", "spec-review"], path)
            self.assertNotIn("max_visits", nodes["review"], path)
            self.assertEqual(nodes["fix"]["max_visits"], 4, path)
            self.assertEqual(nodes["review-debate"]["max_visits"], 3, path)

    def test_pr_review_with_fix_removed_still_validates(self):
        for path in self._pr_review_machines():
            machine = yaml.safe_load(path.read_text())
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

    def test_project_override_can_replace_a_builtin_before_settlement(self):
        with tempfile.TemporaryDirectory(prefix="engine-state-override-") as tmp:
            project_root = Path(tmp)
            override = project_root / ".bootgear" / "config" / "state-machine-triage.yaml"
            override.parent.mkdir(parents=True)
            override.write_text(
                "name: project-triage\n"
                "nodes:\n"
                "  clarify:\n"
                "    next: [succeeded]\n"
                "  succeeded:\n"
                "    terminal: true\n"
                "  failed:\n"
                "    terminal: true\n"
            )

            self._assert_valid_diagram(override)

    def test_no_machine_carries_reminder_skill(self):
        paths = [
            PLUGIN_DIR / "state-machines" / f"{task_type}.yaml"
            for task_type in TASK_TYPES
        ] + [
            REPO_ROOT / ".bootgear" / "config" / f"state-machine-{task_type}.yaml"
            for task_type in OVERRIDE_TYPES
        ]
        self.assertEqual(len(paths), 10)
        for path in paths:
            machine = yaml.safe_load(path.read_text())
            for name, node in machine["nodes"].items():
                reminder = (node or {}).get("reminder") or {}
                self.assertNotIn("skill", reminder, f"{path} node '{name}'")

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
            machine = yaml.safe_load(path.read_text())
            for name, node in machine["nodes"].items():
                if (node or {}).get("terminal"):
                    continue
                leave = ((node or {}).get("reminder") or {}).get("leave")
                self.assertTrue(
                    isinstance(leave, str) and leave.strip(),
                    f"{path} node '{name}' has no reminder.leave",
                )

    def test_validate_rejects_removed_reminder_skill(self):
        with tempfile.TemporaryDirectory(prefix="engine-state-skill-") as tmp:
            machine = Path(tmp) / "machine.yaml"
            machine.write_text(
                "name: old-schema\n"
                "nodes:\n"
                "  clarify:\n"
                "    next: [succeeded]\n"
                "    reminder:\n"
                "      do: Draft the spec.\n"
                "      skill: spec\n"
                "  succeeded:\n"
                "    terminal: true\n"
                "  failed:\n"
                "    terminal: true\n"
            )
            result = self._task("state", "validate", str(machine))
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn(
                "node 'clarify': `reminder.skill` was removed; name the skill "
                "and how to call it in `reminder.do`",
                result.stdout + result.stderr,
            )


if __name__ == "__main__":
    unittest.main()
