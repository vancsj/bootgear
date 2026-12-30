"""Shared Engine settlement and configuration contracts on every host."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import yaml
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


@pytest.mark.parametrize('startup,launcher,status,problem', [
    pytest.param('direct', None, 0, None, id='direct'),
    pytest.param('deferred', 'start-advisor', 0, None, id='deferred'),
    pytest.param(None, None, 1, 'startup', id='missing-choice'),
    pytest.param('deferred', None, 1, 'launcher', id='missing-launcher'),
])
def test_advisor_startup_choice_validates_and_round_trips(case, startup, launcher, status, problem):
    settings = _roles('refuter').replace('  startup: direct\n', '')
    if startup:
        settings += f'  startup: {startup}\n'
    if launcher:
        settings += f'  launcher: {launcher}\n'
    settings += 'converge_seats: {r2: advisor}\ndebate_party_config: {}\n'
    result = case._validate(settings)
    case.assertEqual(result.returncode, status, result.stderr)
    if problem:
        case.assertIn(f'advisor_roles.{problem}', result.stderr)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'settlement.yaml'
            path.write_text(case._settlement(settings, task_folder=root / 'task'))
            init = subprocess.run([*case.task_command, 'session', 'init', 'startup-run', '--dir', tmp,
                                   '--settlement-file', str(path)], capture_output=True, text=True, check=False)
            case.assertEqual(init.returncode, 0, init.stderr)
            read = subprocess.run([*case.task_command, 'session', 'read', 'startup-run', '--dir', tmp,
                                   '--section', 'settlement', '--json'], capture_output=True, text=True, check=True)
            case.assertIn(f'startup: {startup}', read.stdout)
            if launcher:
                case.assertIn(f'launcher: {launcher}', read.stdout)


@pytest.mark.parametrize("party,label,mechanism,misspelt", (
    pytest.param("independent-reviewer", "Independent reviewer", None, False, id="reviewer-default"),
    pytest.param("independent-reviewer", "Independent reviewer", "native_subagent", False, id="reviewer-native"),
    pytest.param("critic", "Critic", "native_subagent", False, id="critic-native"),
    pytest.param("adversarial-reviewer", "Adversary", None, True, id="misspelt-field"),
))
def test_resolved_party_config_with_models_validates_in_settlement(case, party, label, mechanism, misspelt):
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
        if misspelt:
            settings = f"defaults:\n  model: base-model\nparties:\n  {party}:\n    enable: false\n    model: party-model\n    profile: reviewer\n"
        model = {"pi": "provider/model", "claude": "opus", "codex": "party-model"}[case.host]
        task.write_text(settings.replace("party-model", model))
        result = subprocess.run(
            [*case.task_command, "config", "resolve", "--name", "debate-parties",
             "--project-root", str(root), "--user-config", str(root / "none.yaml"),
             "--project-config", str(root / "none.yaml"),
             "--task-config-file", str(task), "--report", "models", "--json"],
            capture_output=True, text=True, check=True,
        )
        payload = json.loads(result.stdout)
    case.assertEqual(payload["model_report"][1]["model"], model)
    config = payload["debate_party_config"]
    expected: dict[str, str | bool] = {"label": label, "enabled": True}
    if mechanism:
        expected["mechanism"] = mechanism
    if misspelt:
        expected = {'enable': False}
    expected["model"] = model
    case.assertEqual(config, {"parties": {party: expected}})
    case.assertIn('debate_party_config', payload['next'])
    custom = party == "critic"
    result = case._validate(
        f"debate_party_config: {json.dumps(config)}\n" + case._party(mechanism if custom else "advisor"),
        "[main-agent, critic]" if custom else ROSTER)
    case.assertEqual(result.returncode, int(misspelt), result.stderr)
    if misspelt:
        case.assertIn(f'debate_party_config.parties.{party}', result.stderr)


@pytest.mark.parametrize('node,skills,status,problem', [
    pytest.param('review', 'review_skill: review\n', 0, None, id='review-only'),
    pytest.param('spec', 'review_skill: review\n', 1, 'spec_skill', id='missing-spec-skill'),
    pytest.param('triage', 'review_skill: review\n', 1, 'test_skill', id='missing-test-skill'),
    pytest.param('triage', 'test_skill: test\nreview_skill: review\n', 0, None, id='triage-skills'),
])
def test_strict_validation_requires_skill_fields_only_for_nodes_present(case, node, skills, status, problem):
    nodes = (f'    clarify:\n      next: [{node}]\n    {node}:\n      next: [succeeded]\n'
             '    succeeded:\n      terminal: true\n    failed:\n      terminal: true\n')
    result = case._machine_validate(nodes, skills)
    case.assertEqual(result.returncode, status, result.stderr)
    if problem:
        case.assertIn(problem, result.stderr)


def test_settlement_refuses_advisor_role_without_its_seat_or_party(case):
    party = 'debate_party_config:\n  parties:\n    {role}:\n      {field}\n'
    for name, extra, roster, problems in (
        ('native-refuter', _roles('refuter') + 'converge_seats: {r2: native_subagent}\ndebate_party_config: {}\n',
         ROSTER, ('advisor_roles', 'refuter', 'converge_seats.r2', 'native_subagent', 'advisor')),
        ('missing-gap-seat', _roles('gap-hunter') + 'debate_party_config: {}\n',
         ROSTER, ('gap-hunter', 'converge_seats.gap-hunter', 'native_subagent')),
        ('missing-mechanism', _roles('adversarial-reviewer') + party.format(role='adversarial-reviewer', field='label: Adversary'),
         ROSTER, ('debate_party_config.parties.adversarial-reviewer.mechanism', 'advisor')),
        ('native-party', _roles('independent-reviewer') + party.format(role='independent-reviewer', field='mechanism: native_subagent'),
         ROSTER, ('debate_party_config.parties.independent-reviewer.mechanism', 'native_subagent')),
        ('missing-roster-party', _roles('adversarial-reviewer') + ADVISOR_PARTY, '[main-agent, critic]',
         ('debate_roster', 'adversarial-reviewer')),
        ('disabled-party', _roles('adversarial-reviewer') + ADVISOR_PARTY + '      enabled: false\n',
         ROSTER, ('debate_party_config.parties.adversarial-reviewer.enabled', 'enabled: false')),
        ('all-native', 'debate_party_config: {}\n' + ALL_NATIVE, ROSTER, ()),
        ('defaults', 'debate_party_config: {}\n', ROSTER, ()),
        ('consistent-roles', _roles('adversarial-reviewer', 'refuter', 'gap-hunter') + 'converge_seats: {r2: advisor}\n' + ADVISOR_PARTY,
         ROSTER, ()),
        ('unassigned-advisor', 'debate_party_config: {}\nconverge_seats: {r2: advisor}\n', ROSTER, ()),
        ('grouped-problems', ('advisor_roles:\n  roles: [bogus, refuter, refuter]\n'
         'converge_seats: {r9: advisor, r1: robot, main: advisor}\ndebate_party_config: {}\n'), ROSTER,
         ('bogus', 'refuter', 'advisor_roles.roles', 'advisor_roles.brief', 'r9', 'robot',
          'converge_seats.r1', 'converge_seats.main', 'r2', 'gap-hunter')),
        ('dedicated-gap-launcher', ('advisor_roles:\n  roles: [gap-hunter]\n  brief: Act only in these roles.\n'
         '  startup: deferred\n  launcher: start-advisor\n  launchers: {gap-hunter: "start-advisor {seat}"}\n'
         'converge_seats: {r2: native_subagent, gap-hunter: advisor}\ndebate_party_config: {}\n'), ROSTER, ()),
    ):
        with case.subTest(case=name):
            result = case._validate(extra, roster)
            case.assertEqual(result.returncode, int(bool(problems)), result.stderr)
            for problem in problems:
                case.assertIn(problem, result.stderr)
            if problems:
                case.assertEqual(result.stderr.count('session validate refused'), 1, result.stderr)


def test_settlement_refuses_an_advisor_on_every_other_seat(case):
    for seat in ("main", "finder", "r1", "cutter"):
        for seats in (f"{{{seat}: advisor}}", f"{{{seat}: advisor, r2: advisor}}"):
            result = case._validate(f"debate_party_config: {{}}\nconverge_seats: {seats}\n")
            case.assertEqual(result.returncode, 1, f"{seats}\n{result.stderr}")
            case.assertIn(f"converge_seats.{seat}", result.stderr)
            for value in ("r2", "gap-hunter", "advisor", "native_subagent"):
                case.assertIn(value, result.stderr)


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
    native = 'seats: {main: native_subagent, finder: native_subagent, r1: native_subagent, r2: native_subagent, cutter: native_subagent}\n'
    for name, user, project, task, expected, roles, problem in (
        ('defaults', None, None, None, {'r2': 'native_subagent', 'gap-hunter': 'native_subagent'}, '', None),
        ('explicit-advisors', None, None, 'seats: {r2: advisor, gap-hunter: advisor}\n',
         {'r2': 'advisor', 'gap-hunter': 'advisor'}, _roles('refuter', 'gap-hunter'), None),
        ('inherited-advisor', None, None, 'seats: {r2: advisor}\n',
         {'r2': 'advisor'}, _roles('refuter', 'gap-hunter'), None),
        ('unknown-seat', None, None, 'seats: {r9: advisor}\n', {'r9': 'advisor'}, '', 'r9'),
        ('task-override', 'seats: {r2: advisor}\n', 'seats: {r2: advisor}\n', native,
         {'r2': 'native_subagent'}, '', None),
    ):
        with case.subTest(case=name):
            payload = case._resolve_seats(user=user, project=project, task=task)
            seats = payload['converge_seats']
            for seat, mechanism in expected.items():
                case.assertEqual(seats[seat], mechanism)
            if name == 'defaults':
                case.assertCountEqual(seats, ['main', 'finder', 'r1', 'r2', 'gap-hunter', 'cutter'])
                case.assertEqual(set(seats.values()), {'native_subagent'})
            if name in ('defaults', 'explicit-advisors'):
                case.assertNotIn('inherited_seats', payload)
            result = case._validate(roles + 'debate_party_config: {}\n' + f'converge_seats: {json.dumps(seats)}\n')
            case.assertEqual(result.returncode, int(problem is not None), result.stderr)
            if problem:
                case.assertIn(problem, result.stderr)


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


def test_config_cli_merges_reviewer_config_and_reports_models(case):
    with tempfile.TemporaryDirectory(prefix="engine-debate-config-") as tmp:
        root = Path(tmp)
        user = root / "user.yaml"
        project = root / "project.yaml"
        task = root / "task.yaml"
        user.write_text("defaults:\n  model: base-model\nitems: [user]\n")
        project.write_text(
            "items: [project]\ndefaults:\n  reasoning_effort: high\n"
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
        case.assertEqual(payload['effective']['items'], ['project'])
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
    if location == 'debate_party_config' and mechanism == 'bogus':
        extra += '      label: 3\n'
    result = case._validate(extra)
    if location == 'debate_party_config' and mechanism == 'bogus':
        case.assertIn('2 problem(s)', result.stderr)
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
    case.assertEqual(find_ids, {
        "request-against-itself", "spec-vs-request", "spec-vs-spec", "spec-vs-contract", "external-harm",
        "missing-requirement", "architecture-call", "unverifiable-outcome",
        "implied-requirement", "whole-design-alternative",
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


def test_native_role_settings_merge_and_survive_recall(case, tmp_path):
    """R004, R006: native dispatch uses the settled roles even after task settings change."""
    model = {"pi": "provider/model", "claude": "opus", "codex": "writer-model"}[case.host]
    user, project, task = (tmp_path / name for name in ("user", "project", "task"))
    user.write_text(f"native_profiles:\n  spec-author: {{model: {model}, effort: low}}\n")
    project.write_text(f"native_profiles:\n  impl: {{model: {model}}}\nparties:\n  independent-reviewer: {{model: {model}}}\n")
    task.write_text("native_profiles:\n  spec-author: {effort: high}\n  impl: {effort: medium}\n"
                    "parties:\n  independent-reviewer: {effort: high}\n")

    def call(*args):
        return json.loads(subprocess.check_output([*case.task_command, *args, "--json"], text=True))

    result = call("config", "resolve", "--name", "debate-parties", "--user-config", str(user),
                  "--project-config", str(project), "--task-config-file", str(task), "--report", "models")
    strong = {"model": model, "effort": "high"}
    assert result["native_profiles"] == {"spec-author": strong, "impl": {"model": model, "effort": "medium"}}
    assert result["debate_party_config"]["parties"]["independent-reviewer"] == strong
    assert {row["path"]: row["effort"] for row in result["model_report"]} == {
        "native_profiles.spec-author": "high", "native_profiles.impl": "medium", "parties.independent-reviewer": "high"}
    settings = {key: result[key] for key in ("native_profiles", "debate_party_config")}
    source = tmp_path / "settlement"
    source.write_text(case._settlement(yaml.safe_dump(settings), task_folder=tmp_path / "work"))
    call("session", "init", "roles", "--dir", str(tmp_path), "--settlement-file", str(source))
    task.write_text("{}")
    recall = call("session", "recall", "roles", "--dir", str(tmp_path))
    saved = yaml.safe_load("\n".join(recall["settlement"]))
    assert {key: saved[key] for key in settings} == settings
    for role, effort in (("spec-author", "high"), ("impl", "medium"), ("parties.independent-reviewer", "high")):
        expected = {"model": model, "effort": effort}
        if case.host == "codex":
            expected = {"model": model, "fork_turns": "none", "reasoning_effort": effort}
        if case.host == "pi":
            expected["role"] = {"spec-author": "writer", "impl": "impl"}.get(role, "debate")
        assert recall["native_launch"][role] == expected


def test_invalid_native_profiles_are_reported_together(case):
    result = case._validate("native_profiles: {main: {}, impl: {effort: extreme, typo: high}, spec-author: {model: false}}\n"
                            "debate_party_config: {parties: {critic: {model: ' ', effort: true}}}\n")
    assert result.returncode == 1
    for key in ("native_profiles.main", "impl.typo", "impl.effort", "spec-author.model", "critic.model", "critic.effort"):
        assert key in result.stderr


def test_native_model_defaults_and_advisor_routing(case):
    assert case._resolve_parties("{}")["debate_party_config"] == {}
    config = case._resolve_parties("parties:\n  main-agent: {model: ignored}\n"
                                  "  critic: {mechanism: advisor, model: external, effort: high}\n")
    assert config["debate_party_config"]["parties"] == {"main-agent": {}, "critic": {"mechanism": "advisor"}}


def test_native_host_limits():
    claude = EngineContractCase("claude")
    for alias in ("haiku", "sonnet", "opus", "fable"):
        valid = claude._validate(f"native_profiles: {{impl: {{model: {alias}}}}}\ndebate_party_config: {{}}\n")
        assert valid.returncode == 0, valid.stderr
    bad = claude._validate("native_profiles: {impl: {model: full-model-id}}\ndebate_party_config: {}\n")
    assert bad.returncode == 1 and "impl.model" in bad.stderr
    pi = EngineContractCase("pi")
    profile = "native_profiles: {impl: {effort: off}}\ndebate_party_config: {}\n"
    bad = pi._validate(profile)
    assert bad.returncode == 1 and '"off"' in bad.stderr
    assert pi._validate(profile.replace("off", '"off"')).returncode == 0


def test_null_party_config_is_refused(case):
    result = case._validate("debate_party_config: null\n")
    assert result.returncode == 1 and "debate_party_config" in result.stderr


def test_custom_advisor_omits_native_launch(case, tmp_path):
    extra = case._party("advisor") + "debate_party_config: {parties: {critic: {effort: high}}}\n"
    source = tmp_path / "settlement"
    source.write_text(case._settlement(extra, task_folder=tmp_path / "work"))
    subprocess.run([*case.task_command, "session", "init", "roles", "--dir", str(tmp_path),
                    "--settlement-file", str(source)], check=True, capture_output=True)
    result = subprocess.check_output([*case.task_command, "session", "recall", "roles", "--dir", str(tmp_path), "--json"])
    assert "native_launch" not in json.loads(result)
