"""Output for an LLM reader: prose by default, explicit JSON, runnable refusals, caller paths, and `next:` steps."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from conftest import (
    BATCH_1,
    CUT_EVIDENCE,
    CUTTER,
    DISABLED,
    FILE_ARGS,
    FINDER,
    GEAR_ARGS,
    GEAR_COMMAND,
    HOST,
    MAIN,
    PLUGIN_DIR,
    R1,
    R2,
    Converge,
)

sys.path.insert(0, str(PLUGIN_DIR / "src"))
from bootgear_cli import clikit
from converge import cli, cli_common

# An invalid mode value is ignored, so the shared default is prose.
PIPE = {"BOOTGEAR_OUTPUT": ""}


def _json(cv: Converge, *args: str, code: int = 0, env: dict[str, str] | None = None) -> Any:
    return json.loads(cv(*args, "--json", code=code, env={**PIPE, **(env or {})}).stdout)


def _error(cv: Converge, *args: str, code: int = 2) -> dict[str, Any]:
    result = cv(*args, "--json", code=code, env=PIPE)
    assert result.stdout == ""
    return json.loads(result.stderr)["error"]


def _init_args(cv: Converge, lenses: str = "correctness,security") -> list[str]:
    steps = cv.root / "steps.yaml"
    steps.write_text(yaml.safe_dump({"steps": {"cut": "before", "gap_hunt": False},
                                     "angles": {"disable": DISABLED}}))
    return ["init", "s1", "--dir", str(cv.dir), "--as", MAIN, "--lenses", lenses,
            "--angles", str(cv.angles), "--project-root", str(cv.project),
            "--config", str(steps)]


def _file_args(cv: Converge, angle: str = "broken-caller", loc: str = "a.py:1") -> list[str]:
    return ["file", "s1", "--dir", str(cv.dir), "--as", FINDER, "--lens", "correctness",
            "--angle", angle, "--origin", "lens", "--loc", loc, "--claim", "c",
            "--trigger", "t", *FILE_ARGS]


def _cut_args(cv: Converge, claim: str, rnd: int, impact: str = "wrong-output") -> list[str]:
    return ["cut", "s1", "--dir", str(cv.dir), "--as", CUTTER, "--claim", claim,
            "--round", str(rnd), "--when", "before", "--impact", impact, "--size", "one",
            "--reach", "normal",
            *CUT_EVIDENCE]


def _attack_args(cv: Converge, angle: str, agent: str, batch: str, outcome: str) -> list[str]:
    if outcome == "no-refutation":
        value = {"slate": "s1", "source_seq": len(cv.events()), "role": agent,
                 "action": "no-refutation", "claim": "F001", "batch": int(batch) if batch.isdigit() else batch,
                 "checks": [{"angle": angle, "tell": "t", "evidence": "e", "searches": "s",
                             "positive_control": "p"}]}
        if batch == "fresh-eye":
            value["last"] = True
        path = cv.root / "output-check.json"
        path.write_text(json.dumps({"actions": [value]}))
        return ["no-refutation", "s1", "--dir", str(cv.dir), "--as", agent, "--input", str(path)]
    return ["attack", "s1", "--dir", str(cv.dir), "--as", agent, "--claim", "F001",
            "--batch", batch, "--angle", angle, "--tell", "t",
            "--evidence", "e", "--searches", "s", "--positive-control", "p"]


def _next(cv: Converge, rest: str) -> str:
    return f"{GEAR_COMMAND} {rest.format(dir=shlex.quote(str(cv.dir)))}"


def _assert_writer_next(cv: Converge, text: str, actor: str, batched: bool = False) -> None:
    command = GEAR_COMMAND.removesuffix(" converge converge") + " cli coordination poll"
    assert text.endswith(command)
    if batched:
        assert "main" not in text
    else:
        assert "main" in text


# ---------------------------------------------------------------------------
# JSON per command


def test_explicit_json_is_json_for_every_command(cv: Converge) -> None:
    # Run through Gear so every command uses the prepared shared runtime.
    d = str(cv.dir)
    plan = _next(cv, "status s1 --dir {dir}")
    init = _json(cv, *_init_args(cv))
    # On Claude the built-in gap hunter profile saves a native host, so init names the next step.
    profiled = ({"next": "continue the finder with the missing angles, then " + _next(cv, "coverage s1 --dir {dir}")}
                if HOST == "claude" else {})
    assert init == {"slate": "s1", "lenses": ["correctness", "security"], "angles": init["angles"],
                    "path": str(cv.path()),
                    "task_config": str(cv.root / "steps.yaml"),
                    "parallelism": {"finder": 1, "r1": 1, "r2": 1, "max_workers": 4}, **profiled}
    assert isinstance(init["angles"], int) and init["angles"] > 0
    assert _json(cv, "status", "s1", "--dir", d)["phase"] == "find"
    initial_cutoff_error = _error(cv, "cutoff", "s1", "--dir", d)
    assert any("missing find angles" in item for group in initial_cutoff_error["problems"]
               for item in group["items"])

    find = "continue the finder with the missing angles, then " + _next(cv, "coverage s1 --dir {dir}")
    report = _json(cv, *_file_args(cv))
    assert {key: value for key, value in report.items() if key != "next"} == {'id': 'F001'}
    _assert_writer_next(cv, report['next'], FINDER)
    run = _json(cv, "find-run", "s1", "--dir", d, "--as", FINDER, "--lens", "correctness",
                "--angle", "broken-caller", "--tell", "t", "--searches", "s",
                "--positive-control", "p", "--result", "F001")
    assert {key: value for key, value in run.items() if key != "next"} == {'seq': run['seq'], 'lens': 'correctness', 'angle': 'broken-caller'}
    _assert_writer_next(cv, run['next'], FINDER)
    na = _json(cv, "angle-na", "s1", "--dir", d, "--as", FINDER, "--phase", "find",
               "--angle", "broken-write", "--lens", "security", "--reason", "no I/O")
    assert {key: value for key, value in na.items() if key != "next"} == {'seq': run['seq'] + 1, 'phase': 'find', 'angle': 'broken-write'}
    _assert_writer_next(cv, na['next'], FINDER)
    assert _json(cv, "coverage", "s1", "--dir", d) == {
        "lenses": {"correctness": {"ran": ["broken-caller"], "na": {},
                                   "missing": ["broken-write"]},
                   "security": {"ran": [], "na": {"broken-write": "no I/O"},
                                "missing": ["broken-caller"]}},
        "next": find}
    _json(cv, "find-run", "s1", "--dir", d, "--as", FINDER, "--lens", "security",
          "--angle", "broken-caller", "--tell", "t", "--searches", "s",
          "--positive-control", "p", "--result", "none")
    _json(cv, "angle-na", "s1", "--dir", d, "--as", FINDER, "--phase", "find",
          "--angle", "broken-write", "--lens", "correctness", "--reason", "no I/O")

    claim_state = {"claim": "F001", "kind": "finding", "status": "survived"}
    escalate = _json(cv, "escalate", "s1", "--dir", d, "--as", FINDER, "--claim", "F001")
    assert {key: value for key, value in escalate.items() if key != "next"} == {'seq': escalate['seq'], 'claim': 'F001', 'wider': False, 'claim_state': claim_state}
    _assert_writer_next(cv, escalate['next'], FINDER)
    cut = _json(cv, *_cut_args(cv, "F001", 1))
    assert {key: value for key, value in cut.items() if key != "next"} == {'seq': cut['seq'], 'claim': 'F001', 'when': 'before', 'round': 1, 'claim_state': claim_state}
    _assert_writer_next(cv, cut['next'], CUTTER)
    rebut = _json(cv, "rebut", "s1", "--dir", d, "--as", FINDER, "--claim", "F001",
                  "--when", "before", "--evidence", "prod shows every call")
    assert {key: value for key, value in rebut.items() if key != "next"} == {'seq': rebut['seq'], 'claim': 'F001', 'when': 'before', 'claim_state': claim_state}
    _assert_writer_next(cv, rebut['next'], FINDER)
    _json(cv, *_cut_args(cv, "F001", 2, "security"))
    accept = _json(cv, "accept", "s1", "--dir", d, "--as", FINDER, "--claim", "F001",
                   "--when", "before", "--round", "2")
    attack_step = f"attack: r1 attack F001 batch 1; plan: {plan}"
    assert {key: value for key, value in accept.items() if key != "next"} == {'seq': accept['seq'], 'claim': 'F001', 'when': 'before', 'round': 2, 'claim_state': claim_state}
    _assert_writer_next(cv, accept['next'], FINDER)

    assert _json(cv, "gate", "s1", "--dir", d, code=1) == {
        "slate": "s1", "ok": False, "cutoff_seq": None,
        "problems": ["F001 is open in attack",
                     f"no current cutoff (run `{GEAR_COMMAND} cutoff` after the last state change)"],
        "next": attack_step}
    assert _json(cv, "converged", "s1", "--dir", d, code=1) == {
        "converged": False, "phase": "attack", "pending": ["F001 open in attack"],
        "next": attack_step}
    attacks = [_json(cv, *_attack_args(cv, angle, R1, "1",
                                       "refuted" if angle == BATCH_1[0] else "no-refutation"))
               for angle in BATCH_1]
    attack = attacks[-1]
    assert attacks[0]["outcome"] == "refuted"
    assert {key: value for key, value in attack.items() if key != "next"} == {'events': [{'event': 'no-refutation', 'seq': attack['events'][0]['seq'], 'claim': 'F001', 'batch': 1, 'checks': [{'angle': BATCH_1[-1], 'tell': 't', 'evidence': 'e', 'searches': 's', 'positive_control': 'p'}]}], 'claims': [{**claim_state, 'batch': 1, 'batch_state': 'awaiting-reply-1'}]}
    _assert_writer_next(cv, attack['next'], R1, True)
    fresh = _json(cv, *_attack_args(cv, "retry timing", R2, "fresh-eye", "no-refutation"))
    assert fresh["events"][0]["batch"] == "fresh-eye"
    _assert_writer_next(cv, fresh['next'], R2, True)

    reply = _json(cv, "reply", "s1", "--dir", d, "--as", FINDER, "--claim", "F001", "--batch", "1",
                  "--stance", "rebut", "--evidence", "b.py:4 passes None")
    assert {key: value for key, value in reply.items() if key != "next"} == {'seq': reply['seq'], 'claim': 'F001', 'batch': 1, 'stance': 'rebut', 'claim_state': {**claim_state, 'batch': 1, 'batch_state': 'awaiting-verdict'}}
    _assert_writer_next(cv, reply['next'], FINDER)
    verdict = _json(cv, "verdict", "s1", "--dir", d, "--as", R1, "--claim", "F001",
                    "--batch", "1", "--verdict", "accept-reply")
    assert {key: value for key, value in verdict.items() if key != "next"} == {'seq': verdict['seq'], 'claim': 'F001', 'batch': 1, 'verdict': 'accept-reply', 'claim_state': {**claim_state, 'batch': 1, 'batch_state': 'done'}}
    _assert_writer_next(cv, verdict['next'], R1)

    cutoff = _json(cv, "cutoff", "s1", "--dir", d)
    assert cutoff == {"seq": cutoff["seq"],
                      "rows": [{"claim": "F001", "status": "survived", "cut": "no",
                                "result": "finding", "rank": 1, "reason": "report_if[0]"}],
                      "next": _next(cv, "render s1 --dir {dir}")}
    assert _json(cv, "gate", "s1", "--dir", d) == {
        "slate": "s1", "ok": True, "problems": [], "cutoff_seq": cutoff["seq"],
        "next": _next(cv, "converged s1 --dir {dir}")}
    rendered = _json(cv, "render", "s1", "--dir", d)
    assert rendered == {"slate": "s1", "markdown": cv.ok("render", "s1").stdout,
                        "choices": [], "fix_now": [], "difficulty_basis": "artifact",
                        "claims": [{"id": "F001", "trigger": "t",
                                                   "evidence": FILE_ARGS[1], "tier": "traced",
                                    "artifact_patch_eligible": False}]}
    assert "findings=1 follow-up=0 killed=0 converged=yes" in rendered["markdown"]
    assert _json(cv, "converged", "s1", "--dir", d) == {
        "converged": True, "phase": "done", "pending": [],
        "next": "end the slate with outcome converged"}
    status = cv("status", "s1", "--dir", d, "--json", env=PIPE).stdout
    status_data = json.loads(status)
    assert status.startswith("{\n  ") and status_data["claims"][0]["id"] == "F001"
    assert {"phase", "steps", "caps", "plan", "refuters", "next"} <= set(status_data)
    assert status_data["phase"] == "done"

    angles = _json(cv, "angles", "--tag", "decide", "--project-root", str(cv.project))["angles"]
    assert {row["tag"] for row in angles} == {"decide"}
    assert "reversibility" in {row["id"] for row in angles}
    validate = _json(cv, "config", "validate", "--project-root", str(cv.project))
    assert validate["valid"] is True and validate["sources"]
    assert {"layer", "present", "path"} <= set(validate["sources"][0])
    resolved = _json(cv, "config", "resolve", "--project-root", str(cv.project))
    assert resolved == json.loads(cv("config", "resolve", "--project-root", str(cv.project), "--json").stdout)
    prune = cv.root / "git"
    prune.mkdir()
    subprocess.run(["git", "init", "-q", str(prune)], check=True)
    assert _json(cv, "prune", "s9", "--project-root", str(prune)) == {"pruned": [],
                                                                      "missing": ["s9"]}


def test_pipe_default_is_prose(cv: Converge) -> None:
    result = cv(*_init_args(cv), env=PIPE)
    assert result.stdout.startswith("INIT s1 lenses=correctness,security ")


def test_prose_on_a_regular_file_and_with_prose_flag(cv: Converge, tmp_path: Path) -> None:
    cv.init()
    out = tmp_path / "out.txt"
    with out.open("w") as handle:
        subprocess.run([*GEAR_ARGS, "status", "s1", "--dir", str(cv.dir)], stdout=handle,
                       env={**cv.env, **PIPE}, cwd=cv.project, check=True)
    assert out.read_text().startswith("SLATE s1 lenses=")
    piped = cv("status", "s1", "--dir", str(cv.dir), "--prose", env=PIPE).stdout
    assert piped.startswith("SLATE s1 lenses=")
    assert json.loads(cv("status", "s1", "--dir", str(cv.dir), "--json").stdout)["slate"] == "s1"


def test_both_mode_flags_refused(cv: Converge) -> None:
    cv.init()
    err = cv("status", "s1", "--dir", str(cv.dir), "--json", "--prose", code=2).stderr
    assert err.startswith(f"example: {GEAR_COMMAND} {cli_common.EXAMPLES['status']}\n")
    assert all(flag in err.splitlines()[-1] for flag in ("--json", "--prose", "exclusive"))


# ---------------------------------------------------------------------------
# refusals name the example, the sibling commands and the frequent ones


def test_argparse_refusal_prose(cv: Converge) -> None:
    err = cv("cut", "s1", "--dir", str(cv.dir), "--as", CUTTER, code=2).stderr
    lines = err.splitlines()
    assert lines[-1].startswith(f"{GEAR_COMMAND} cut: error:")
    assert "required" in lines[-1] and "--claim" in lines[-1]
    assert "usage:" not in err
    assert lines[0] == f"example: {GEAR_COMMAND} {cli_common.EXAMPLES['cut']}"
    listed = lines[1].removeprefix("commands: ").split(", ")
    assert listed and set(listed) <= set(cli_common.EXAMPLES) - {"cut"}
    assert lines[2:-1] == [f"  {GEAR_COMMAND} {cli_common.EXAMPLES[k]}" for k in cli_common.FREQUENT if k != "cut"]


def test_domain_refusal_prose_ends_with_the_problems(cv: Converge) -> None:
    cv.init()
    err = cv(*_file_args(cv, angle="nope"), code=2).stderr
    lines = err.splitlines()
    assert lines[-3] == "converge: refused:"
    assert "unknown find angle 'nope'" in lines[-2]
    assert all(angle in lines[-2] for angle in ("broken-caller", "broken-write", "mixed-duties"))
    assert lines[-1].startswith("next: ")
    assert lines[0] == f"example: {GEAR_COMMAND} {cli_common.EXAMPLES['file']}"
    assert lines[1].startswith("commands: init, escalate, ")


def test_domain_refusal_json_and_display_prog(cv: Converge) -> None:
    cv.init()
    result = cv(*_file_args(cv, angle="nope"), "--json", code=2,
                env={**PIPE, "BOOTGEAR_PROG": GEAR_COMMAND})
    error = json.loads(result.stderr)["error"]
    assert error["command"] == "file"
    assert error["message"] == "converge: refused:"
    assert error["example"] == f"{GEAR_COMMAND} {cli_common.EXAMPLES['file']}"
    assert "file" not in error["commands"] and "init" in error["commands"]
    assert set(error["examples"]) == set(cli_common.FREQUENT) - {"file"}


def test_argparse_refusal_json(cv: Converge) -> None:
    error = _error(cv, "init", "s1", "--dir", str(cv.dir), "--as", MAIN, "--refuters", "3")
    assert error["command"] == "init"
    assert error["message"].startswith(f"{GEAR_COMMAND} init: error:")
    assert all(part in error["message"] for part in ("--refuters", "'3'", "choice"))
    assert error["example"] == f"{GEAR_COMMAND} {cli_common.EXAMPLES['init']}"


# ---------------------------------------------------------------------------
# every problem in one refusal


def test_every_ledger_problem_in_one_refusal(cv: Converge) -> None:
    cv.init()
    error = _error(cv, *_file_args(cv, angle="nope", loc="no-line"))
    [group] = error["problems"]
    assert set(group) == {"kind", "items"} and group["kind"] == ""
    assert len(group["items"]) == 2
    for problem, identifiers in zip(group["items"], [("`loc`", "'no-line'"),
                                                    ("find angle", "'nope'")], strict=True):
        assert all(identifier in problem for identifier in identifiers)


# ---------------------------------------------------------------------------
# relative paths resolve against the caller's directory


def test_relative_paths_resolve_against_caller_cwd(cv: Converge) -> None:
    caller = {"GEAR_CALLER_CWD": str(cv.root)}
    out = cv("init", "s1", "--dir", "ledgers", "--as", MAIN,
             "--lenses", "correctness", "--angles", "find-angles.yaml",
             "--project-root", "project", env=caller).stdout
    assert out.startswith("INIT s1 lenses=correctness ")
    assert out.splitlines()[0].endswith(f"path={cv.path()}")
    assert cv.path().is_file()
    assert "broken-caller" in {r["id"] for r in cv.events()[0]["angles"]}
    finds = cv("angles", "--tag", "find", "--angles", "find-angles.yaml", env=caller).stdout
    assert "find broken-caller" in finds


def test_gate_still_refuses_relative_dir(cv: Converge) -> None:
    cv.init()
    rel = os.path.relpath(cv.dir, cv.root)
    err = cv("gate", "s1", "--dir", rel, code=2, env={"GEAR_CALLER_CWD": str(cv.root)}).stderr
    lines = err.splitlines()
    assert lines[-2] == "converge: refused:"
    assert all(part in lines[-1] for part in ("absolute", "--dir", repr(rel)))
    assert lines[0] == f"example: {GEAR_COMMAND} gate <slate> --dir <abs-dir>"


# ---------------------------------------------------------------------------
# coverage and its `next:` step


def test_coverage_command(cv: Converge) -> None:
    cv.init()
    cid = cv.file()
    cv.ok("find-run", "s1", "--as", FINDER, "--lens", "correctness",
          "--angle", "broken-caller", "--tell", "signature changed", "--searches", "rg parse(",
          "--positive-control", "rg def parse finds it", "--result", cid)
    cv.ok("angle-na", "s1", "--as", FINDER, "--phase", "find", "--angle",
          "broken-write", "--lens", "security", "--reason", "no I/O in the diff")
    out = cv.ok("coverage", "s1").stdout
    assert "LENS correctness ran=broken-caller na=- missing=broken-write" in out
    assert "LENS security ran=- na=broken-write missing=broken-caller" in out
    assert "NA security broken-write no I/O in the diff" in out


def test_next_after_coverage(cv: Converge) -> None:
    cv.init(lenses="correctness")
    lines = cv.ok("coverage", "s1").stdout.splitlines()
    assert lines[0] == "LENS correctness ran=- na=- missing=broken-caller,broken-write"
    assert lines[-1] == ("next: continue the finder with the missing angles, then "
                         + _next(cv, "coverage s1 --dir {dir}"))
    for angle in ("broken-caller", "broken-write"):
        cv.ok("angle-na", "s1", "--as", FINDER, "--phase", "find", "--angle", angle,
              "--lens", "correctness", "--reason", "n/a")
    step = cv.ok("coverage", "s1").stdout.splitlines()[-1]
    assert step == "next: " + _next(cv, "status s1 --dir {dir}")
    assert "--json" not in step


# ---------------------------------------------------------------------------
# `next:` names the step after the command


def test_next_after_cutoff_and_converged(cv: Converge) -> None:
    cv.ready(cut="none")
    cv.batch_1()
    open_attack = cv.ok("converged", "s1", code=1).stdout.splitlines()
    assert open_attack == ["OPEN phase=attack claims=1", "F001 open in attack",
                           "next: attack: r2 attack F001 batch fresh-eye; plan: "
                           + _next(cv, "status s1 --dir {dir}")]
    cv.fresh_eye()
    assert cv.ok("converged", "s1", code=1).stdout.splitlines() == [
        "OPEN phase=cutoff claims=0", "next: " + _next(cv, "cutoff s1 --dir {dir}")]
    cutoff = cv.ok("cutoff", "s1").stdout.splitlines()
    assert cutoff[0].startswith("CUTOFF seq=")
    assert cutoff[-1] == "next: " + _next(cv, "render s1 --dir {dir}")
    assert "GATE ok s1" in cv("gate", "s1", "--dir", str(cv.dir)).stdout
    assert "## Findings" in cv.ok("render", "s1").stdout
    assert cv.ok("converged", "s1").stdout.splitlines() == [
        "CONVERGED", "next: end the slate with outcome converged"]


# ---------------------------------------------------------------------------
# catalog


def test_examples_cover_every_leaf_and_parse() -> None:
    parser = cli._parser()
    assert set(cli_common.EXAMPLES) == set(clikit.leaf_commands(parser))
    assert set(cli_common.FREQUENT) <= set(cli_common.EXAMPLES)
    for leaf, example in cli_common.EXAMPLES.items():
        args = parser.parse_args(shlex.split(example))
        assert args.command == leaf, example


def test_cutoff_and_gate_keep_all_open_ids_visible_in_short_tails(cv: Converge) -> None:
    ids = cv.ready(claims=13)
    cutoff = cv.refused("cutoff", "s1", "--prose").splitlines()
    gate = cv.ok("gate", "s1", "--prose", code=1).stdout.splitlines()
    for lines in (cutoff, gate):
        assert lines[-1].startswith("next: ")
        for size in (6, 8, 12):
            assert f"OPEN claims={len(ids)} ids={','.join(ids)}" in lines[-size:]
        assert sum(" is open in attack" in line for line in lines) == len(ids)
