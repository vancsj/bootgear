import json
import subprocess
import tempfile
from pathlib import Path

from codex_contract_test_support import (
    ADVISOR_PARTY,
    ALL_NATIVE,
    CONVERGE,
    PLUGIN_DIR,
    ROSTER,
    TASK,
    CodexPackageContractTestCase,
    _roles,
)


class CodexPackageContractTest(CodexPackageContractTestCase):
    def test_strict_validation_requires_skill_fields_only_for_nodes_present(self):
        review_only = (
            "    clarify:\n      next: [review]\n"
            "    review:\n      next: [succeeded]\n"
            "    succeeded:\n      terminal: true\n"
            "    failed:\n      terminal: true\n"
        )
        result = self._machine_validate(review_only, "review_skill: review\n")
        self.assertEqual(result.returncode, 0, result.stderr)

        spec_node = (
            "    clarify:\n      next: [spec]\n"
            "    spec:\n      next: [succeeded]\n"
            "    succeeded:\n      terminal: true\n"
            "    failed:\n      terminal: true\n"
        )
        result = self._machine_validate(spec_node, "review_skill: review\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("spec_skill", result.stderr)

    def test_strict_validation_requires_test_skill_for_triage_node(self):
        triage_node = (
            "    clarify:\n      next: [triage]\n"
            "    triage:\n      next: [succeeded]\n"
            "    succeeded:\n      terminal: true\n"
            "    failed:\n      terminal: true\n"
        )
        result = self._machine_validate(triage_node, "review_skill: review\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("test_skill", result.stderr)

        result = self._machine_validate(triage_node, "test_skill: test\nreview_skill: review\n")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_codex_accepts_advisor_and_native_subagent_mechanisms(self):
        party = ("debate_parties:\n  - id: critic\n    label: Critic\n"
                 "    prompt: Find counterexamples.\n    mechanism: {mechanism}\n")
        config = "debate_party_config:\n  parties:\n    critic:\n      mechanism: {mechanism}\n"
        for mechanism in ("advisor", "native_subagent"):
            for extra in ("debate_party_config: {}\n" + party.format(mechanism=mechanism),
                          config.format(mechanism=mechanism)):
                result = self._validate(extra)
                self.assertEqual(result.returncode, 0, f"{extra}\n{result.stderr}")
        for extra in ("debate_party_config: {}\n" + party.format(mechanism="bogus"),
                      config.format(mechanism="bogus")):
            result = self._validate(extra)
            self.assertEqual(result.returncode, 1, extra)
            self.assertIn("mechanism", result.stderr)
            self.assertIn("must be one of: advisor, native_subagent", result.stderr)

    def test_codex_refused_mechanism_names_the_party_and_the_bad_value(self):
        party = ("debate_parties:\n  - id: critic\n    label: Critic\n"
                 "    prompt: Find counterexamples.\n    mechanism: bogus\n")
        result = self._validate("debate_party_config: {}\n" + party)
        self.assertEqual(result.returncode, 1)
        self.assertIn("critic", result.stderr)
        self.assertIn("bogus", result.stderr)

    def test_codex_refused_mechanism_in_party_config_names_the_bad_value(self):
        config = "debate_party_config:\n  parties:\n    critic:\n      mechanism: bogus\n"
        result = self._validate(config)
        self.assertEqual(result.returncode, 1)
        self.assertIn("bogus", result.stderr)

    def test_settlement_accepts_consistent_advisor_roles_and_seats(self):
        for extra in (
            "debate_party_config: {}\n" + ALL_NATIVE,
            "debate_party_config: {}\n",
            "debate_party_config: {}\ncodex_role: adversarial reviewer\n",
            _roles("adversarial-reviewer", "refuter", "gap-hunter")
            + "converge_seats: {r2: advisor}\n" + ADVISOR_PARTY,
            "debate_party_config: {}\nconverge_seats: {r2: advisor}\n",
        ):
            result = self._validate(extra)
            self.assertEqual(result.returncode, 0, f"{extra}\n{result.stderr}")

    def test_settlement_refuses_advisor_role_without_its_seat_or_party(self):
        party = "debate_party_config:\n  parties:\n    {role}:\n      {field}\n"
        cases = (
            (_roles("refuter") + "converge_seats: {r2: native_subagent}\n"
             "debate_party_config: {}\n", ROSTER,
             ("advisor_roles", "names refuter but converge_seats.r2 is native_subagent",
              "set converge_seats.r2: advisor")),
            (_roles("gap-hunter") + "debate_party_config: {}\n", ROSTER,
             ("names gap-hunter but converge_seats.gap-hunter is native_subagent",)),
            (_roles("adversarial-reviewer")
             + party.format(role="adversarial-reviewer", field="label: Adversary"), ROSTER,
             ("debate_party_config.parties.adversarial-reviewer.mechanism",
              "set debate_party_config.parties.adversarial-reviewer.mechanism: advisor")),
            (_roles("independent-reviewer")
             + party.format(role="independent-reviewer", field="mechanism: native_subagent"),
             ROSTER,
             ("debate_party_config.parties.independent-reviewer.mechanism",
              "mechanism is native_subagent")),
            (_roles("adversarial-reviewer") + ADVISOR_PARTY, "[main-agent, critic]",
             ("debate_roster", "add adversarial-reviewer to debate_roster")),
            (_roles("adversarial-reviewer") + ADVISOR_PARTY + "      enabled: false\n", ROSTER,
             ("debate_party_config.parties.adversarial-reviewer.enabled",
              "remove enabled: false")),
        )
        for extra, roster, fragments in cases:
            result = self._validate(extra, roster)
            self.assertEqual(result.returncode, 1, f"{extra}\n{result.stderr}")
            for fragment in fragments:
                self.assertIn(fragment, result.stderr)

    def test_settlement_refuses_every_advisor_seat_but_r2(self):
        for seat in ("main", "finder", "r1", "cutter"):
            for seats in (f"{{{seat}: advisor}}", f"{{{seat}: advisor, r2: advisor}}"):
                result = self._validate(f"debate_party_config: {{}}\nconverge_seats: {seats}\n")
                self.assertEqual(result.returncode, 1, f"{seats}\n{result.stderr}")
                self.assertIn(f"converge_seats.{seat}", result.stderr)
                self.assertIn("only r2 and gap-hunter may be advisor", result.stderr)
                self.assertIn(f"set converge_seats.{seat}: native_subagent", result.stderr)

    def test_settlement_lists_every_seat_problem_in_one_refusal(self):
        result = self._validate(
            "advisor_roles:\n  roles: [bogus, refuter, refuter]\n"
            "converge_seats: {r9: advisor, r1: robot, main: advisor}\n"
            "debate_party_config: {}\n")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.count("session validate refused"), 1, result.stderr)
        for fragment in ("unknown role 'bogus'", "duplicate roles refuter", "advisor_roles.brief",
                         "unknown seat 'r9'", "unknown mechanism 'robot'",
                         "converge_seats.main", "only r2 and gap-hunter may be advisor"):
            self.assertIn(fragment, result.stderr)

    def test_session_init_refuses_mismatched_seats_and_writes_no_ledger(self):
        with tempfile.TemporaryDirectory(prefix="engine-seat-init-") as tmp:
            path = Path(tmp) / "settlement.txt"
            path.write_text(self._settlement(
                _roles("refuter") + "converge_seats: {r2: native_subagent}\n"
                "debate_party_config: {}\n", task_folder=Path(tmp) / "task"))
            result = subprocess.run(
                [*TASK, "session", "init", "seat-run", "--dir", tmp,
                 "--settlement-file", str(path), "--prose"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("session init refused", result.stderr)
            self.assertIn("set converge_seats.r2: advisor", result.stderr)
            self.assertFalse((Path(tmp) / "seat-run.md").exists())

    def test_converge_seats_resolve_to_every_seat(self):
        empty = self._resolve_seats()
        self.assertCountEqual(empty["converge_seats"],
                              ["main", "finder", "r1", "r2", "gap-hunter", "cutter"])
        self.assertEqual(set(empty["converge_seats"].values()), {"native_subagent"})
        self.assertNotIn("inherited_seats", empty)
        both = self._resolve_seats(task="seats: {r2: advisor, gap-hunter: advisor}\n")
        self.assertEqual(both["converge_seats"]["gap-hunter"], "advisor")
        self.assertNotIn("inherited_seats", both)

    def test_converge_seats_resolve_omits_an_inherited_gap_hunter(self):
        payload = self._resolve_seats(task="seats: {r2: advisor}\n")
        self.assertEqual(payload["converge_seats"], {
            "main": "native_subagent", "finder": "native_subagent", "r1": "native_subagent",
            "r2": "advisor", "cutter": "native_subagent"})
        self.assertEqual(payload["inherited_seats"], {"gap-hunter": "r2"})
        self.assertIn("write `converge_seats` into settlement verbatim", payload["next"])
        self.assertIn("advisor_roles", payload["next"])
        self.assertIn("do not add an inherited seat", payload["next"])
        self.assertIn("only `r2` and `gap-hunter` may be `advisor`", payload["next"])
        prose = self._resolve_seats_output(None, None, "seats: {r2: advisor}\n")
        self.assertIn("SEAT      r2 advisor\n", prose)
        self.assertIn("SEAT      gap-hunter advisor (inherited from r2)\n", prose)
        self.assertIn("SEAT      main native_subagent\n", prose)
        self.assertTrue(prose.rstrip("\n").splitlines()[-1].startswith("next: write `converge_seats`"))
        accepted = self._validate(_roles("refuter", "gap-hunter") + "debate_party_config: {}\n"
                                  f"converge_seats: {json.dumps(payload['converge_seats'])}\n")
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

    def test_settlement_accepts_an_advisor_gap_hunter_with_its_own_launcher(self):
        accepted = self._validate(
            "advisor_roles:\n  roles: [gap-hunter]\n  brief: Act only in these roles.\n"
            "  startup: deferred\n  launcher: start-advisor\n"
            "  launchers: {gap-hunter: 'start-advisor {seat}'}\n"
            "converge_seats: {r2: native_subagent, gap-hunter: advisor}\ndebate_party_config: {}\n")
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

    def test_resolved_converge_seats_validate_in_settlement(self):
        unknown = self._resolve_seats(task="seats: {r9: advisor}\n")["converge_seats"]
        self.assertEqual(unknown["r9"], "advisor")
        refused = self._validate(f"debate_party_config: {{}}\nconverge_seats: {json.dumps(unknown)}\n")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("unknown seat 'r9'", refused.stderr)
        seats = self._resolve_seats(task="seats: {r2: advisor}\n")["converge_seats"]
        accepted = self._validate(_roles("refuter", "gap-hunter") + "debate_party_config: {}\n"
                                  f"converge_seats: {json.dumps(seats)}\n")
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

    def test_task_layer_seats_override_user_and_project_layers(self):
        native = "seats: {main: native_subagent, finder: native_subagent, r1: native_subagent, " \
                 "r2: native_subagent, cutter: native_subagent}\n"
        payload = self._resolve_seats(user="seats: {r2: advisor}\n",
                                      project="seats: {r2: advisor}\n", task=native)
        self.assertEqual(payload["converge_seats"]["r2"], "native_subagent")

    def test_resolved_party_config_strips_only_model_and_profile(self):
        with tempfile.TemporaryDirectory(prefix="engine-debate-config-") as tmp:
            root = Path(tmp)
            task = root / "task.yaml"
            task.write_text("parties:\n  critic:\n    enable: false\n    profile: p\n")
            result = subprocess.run(
                [*TASK, "config", "resolve", "--name", "debate-parties",
                 "--project-root", str(root), "--user-config", str(root / "none.yaml"),
                 "--project-config", str(root / "none.yaml"),
                 "--task-config-file", str(task), "--json"],
                capture_output=True, text=True, check=True,
            )
            payload = json.loads(result.stdout)
        self.assertEqual(payload["debate_party_config"], {"parties": {"critic": {"enable": False}}})
        self.assertIn("debate_party_config", payload["next"])

    def test_resolved_party_config_with_models_validates_in_settlement(self):
        with tempfile.TemporaryDirectory(prefix="engine-debate-config-") as tmp:
            root = Path(tmp)
            task = root / "task.yaml"
            task.write_text(
                "defaults:\n  model: base-model\n"
                "parties:\n  critic:\n    model: party-model\n"
                "    profile: reviewer\n    label: Critic\n"
                "    mechanism: native_subagent\n    enabled: true\n"
            )
            result = subprocess.run(
                [*TASK, "config", "resolve", "--name", "debate-parties",
                 "--project-root", str(root), "--user-config", str(root / "none.yaml"),
                 "--project-config", str(root / "none.yaml"),
                 "--task-config-file", str(task), "--report", "models", "--json"],
                capture_output=True, text=True, check=True,
            )
            payload = json.loads(result.stdout)
            self.assertEqual(payload["model_report"][1]["model"], "party-model")
            config = payload["debate_party_config"]
            self.assertEqual(config, {"parties": {"critic": {
                "label": "Critic", "mechanism": "native_subagent", "enabled": True}}})
            settlement = (
                "task_type: ticket-to-pr\napproach: fixture\nprinciples: none\n"
                "goal:\n  succeeded: done\n  failed: never\n"
                "state_machine: |\n  name: smoke\n  nodes:\n    clarify:\n"
                "      next: [succeeded]\n    succeeded:\n      terminal: true\n"
                "    failed:\n      terminal: true\n"
                "request_assessment: fixture\nsource_of_truth:\n  scope: fixture\n"
                "debate_threshold: fixture\ndebate_round_cap: 1\n"
                "convergence_policy: unanimous\nconsented_stop_allowed: true\n"
                f"debate_party_config: {json.dumps(config)}\n"
                "spec_skill: spec\ntest_skill: test\nreview_skill: review\n"
                "review_fix_mode: accepted_only\n"
                "autonomy:\n  no_further_questions: true\n  permitted_mutations: [run tests]\n"
                "debate_roster: [main-agent, critic]\n"
                "debate_parties:\n  - id: critic\n    label: Critic\n"
                "    prompt: Find counterexamples.\n    mechanism: native_subagent\n"
                f"session_dir: {root.resolve()}\n"
                f"task_folder: {(root / 'task').resolve()}\n"
            )
            path = root / "settlement.txt"
            path.write_text(settlement)
            result = subprocess.run(
                [*TASK, "session", "validate", "cfg-run", "--dir", tmp,
                 "--settlement-file", str(path), "--prose"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_config_cli_merges_reviewer_config_and_reports_models(self):
        with tempfile.TemporaryDirectory(prefix="engine-debate-config-") as tmp:
            root = Path(tmp)
            user = root / "user.yaml"
            project = root / "project.yaml"
            task = root / "task.yaml"
            user.write_text("defaults:\n  model: base-model\n")
            project.write_text(
                "defaults:\n  reasoning_effort: high\n"
                "parties:\n  independent-reviewer:\n    model: project-model\n"
            )
            task.write_text(
                "parties:\n  independent-reviewer:\n    profile: reviewer\n"
                "    label: Independent reviewer\n"
                "    prompt: Verify the proposal independently.\n"
                "    enabled: true\n"
            )
            result = subprocess.run(
                [*TASK, "config", "resolve", "--name", "debate-parties",
                 "--project-root", str(root),
                 "--user-config", str(user),
                 "--project-config", str(project),
                 "--task-config-file", str(task), "--report", "models", "--json"],
                capture_output=True, text=True, check=True,
            )
            payload = json.loads(result.stdout)
            self.assertEqual(
                payload["effective"]["parties"]["independent-reviewer"]["profile"],
                "reviewer",
            )
            self.assertEqual(
                payload["effective"]["parties"]["independent-reviewer"]["label"],
                "Independent reviewer",
            )
            report = {entry["path"]: entry for entry in payload["model_report"]}
            self.assertEqual(report["parties.independent-reviewer"]["model"], "project-model")
            self.assertEqual(report["parties.independent-reviewer"]["profile"], "reviewer")
            self.assertEqual(report["defaults"]["model"], "base-model")

    def test_config_cli_merges_arbitrary_mapping_shapes(self):
        with tempfile.TemporaryDirectory(prefix="engine-config-") as tmp:
            root = Path(tmp)
            user = root / "user.yaml"
            project = root / "project.yaml"
            task = root / "task.yaml"
            user.write_text("scalar: user\nmapping:\n  keep: user\n  replace: user\nitems: [user]\n")
            project.write_text("mapping:\n  replace: project\nitems: [project]\n")
            task.write_text("scalar: task\nmapping:\n  add: task\n")
            result = subprocess.run(
                [*TASK, "config", "resolve", "--name", "arbitrary",
                 "--project-root", str(root), "--user-config", str(user),
                 "--project-config", str(project), "--task-config-file", str(task),
                 "--json"], capture_output=True, text=True, check=True,
            )
            effective = json.loads(result.stdout)["effective"]
            self.assertEqual(effective["scalar"], "task")
            self.assertEqual(effective["mapping"], {
                "keep": "user", "replace": "project", "add": "task",
            })
            self.assertEqual(effective["items"], ["project"])

    def test_spec_review_settlement_fields_are_optional_and_shaped(self):
        with tempfile.TemporaryDirectory(prefix="engine-spec-review-fields-") as tmp:
            root = Path(tmp)
            settlement = root / "settlement.txt"
            settlement.write_text(
                "task_type: ticket-to-pr\nrequest_assessment: fixture\n"
                "approach: fixture\nprinciples: none\nsource_of_truth:\n  scope: fixture\n"
                "debate_threshold: fixture\ndebate_round_cap: 1\n"
                "convergence_policy: unanimous\nconsented_stop_allowed: true\n"
                "debate_party_config: {}\ndebate_roster: [main-agent, independent-reviewer]\n"
                "spec_skill: spec\ntest_skill: test\nreview_skill: review\n"
                "spec_review_skill: spec-review\nspec_review_override: spec-review\n"
                "debate_mode: threshold\nreview_fix_mode: accepted_only\n"
                "autonomy:\n  no_further_questions: true\n  permitted_mutations: [run tests]\n"
                "goal:\n  succeeded: done\n  failed: never\n"
                "state_machine: |\n  name: smoke\n  nodes:\n    clarify:\n      next: [succeeded]\n"
                "    succeeded:\n      terminal: true\n    failed:\n      terminal: true\n"
                f"session_dir: {root.resolve()}\n"
                f"task_folder: {(root / 'task').resolve()}\n"
            )
            accepted = subprocess.run(
                [*TASK, "session", "validate", "spec-review-fields", "--dir", tmp,
                 "--settlement-file", str(settlement), "--prose"],
                capture_output=True, text=True, check=False,
            )
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

    def test_spec_review_angles_resolve_as_find_angles(self):
        angle_file = PLUGIN_DIR.parent / "spec" / "skills" / "spec-review" / "references" / "angles.yaml"
        result = subprocess.run(
            [*CONVERGE, "angles", "--tag", "find", "--angles", str(angle_file), "--json"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        find_ids = {row["id"] for row in json.loads(result.stdout)["angles"]}
        self.assertEqual(len(find_ids), 14)
        self.assertEqual(find_ids, {
            "request-criterion", "missing-requirement", "unresolved-term", "architecture-call",
            "architecture-choice", "simpler-alternative", "disproportionate-scope", "unverifiable-outcome",
            "implied-requirement", "design-assumption", "whole-design-alternative", "implementation-level",
            "value-lineage", "lifecycle-composition",
        })

        attack = subprocess.run(
            [*CONVERGE, "angles", "--tag", "attack", "--angles", str(angle_file), "--json"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(attack.returncode, 0, attack.stderr)
        attack_ids = {row["id"] for row in json.loads(attack.stdout)["angles"]}
        self.assertEqual(len(attack_ids), 20)
        self.assertEqual(attack_ids, {
            "evidence-sufficiency", "alternative-explanation", "independent-derivation", "source-authority",
            "cited-but-unread", "point-in-time", "provenance", "reachability", "absent-vs-default",
            "downstream-consumer", "inverse-reading", "intended-or-decided", "guarded-or-provided-elsewhere",
            "trigger-exists-today", "already-settled-or-old", "convention-or-preference", "existing-proof",
            "settled-elsewhere", "wrong-outcome-test", "style-not-defect",
        })
