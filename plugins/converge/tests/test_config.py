"""Layered converge.yaml: defaults, host user path, project, task; validation; the init
event's config snapshot and `refuters`."""
from __future__ import annotations

import json

import pytest
from converge import config as config_mod
from converge import ledger, model

from conftest import HOST, MAIN, Converge

# The built-in layer of the test host.
BASE = {**config_mod.DEFAULTS,
        **({"native_profiles": config_mod.CLAUDE_NATIVE_PROFILES} if HOST == "claude" else {})}

DEFAULT_CAPS = {"cut_rounds": 5, "per_lens": {"default": 50}, "agents": 5,
                "checks_per_batch": 225, "fresh_eye": 5, "batch_items": 30, "claims": 20}


def _effective(cv: Converge, *args: str, env: dict[str, str] | None = None) -> dict:
    out = cv("config", "resolve", "--project-root", str(cv.project), *args, env=env).stdout
    return json.loads(out)["effective"]


def _validate(cv: Converge, text: str, code: int = 2) -> str:
    layer = cv.root / "layer.yaml"
    layer.write_text(text)
    result = cv("config", "validate", "--project-root", str(cv.project), "--config", str(layer),
                code=code)
    return result.stderr if code else result.stdout


# -- defaults and layers ---------------------------------------------------------


def test_defaults(cv: Converge) -> None:
    eff = _effective(cv)
    assert eff == BASE
    assert eff["caps"] == DEFAULT_CAPS
    assert eff["steps"] == {"escalate": True, "gap_hunt": True, "cut": "both"}
    assert eff["angles"] == {"files": [], "disable": []}
    assert set(eff["cutoff"]) == {"report_rules", "lenses", "rereview", "cheap", "difficulty_basis"}
    assert eff["cutoff"]["difficulty_basis"] == "artifact"
    assert eff["cutoff"]["lenses"] == {"default": {
        "attack_if": [{"reach": ["normal", "crafted"],
                       "impact": ["security", "data-loss", "wrong-output"]},
                      {"reach": ["normal", "crafted"], "tier": ["reproduced"]}],
        "report_if": [{"status": ["survived", "disputed"], "reach": ["normal", "crafted"],
                       "impact": ["security", "data-loss", "wrong-output"]}],
        "choice_if": []}}
    assert eff["cutoff"]["rereview"] == {"lenses": {}}
    assert eff["cutoff"]["report_rules"] == []
    assert "CONFIG valid" in cv("config", "validate", "--project-root", str(cv.project)).stdout


def test_layers_merge_later_wins(cv: Converge) -> None:
    (cv.home / f".{HOST}").mkdir()
    (cv.home / f".{HOST}" / "converge.yaml").write_text(
        "caps: {per_lens: {default: 5}, cut_rounds: 4}\n")
    project_cfg = cv.project / ".bootgear" / "config"
    project_cfg.mkdir(parents=True)
    (project_cfg / "converge.yaml").write_text("caps: {per_lens: {security: 2}}\n")
    task = cv.root / "task.yaml"
    task.write_text("caps: {fresh_eye: 2}\nsteps: {cut: after, escalate: false}\n"
                    "cutoff: {lenses: {security: {report_if: [{impact: [security]}]}}}\n")
    eff = _effective(cv, "--config", str(task))
    assert eff["caps"] == {"cut_rounds": 4, "per_lens": {"default": 5, "security": 2},
                           "agents": 5, "checks_per_batch": 225, "fresh_eye": 2, "batch_items": 30, "claims": 20}
    assert eff["steps"] == {"escalate": False, "gap_hunt": True, "cut": "after"}
    assert eff["cutoff"]["lenses"]["security"] == {"report_if": [{"impact": ["security"]}]}
    assert eff["cutoff"]["lenses"]["default"] == config_mod.DEFAULTS["cutoff"]["lenses"]["default"]


def test_each_explicit_host_reads_its_own_user_path(cv: Converge) -> None:
    for host, value in (("claude", 7), ("codex", 9)):
        (cv.home / f".{host}").mkdir()
        (cv.home / f".{host}" / "converge.yaml").write_text(
            f"caps: {{per_lens: {{default: {value}}}}}\n")
    for host, value in (("claude", 7), ("codex", 9)):
        assert _effective(cv, env={"BOOTGEAR_HOST": host})["caps"]["per_lens"] == {"default": value}


# -- validation --------------------------------------------------------------------


@pytest.mark.parametrize(("layer", "fragments"), [
    pytest.param(
        "colour: blue\ncaps: {cut_rounds: 0, per_lens: {default: 3, security: 0}, "
        "extra: 1, agents: 6, batch_items: true, claims: 0}\n"
        "cutoff: {lenses: {default: {attack_if: [{rate_at_least: -1}], "
        "report_if: [{impact: [catastrophic]}, {speed: [fast]}, {rate_at_least: '3'}]}, "
        "tests: {report_if: {impact: [security]}}}, report_rules: [R001, ''], "
        "cheap: {enabled: 'no', test_globs: ['', 3]}}\n"
        "angles: {files: [1], disable: [x]}\n"
        "steps: {retries: 2, cut: sometimes, gap_hunt: 1}\n",
        ("unknown key 'colour'", "caps.cut_rounds", "caps.extra", "caps.agents", "caps.batch_items",
         "caps.claims", "caps.per_lens.security", "'catastrophic'", "'speed'", "rate_at_least",
         "angles.files", "cutoff.report_rules", "steps.retries", "steps.cut", "steps.gap_hunt",
         "tests.report_if", "cutoff.cheap.enabled", "cutoff.cheap.test_globs"), id="grouped-layer"),
    pytest.param("caps: {per_lens: 3}\n", ("caps.per_lens",), id="scalar-lens-cap"),
])
def test_validate_lists_every_problem(cv: Converge, layer: str, fragments: tuple[str, ...]) -> None:
    err = _validate(cv, layer)
    for fragment in fragments:
        assert fragment in err
    task = cv.root / "layer.yaml"
    err = cv.refused("init", "s1", "--as", MAIN, "--lenses", "correctness",
                     "--project-root", str(cv.project), "--config", str(task))
    for fragment in fragments:
        assert fragment in err
    assert not cv.path().exists()


@pytest.mark.parametrize(("text", "fragment"), [
    pytest.param("caps: {agents: 6}\n", "caps.agents", id="invalid-cap"),
    pytest.param("cutoff: {lenses: {default: {attack_if: {append: rule}}}}\n", "must be a list of rules", id="invalid-append"),
])
def test_init_refuses_an_invalid_layer(cv: Converge, text: str, fragment: str) -> None:
    task = _task_layer(cv, text)
    err = cv.refused("init", "s1", "--as", MAIN, "--lenses", "correctness",
                     "--angles", str(cv.angles), "--project-root", str(cv.project), "--config", task)
    assert fragment in err
    assert not cv.path().exists()


# -- the init event ---------------------------------------------------------------


@pytest.mark.parametrize("refuters", [pytest.param(1, id="one-refuter"), pytest.param(2, id="two-refuters")])
def test_init_snapshots_the_config_and_refuters(cv: Converge, refuters: int) -> None:
    cv.init("s1", "correctness,security", MAIN, "--refuters", str(refuters))
    init = cv.events()[0]
    assert init["config"] == BASE
    assert init["refuters"] == refuters
    assert init["mode"] == "finding"
    assert "version" not in init
    slate = ledger.read(cv.path(), "s1")
    assert slate.init_refuters == refuters

    assert init["angles"]
    assert slate.angles == init["angles"]


def test_init_snapshot_ignores_later_config_edits(cv: Converge) -> None:
    cv.ready(cut="before", claims=2, cut_rounds=1)
    (cv.root / "s1.task.yaml").write_text("caps: {cut_rounds: 5}\n")
    cv.cut("F001", 1, when="before")
    err = cv.cut("F001", 2, when="before", code=2).stderr
    assert "cut: round 2 exceeds caps.cut_rounds 1" in err


def test_lens_cap_reads_the_per_lens_map(cv: Converge) -> None:
    cv.init(config={"caps": {"per_lens": {"security": 7}}})
    slate = ledger.read(cv.path(), "s1")
    assert slate.config["caps"]["per_lens"] == {"default": 50, "security": 7}
    assert slate.lens_cap("security") == 7
    assert slate.lens_cap("correctness") == 50


# -- per-lens cutoff tables, the caller layer, `cheap` -------------------------------


CALLER_LENSES = """\
cutoff:
  lenses:
    security:
      attack_if: [{impact: [security]}]
      report_if: [{impact: [security], rate_at_least: 1}]
    correctness:
      attack_if: [{rate_at_least: 3}]
    contract:
      attack_if: [{reach: [normal]}]
      choice_if: [{difficulty: [cross-cutting, redesign]}]
  rereview:
    lenses:
      default:
        report_if: [{impact: [security, data-loss]}]
      security:
        report_if: [{impact: [security], rate_at_least: 5}]
      contract:
        report_if: [{impact: [security]}]
"""


def _defaults_file(cv: Converge, text: str = CALLER_LENSES) -> str:
    path = cv.root / "skill-cutoff.yaml"
    path.write_text(text)
    return str(path)


def _project_layer(cv: Converge, text: str) -> None:
    project_cfg = cv.project / ".bootgear" / "config"
    project_cfg.mkdir(parents=True, exist_ok=True)
    (project_cfg / "converge.yaml").write_text(text)


def test_rate_at_least_rule() -> None:
    rule = {"rate_at_least": 3, "impact": ["security"]}
    assert model.rule_matches(rule, {"rate": 3, "impact": "security"})
    assert model.rule_matches(rule, {"rate": 9, "impact": "security"})
    assert not model.rule_matches(rule, {"rate": 2, "impact": "security"})
    assert not model.rule_matches(rule, {"impact": "security"})
    assert not model.rule_matches(rule, {"rate": 3, "impact": "cosmetic"})
    assert model.rule_matches({"rate_at_least": 0}, {"rate": 0})
    assert "rate_at_least" in model.RULE_FIELDS


def test_project_layer_overrides_caller_defaults_per_lens(cv: Converge) -> None:
    _user_layer(cv, "cutoff: {lenses: {correctness: {attack_if: [{rate_at_least: 1}]}}}\n")
    _project_layer(cv, "cutoff: {lenses: {security: {report_if: [{impact: [data-loss]}]}}}\n")
    cv.init("s1", "correctness,security", MAIN, "--defaults", _defaults_file(cv))
    lenses = cv.events()[0]["config"]["cutoff"]["lenses"]
    assert lenses["security"] == {"attack_if": [{"impact": ["security"]}],
                                  "report_if": [{"impact": ["data-loss"]}]}
    assert lenses["correctness"] == {"attack_if": [{"rate_at_least": 1}]}
    assert lenses["default"] == config_mod.DEFAULTS["cutoff"]["lenses"]["default"]

    slate = ledger.read(cv.path(), "s1")
    assert slate.lens_policy("simplicity") == lenses["default"]
    assert slate.lens_policy(None) == lenses["default"]


@pytest.mark.parametrize(("option", "label"), [
    pytest.param("--defaults", "caller", id="missing-caller-layer"),
    pytest.param("--config", "task", id="missing-task-layer"),
])
def test_missing_defaults_file_refused(cv: Converge, option: str, label: str) -> None:
    err = cv.refused("init", "s1", "--as", MAIN, "--lenses", "correctness",
                     "--project-root", str(cv.project), option, str(cv.root / "nope.yaml"))
    assert f"{label} config" in err and "nope.yaml" in err
    assert not cv.path().exists()


def test_rereview_overlay_keeps_project_lens(cv: Converge) -> None:
    _project_layer(cv, "cutoff: {lenses: {tests: {report_if: [{impact: [cosmetic]}]}}}\n")
    defaults = _defaults_file(cv)
    cv.init("s1", "correctness,security", MAIN, "--defaults", defaults, "--pass", "1")
    first = cv.events("s1")[0]["config"]["cutoff"]["lenses"]
    assert first["security"]["report_if"] == [{"impact": ["security"], "rate_at_least": 1}]
    assert first["default"] == config_mod.DEFAULTS["cutoff"]["lenses"]["default"]
    cv.init("s2", "correctness,security", MAIN, "--defaults", defaults, "--pass", "2")
    second = cv.events("s2")[0]["config"]["cutoff"]["lenses"]
    builtin = config_mod.DEFAULTS["cutoff"]["lenses"]["default"]
    assert second["security"] == {"attack_if": [{"impact": ["security"]}],
                                  "report_if": [{"impact": ["security"], "rate_at_least": 5}]}
    assert second["default"] == {**builtin, "report_if": [{"impact": ["security", "data-loss"]}]}
    assert second["contract"] == {"attack_if": [{"reach": ["normal"]}],
                                  "report_if": [{"impact": ["security"]}],
                                  "choice_if": [{"difficulty": ["cross-cutting", "redesign"]}]}
    assert second["correctness"] == {"attack_if": [{"rate_at_least": 3}]}
    assert second["tests"] == {"report_if": [{"impact": ["cosmetic"]}]}


def test_default_test_globs(cv: Converge) -> None:
    cheap = _effective(cv)["cutoff"]["cheap"]
    assert cheap == {"enabled": True, "files": 1, "lines": 10, "trivial_lines": 3, "tests": 1,
                     "test_globs": ["**/test_*", "**/*_test.*", "**/tests/**", "**/*.test.*",
                                    "**/*.spec.*"]}
    _project_layer(cv, "cutoff: {cheap: {test_globs: ['spec/**'], lines: 20}}\n")
    cheap = _effective(cv)["cutoff"]["cheap"]
    assert cheap["test_globs"] == ["spec/**"]
    assert cheap["lines"] == 20 and cheap["files"] == 1


def test_implementation_difficulty_disables_automatic_cheap_fixes(cv: Converge) -> None:
    err = _validate(cv, "cutoff: {difficulty_basis: implementation}\n")
    assert "implementation" in err and "cutoff.cheap.enabled" in err
    assert "CONFIG valid" in _validate(
        cv, "cutoff: {difficulty_basis: implementation, cheap: {enabled: false}}\n", code=0)
    invalid = _validate(cv, "cutoff: {difficulty_basis: document}\n")
    assert "difficulty_basis" in invalid and "'document'" in invalid


# -- list append: `{append: [...]}` at a lens rule list ---------------------------------

DEFAULT_LENS = config_mod.DEFAULTS["cutoff"]["lenses"]["default"]
R1_RULE = {"impact": ["cosmetic"]}
R2_RULE = {"reach": ["crafted"]}
R3_RULE = {"rate_at_least": 2}


def _user_layer(cv: Converge, text: str) -> None:
    (cv.home / f".{HOST}").mkdir(exist_ok=True)
    (cv.home / f".{HOST}" / "converge.yaml").write_text(text)


def _task_layer(cv: Converge, text: str) -> str:
    path = cv.root / "task.yaml"
    path.write_text(text)
    return str(path)


def _lens_append(key: str, rule: str) -> str:
    return f"cutoff: {{lenses: {{default: {{{key}: {{append: [{rule}]}}}}}}}}\n"


def test_init_snapshot_holds_plain_lists(cv: Converge) -> None:
    _project_layer(cv, _lens_append("report_if", "{impact: [cosmetic]}"))
    cv.init("s1", "correctness", MAIN, config={"cutoff": {"lenses": {
        "default": {"choice_if": {"append": [R2_RULE]}}}}})
    lens = cv.events()[0]["config"]["cutoff"]["lenses"]["default"]
    assert lens["report_if"] == [*DEFAULT_LENS["report_if"], R1_RULE]
    assert lens["choice_if"] == [R2_RULE]
    assert ledger.read(cv.path(), "s1").lens_policy("correctness")["choice_if"] == [R2_RULE]


def test_user_and_project_appends_keep_layer_order(cv: Converge) -> None:
    caller = _defaults_file(cv, _lens_append("attack_if", "{rate_at_least: 2}"))
    _user_layer(cv, _lens_append("attack_if", "{impact: [cosmetic]}"))
    _project_layer(cv, _lens_append("attack_if", "{reach: [crafted]}"))
    empty = _task_layer(cv, "cutoff: {lenses: {default: {attack_if: {append: []}}}}\n")
    cv.init("s1", "correctness", MAIN, "--defaults", caller, "--config", empty)
    assert cv.events()[0]["config"]["cutoff"]["lenses"]["default"]["attack_if"] == [
        *DEFAULT_LENS["attack_if"], R3_RULE, R1_RULE, R2_RULE]


@pytest.mark.parametrize("task_append", [pytest.param(False, id="task-replaces"), pytest.param(True, id="task-appends")])
def test_task_plain_list_replaces_a_project_append(cv: Converge, task_append: bool) -> None:
    plain = "cutoff: {lenses: {default: {attack_if: [{reach: [crafted]}]}}}\n"
    append = _lens_append("attack_if", "{impact: [cosmetic]}")
    _project_layer(cv, plain if task_append else append)
    task = _task_layer(cv, append if task_append else plain)
    assert _effective(cv, "--config", task)["cutoff"]["lenses"]["default"]["attack_if"] == (
        [R2_RULE, R1_RULE] if task_append else [R2_RULE])


def test_append_on_a_new_lens_table_gets_no_default_rules(cv: Converge) -> None:
    _project_layer(cv, "cutoff:\n  lenses:\n    security:\n"
                       "      attack_if: {append: [{impact: [cosmetic]}]}\n"
                       "      report_if: {append: [{reach: [crafted]}]}\n"
                       "      choice_if: {append: [{rate_at_least: 2}]}\n")
    lenses = _effective(cv)["cutoff"]["lenses"]
    assert lenses["security"] == {"attack_if": [R1_RULE], "report_if": [R2_RULE],
                                  "choice_if": [R3_RULE]}
    assert lenses["default"] == DEFAULT_LENS


APPEND_MISTAKES = """\
cutoff:
  lenses:
    default:
      attack_if: {append: [{speed: [fast]}], extra: 1, other: 2}
      report_if: {append: rule}
      choice_if: {append: [{impact: [catastrophic]}, {}]}
    tests:
      attack_if: {}
"""


def test_validate_groups_every_append_problem(cv: Converge) -> None:
    err = _validate(cv, APPEND_MISTAKES + "angles: {files: {append: [a.md]}}\n")
    for field, value in (("default.attack_if:", "'extra'"), ("default.attack_if:", "'other'"),
                         ("default.attack_if.append[0]", "'speed'"),
                         ("default.report_if.append", "list"),
                         ("default.choice_if.append[0].impact", "'catastrophic'"),
                         ("default.choice_if.append[1]", "mapping"), ("tests.attack_if", "list")):
        assert any(field in line and value in line for line in err.splitlines()), err
    assert "unknown key 'append'" not in err, err

    assert "angles.files" in err
    err = _validate(cv, "cutoff: {rereview: {lenses: {default: {attack_if: {append: [{impact: [cosmetic]}]}}}}}\n")
    assert "cutoff.rereview.lenses.default.attack_if" in err


def test_plain_overlay_replaces_the_appended_rule_list_at_pass_2(cv: Converge) -> None:
    _project_layer(cv, "cutoff:\n  lenses:\n    security:\n"
                       "      attack_if: [{impact: [security]}]\n"
                       "      report_if: [{reach: [crafted]}]\n"
                       "      choice_if: [{rate_at_least: 2}]\n"
                       "  rereview: {lenses: {security: {attack_if: [{reach: [unreachable]}]}}}\n")
    task = {"cutoff": {"lenses": {"security": {"attack_if": {"append": [R1_RULE]}}}}}
    cv.init("s1", "security", MAIN, "--pass", "1", config=task)
    assert cv.events("s1")[0]["config"]["cutoff"]["lenses"]["security"]["attack_if"] == [
        {"impact": ["security"]}, R1_RULE]
    cv.init("s2", "security", MAIN, "--pass", "2", config=task)
    assert cv.events("s2")[0]["config"]["cutoff"]["lenses"]["security"] == {
        "attack_if": [{"reach": ["unreachable"]}], "report_if": [R2_RULE], "choice_if": [R3_RULE]}


def test_short_config_route_uses_the_registered_plugin_command(cv) -> None:
    import subprocess

    from conftest import GEAR, HOST, REPO_ROOT

    result = subprocess.run([str(GEAR), "--root", str(REPO_ROOT), "--host", HOST,
                             "converge", "config", "resolve", "--json"],
                            cwd=cv.project, env=cv.env, text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)
