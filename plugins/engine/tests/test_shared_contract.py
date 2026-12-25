"""Shared Engine settlement and configuration contracts on every host."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from bootgear_cli import runtime
from contract_test_support import (
    ADVISOR_PARTY,
    ALL_NATIVE,
    ROSTER,
    EngineContractCase,
    _roles,
)
from gear_commands import command as gear_command


@pytest.fixture(params=("claude", "codex", "pi"))
def case(request):
    return EngineContractCase(request.param)


def test_advisor_startup_choice_validates_and_round_trips(case):
    for startup in ("direct", "deferred"):
        with case.subTest(startup=startup), tempfile.TemporaryDirectory() as tmp:
            settings = _roles("refuter").replace("  startup: direct\n", "") + f"  startup: {startup}\n"
            if startup == "deferred":
                settings += "  launcher: start-advisor\n"
            settings += "converge_seats: {r2: advisor}\ndebate_party_config: {}\n"
            case.assertEqual(case._validate(settings).returncode, 0)
            root = Path(tmp)
            path = root / "settlement.yaml"
            path.write_text(case._settlement(settings, task_folder=root / "task"))
            init = subprocess.run([*case.task_command, "session", "init", "startup-run", "--dir", tmp,
                                   "--settlement-file", str(path)],
                                  capture_output=True, text=True, check=False)
            case.assertEqual(init.returncode, 0, init.stderr)
            read = subprocess.run([*case.task_command, "session", "read", "startup-run", "--dir", tmp,
                                   "--section", "settlement", "--json"],
                                  capture_output=True, text=True, check=True)
            case.assertIn(f"startup: {startup}", read.stdout)
            if startup == "deferred":
                case.assertIn("launcher: start-advisor", read.stdout)


def test_advisor_startup_requires_a_choice_and_a_deferred_launcher(case):
    for options, field in (("", "startup"), ("  startup: later\n", "startup"),
                           ("  startup: deferred\n", "launcher")):
        with case.subTest(options=options):
            settings = (_roles("refuter").replace("  startup: direct\n", "") + options
                        + "converge_seats: {r2: advisor}\ndebate_party_config: {}\n")
            result = case._validate(settings)
            case.assertEqual(result.returncode, 1, result.stdout)
            case.assertIn(f"advisor_roles.{field}", result.stderr)


@pytest.mark.parametrize("party,label,mechanism", (
    ("independent-reviewer", "Independent reviewer", None),
    ("independent-reviewer", "Independent reviewer", "native_subagent"),
    ("critic", "Critic", "native_subagent"),
))
def test_resolved_party_config_with_models_validates_in_settlement(case, party, label, mechanism):
    with tempfile.TemporaryDirectory(prefix="engine-debate-config-") as tmp:
        root = Path(tmp)
        task = root / "task.yaml"
        settings = (
            "defaults:\n  model: base-model\n"
            f"parties:\n  {party}:\n    model: party-model\n"
            f"    profile: reviewer\n    label: {label}\n"
            "    enabled: true\n"
        )
        if mechanism:
            settings += f"    mechanism: {mechanism}\n"
        task.write_text(settings)
        result = subprocess.run(
            [*case.task_command, "config", "resolve", "--name", "debate-parties",
             "--project-root", str(root), "--user-config", str(root / "none.yaml"),
             "--project-config", str(root / "none.yaml"),
             "--task-config-file", str(task), "--report", "models", "--json"],
            capture_output=True, text=True, check=True,
        )
        payload = json.loads(result.stdout)
    case.assertEqual(payload["model_report"][1]["model"], "party-model")
    config = payload["debate_party_config"]
    expected = {"label": label, "enabled": True}
    if mechanism:
        expected["mechanism"] = mechanism
    case.assertEqual(config, {"parties": {party: expected}})
    custom = party == "critic"
    result = case._validate(
        f"debate_party_config: {json.dumps(config)}\n" + case._party(mechanism if custom else "advisor"),
        "[main-agent, critic]" if custom else ROSTER)
    case.assertEqual(result.returncode, 0, result.stderr)


def test_resolved_party_config_keeps_misspelt_fields_for_validation(case):
    payload = case._resolve_parties(
        "parties:\n  adversarial-reviewer:\n    enable: false\n    model: m\n    profile: p\n")
    config = payload["debate_party_config"]
    case.assertEqual(config, {"parties": {"adversarial-reviewer": {"enable": False}}})
    result = case._validate(f"debate_party_config: {json.dumps(config)}\n" + case._party("advisor"))
    case.assertEqual(result.returncode, 1)
    case.assertIn("debate_party_config.parties.adversarial-reviewer", result.stderr)


def test_strict_validation_requires_skill_fields_only_for_nodes_present(case):
    review_only = (
        "    clarify:\n      next: [review]\n"
        "    review:\n      next: [succeeded]\n"
        "    succeeded:\n      terminal: true\n"
        "    failed:\n      terminal: true\n"
    )
    result = case._machine_validate(review_only, "review_skill: review\n")
    case.assertEqual(result.returncode, 0, result.stderr)

    spec_node = (
        "    clarify:\n      next: [spec]\n"
        "    spec:\n      next: [succeeded]\n"
        "    succeeded:\n      terminal: true\n"
        "    failed:\n      terminal: true\n"
    )
    result = case._machine_validate(spec_node, "review_skill: review\n")
    case.assertEqual(result.returncode, 1)
    case.assertIn("spec_skill", result.stderr)


def test_strict_validation_requires_test_skill_for_triage_node(case):
    triage_node = (
        "    clarify:\n      next: [triage]\n"
        "    triage:\n      next: [succeeded]\n"
        "    succeeded:\n      terminal: true\n"
        "    failed:\n      terminal: true\n"
    )
    result = case._machine_validate(triage_node, "review_skill: review\n")
    case.assertEqual(result.returncode, 1)
    case.assertIn("test_skill", result.stderr)

    result = case._machine_validate(triage_node, "test_skill: test\nreview_skill: review\n")
    case.assertEqual(result.returncode, 0, result.stderr)


def test_resolved_party_config_json_names_the_next_step(case):
    payload = case._resolve_parties("parties:\n  critic:\n    label: Critic\n")
    case.assertIn("debate_party_config", payload["next"])


def test_bad_mechanism_reported_alongside_type_error(case):
    config = ("debate_party_config:\n  parties:\n    adversarial-reviewer:\n"
              "      mechanism: bogus\n      label: 3\n")
    result = case._validate(config + case._party("advisor"))
    case.assertEqual(result.returncode, 1)
    case.assertIn("2 problem(s)", result.stderr)
    case.assertIn("adversarial-reviewer.mechanism", result.stderr)


def test_settlement_accepts_consistent_advisor_roles_and_seats(case):
    for extra in (
        "debate_party_config: {}\n" + ALL_NATIVE,
        "debate_party_config: {}\n",
        _roles("adversarial-reviewer", "refuter", "gap-hunter")
        + "converge_seats: {r2: advisor}\n" + ADVISOR_PARTY,
        "debate_party_config: {}\nconverge_seats: {r2: advisor}\n",
    ):
        result = case._validate(extra)
        case.assertEqual(result.returncode, 0, f"{extra}\n{result.stderr}")


def test_settlement_refuses_advisor_role_without_its_seat_or_party(case):
    party = "debate_party_config:\n  parties:\n    {role}:\n      {field}\n"
    cases = (
        (_roles("refuter") + "converge_seats: {r2: native_subagent}\n"
         "debate_party_config: {}\n", ROSTER,
         ("advisor_roles", "refuter", "converge_seats.r2", "native_subagent", "advisor")),
        (_roles("gap-hunter") + "debate_party_config: {}\n", ROSTER,
         ("gap-hunter", "converge_seats.gap-hunter", "native_subagent")),
        (_roles("adversarial-reviewer")
         + party.format(role="adversarial-reviewer", field="label: Adversary"), ROSTER,
         ("debate_party_config.parties.adversarial-reviewer.mechanism",
          "advisor")),
        (_roles("independent-reviewer")
         + party.format(role="independent-reviewer", field="mechanism: native_subagent"),
         ROSTER,
         ("debate_party_config.parties.independent-reviewer.mechanism",
          "native_subagent")),
        (_roles("adversarial-reviewer") + ADVISOR_PARTY, "[main-agent, critic]",
         ("debate_roster", "adversarial-reviewer")),
        (_roles("adversarial-reviewer") + ADVISOR_PARTY + "      enabled: false\n", ROSTER,
         ("debate_party_config.parties.adversarial-reviewer.enabled",
          "enabled: false")),
    )
    for extra, roster, fragments in cases:
        result = case._validate(extra, roster)
        case.assertEqual(result.returncode, 1, f"{extra}\n{result.stderr}")
        for fragment in fragments:
            case.assertIn(fragment, result.stderr)


def test_settlement_refuses_an_advisor_on_every_other_seat(case):
    for seat in ("main", "finder", "r1", "cutter"):
        for seats in (f"{{{seat}: advisor}}", f"{{{seat}: advisor, r2: advisor}}"):
            result = case._validate(f"debate_party_config: {{}}\nconverge_seats: {seats}\n")
            case.assertEqual(result.returncode, 1, f"{seats}\n{result.stderr}")
            case.assertIn(f"converge_seats.{seat}", result.stderr)
            for value in ("r2", "gap-hunter", "advisor", "native_subagent"):
                case.assertIn(value, result.stderr)


def test_settlement_lists_every_seat_problem_in_one_refusal(case):
    result = case._validate(
        "advisor_roles:\n  roles: [bogus, refuter, refuter]\n"
        "converge_seats: {r9: advisor, r1: robot, main: advisor}\n"
        "debate_party_config: {}\n")
    case.assertEqual(result.returncode, 1)
    case.assertEqual(result.stderr.count("session validate refused"), 1, result.stderr)
    for fragment in ("bogus", "refuter", "advisor_roles.roles (2)", "advisor_roles.brief",
                     "r9", "robot", "converge_seats.r1", "converge_seats.main", "r2", "gap-hunter"):
        case.assertIn(fragment, result.stderr)


def test_session_init_refuses_mismatched_seats_and_writes_no_ledger(case):
    with tempfile.TemporaryDirectory(prefix="engine-seat-init-") as tmp:
        path = Path(tmp) / "settlement.txt"
        path.write_text(case._settlement(
            _roles("refuter") + "converge_seats: {r2: native_subagent}\n"
            "debate_party_config: {}\n", task_folder=Path(tmp) / "task"))
        result = subprocess.run(
            [*case.task_command, "session", "init", "seat-run", "--dir", tmp,
             "--settlement-file", str(path), "--prose"],
            capture_output=True, text=True, check=False,
        )
        case.assertEqual(result.returncode, 1, result.stderr)
        case.assertIn("session init refused", result.stderr)
        case.assertIn("converge_seats.r2", result.stderr)
        case.assertFalse((Path(tmp) / "seat-run.md").exists())


def test_converge_seats_resolve_to_every_seat(case):
    empty = case._resolve_seats()
    case.assertCountEqual(empty["converge_seats"],
                          ["main", "finder", "r1", "r2", "gap-hunter", "cutter"])
    case.assertEqual(set(empty["converge_seats"].values()), {"native_subagent"})
    case.assertNotIn("inherited_seats", empty)
    both = case._resolve_seats(task="seats: {r2: advisor, gap-hunter: advisor}\n")
    case.assertEqual(both["converge_seats"]["gap-hunter"], "advisor")
    case.assertNotIn("inherited_seats", both)


def test_converge_seats_resolve_omits_an_inherited_gap_hunter(case):
    payload = case._resolve_seats(task="seats: {r2: advisor}\n")
    case.assertEqual(payload["converge_seats"], {
        "main": "native_subagent", "finder": "native_subagent", "r1": "native_subagent",
        "r2": "advisor", "cutter": "native_subagent"})
    case.assertEqual(payload["inherited_seats"], {"gap-hunter": "r2"})
    for value in ("converge_seats", "advisor_roles", "inherited", "gap-hunter"):
        case.assertIn(value, payload["next"])
    prose = case._resolve_seats_output(None, None, "seats: {r2: advisor}\n")
    case.assertIn("SEAT      r2 advisor\n", prose)
    case.assertIn("SEAT      gap-hunter advisor (inherited from r2)\n", prose)
    case.assertIn("SEAT      main native_subagent\n", prose)
    case.assertTrue(prose.rstrip("\n").splitlines()[-1].startswith("next: "))


def test_settlement_accepts_an_advisor_gap_hunter_with_its_own_launcher(case):
    accepted = case._validate(
        "advisor_roles:\n  roles: [gap-hunter]\n  brief: Act only in these roles.\n"
        "  startup: deferred\n  launcher: start-advisor\n"
        "  launchers: {gap-hunter: 'start-advisor {seat}'}\n"
        "converge_seats: {r2: native_subagent, gap-hunter: advisor}\ndebate_party_config: {}\n")
    case.assertEqual(accepted.returncode, 0, accepted.stderr)


def test_resolved_converge_seats_validate_in_settlement(case):
    unknown = case._resolve_seats(task="seats: {r9: advisor}\n")["converge_seats"]
    case.assertEqual(unknown["r9"], "advisor")
    refused = case._validate(f"debate_party_config: {{}}\nconverge_seats: {json.dumps(unknown)}\n")
    case.assertEqual(refused.returncode, 1)
    case.assertIn("r9", refused.stderr)
    seats = case._resolve_seats(task="seats: {r2: advisor}\n")["converge_seats"]
    accepted = case._validate(_roles("refuter", "gap-hunter") + "debate_party_config: {}\n"
                              f"converge_seats: {json.dumps(seats)}\n")
    case.assertEqual(accepted.returncode, 0, accepted.stderr)


def test_task_layer_seats_override_user_and_project_layers(case):
    native = "seats: {main: native_subagent, finder: native_subagent, r1: native_subagent, " \
             "r2: native_subagent, cutter: native_subagent}\n"
    payload = case._resolve_seats(user="seats: {r2: advisor}\n",
                                  project="seats: {r2: advisor}\n", task=native)
    case.assertEqual(payload["converge_seats"]["r2"], "native_subagent")


def test_config_cli_merges_reviewer_config_and_reports_models(case):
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
            [*case.task_command, "config", "resolve", "--name", "debate-parties",
             "--project-root", str(root),
             "--user-config", str(user),
             "--project-config", str(project),
             "--task-config-file", str(task), "--report", "models", "--json"],
            capture_output=True, text=True, check=True,
        )
        payload = json.loads(result.stdout)
        case.assertEqual(
            payload["effective"]["parties"]["independent-reviewer"]["profile"],
            "reviewer",
        )
        case.assertEqual(
            payload["effective"]["parties"]["independent-reviewer"]["label"],
            "Independent reviewer",
        )
        party = payload["effective"]["parties"]["independent-reviewer"]
        case.assertEqual(party["model"], "project-model")
        case.assertEqual(party["prompt"], "Verify the proposal independently.")
        case.assertTrue(party["enabled"])
        report = {entry["path"]: entry for entry in payload["model_report"]}
        case.assertEqual(report["parties.independent-reviewer"]["model"], "project-model")
        case.assertEqual(report["parties.independent-reviewer"]["profile"], "reviewer")
        case.assertEqual(report["defaults"]["model"], "base-model")


def test_config_cli_merges_arbitrary_mapping_shapes(case):
    with tempfile.TemporaryDirectory(prefix="engine-config-") as tmp:
        root = Path(tmp)
        user = root / "user.yaml"
        project = root / "project.yaml"
        task = root / "task.yaml"
        user.write_text("scalar: user\nmapping:\n  keep: user\n  replace: user\nitems: [user]\n")
        project.write_text("mapping:\n  replace: project\nitems: [project]\n")
        task.write_text("scalar: task\nmapping:\n  add: task\n")
        result = subprocess.run(
            [*case.task_command, "config", "resolve", "--name", "arbitrary",
             "--project-root", str(root), "--user-config", str(user),
             "--project-config", str(project), "--task-config-file", str(task),
             "--json"], capture_output=True, text=True, check=True,
        )
        effective = json.loads(result.stdout)["effective"]
        case.assertEqual(effective["scalar"], "task")
        case.assertEqual(effective["mapping"], {
            "keep": "user", "replace": "project", "add": "task",
        })
        case.assertEqual(effective["items"], ["project"])


def test_spec_review_settlement_fields_are_optional_and_shaped(case):
    accepted = case._validate(
        "spec_review_skill: spec-review\nspec_review_override: spec-review\n"
        "debate_mode: threshold\ndebate_party_config: {}\n"
    )
    case.assertEqual(accepted.returncode, 0, accepted.stderr)
    refused = case._validate("debate_mode: later\n")
    case.assertEqual(refused.returncode, 1)
    case.assertIn("debate_mode", refused.stderr)

@pytest.mark.parametrize("location", ("debate_parties", "debate_party_config"))
@pytest.mark.parametrize("mechanism,returncode", (("advisor", 0), ("native_subagent", 0), ("bogus", 1), ("codex", 1)))
def test_party_mechanisms(case, location, mechanism, returncode):
    if location == "debate_parties":
        extra = "debate_party_config: {}\n" + case._party(mechanism)
    else:
        extra = ("debate_party_config:\n  parties:\n    critic:\n"
                 f"      mechanism: {mechanism}\n")
    result = case._validate(extra)
    case.assertEqual(result.returncode, returncode, result.stderr)
    if returncode:
        for field in (location, "mechanism", "critic", mechanism, "advisor", "native_subagent"):
            case.assertIn(field, result.stderr)


def test_shared_host_selects_user_config_and_explicit_path_wins():
    case = EngineContractCase("claude")
    with tempfile.TemporaryDirectory(prefix="engine-host-config-") as tmp:
        root = Path(tmp)
        for host in ("claude", "codex", "pi"):
            folder = root / (".pi/agent" if host == "pi" else f".{host}")
            folder.mkdir(parents=True)
            (folder / "profile.yaml").write_text(f"source: {host}\n")
        explicit = root / "explicit.yaml"
        explicit.write_text("source: explicit\n")
        data = root / "data"
        runtimes = data / "bootgear" / "runtimes"
        runtimes.parent.mkdir(parents=True)
        (runtimes.parent / "python").write_text(f"{sys.executable}\n")
        runtimes.symlink_to(runtime.environment_path().parent, target_is_directory=True)
        for host in ("claude", "codex", "pi"):
            for override in (False, True):
                with case.subTest(host=host, override=override):
                    args = [*gear_command("engine", "task", host), "config", "resolve", "--name", "profile",
                            "--project-root", str(root), "--json"]
                    if override:
                        args.extend(("--user-config", str(explicit)))
                    result = subprocess.run(
                        args, env={**{k: v for k, v in os.environ.items()
                                   if k not in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "PI_CODING_AGENT_DIR")}, "HOME": str(root), "XDG_DATA_HOME": str(data),
                                   "BOOTGEAR_HOST": host},
                        capture_output=True, text=True, check=True,
                    )
                    case.assertEqual(json.loads(result.stdout)["effective"]["source"],
                                     "explicit" if override else host)


def test_spec_review_angles_resolve_as_find_angles(case):
    angle_file = (Path(__file__).resolve().parents[2] / "spec" / "skills" /
                  "spec-review" / "references" / "angles.yaml")
    result = subprocess.run(
        [*gear_command("converge", "converge", case.host), "angles", "--tag", "find", "--angles", str(angle_file), "--json"],
        capture_output=True, text=True, check=False,
    )
    case.assertEqual(result.returncode, 0, result.stderr)
    find_ids = {row["id"] for row in json.loads(result.stdout)["angles"]}
    case.assertEqual(len(find_ids), 14)
    case.assertEqual(find_ids, {
        "request-criterion", "missing-requirement", "unresolved-term", "architecture-call",
        "architecture-choice", "simpler-alternative", "disproportionate-scope", "unverifiable-outcome",
        "implied-requirement", "design-assumption", "whole-design-alternative", "implementation-level",
        "value-lineage", "lifecycle-composition",
    })

    attack = subprocess.run(
        [*gear_command("converge", "converge", case.host), "angles", "--tag", "attack", "--angles", str(angle_file), "--json"],
        capture_output=True, text=True, check=False,
    )
    case.assertEqual(attack.returncode, 0, attack.stderr)
    attack_ids = {row["id"] for row in json.loads(attack.stdout)["angles"]}
    case.assertEqual(len(attack_ids), 20)
    case.assertEqual(attack_ids, {
        "evidence-sufficiency", "alternative-explanation", "independent-derivation", "source-authority",
        "cited-but-unread", "point-in-time", "provenance", "reachability", "absent-vs-default",
        "downstream-consumer", "inverse-reading", "intended-or-decided", "guarded-or-provided-elsewhere",
        "trigger-exists-today", "already-settled-or-old", "convention-or-preference", "existing-proof",
        "settled-elsewhere", "wrong-outcome-test", "style-not-defect",
    })
