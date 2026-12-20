"""Every slate command through the CLI, with its printed lines and its `next:` step."""
from __future__ import annotations

import json
import shlex
from typing import Any

import pytest

from conftest import (
    BATCH_1,
    CHOICE,
    CUT_EVIDENCE,
    CUTTER,
    DISABLED,
    FILE_ARGS,
    FILE_EVIDENCE,
    FINDER,
    GEAR_COMMAND,
    MAIN,
    R1,
    R2,
    Converge,
)

TASK = {"steps": {"cut": "both", "gap_hunt": False, "escalate": True},
        "angles": {"disable": DISABLED}}


def _cmd(cv: Converge, rest: str) -> str:
    return f"{GEAR_COMMAND} {rest.format(dir=shlex.quote(str(cv.dir)))}"


def _plan(cv: Converge) -> str:
    return _cmd(cv, "status s1 --dir {dir}")


def _role_next(cv: Converge, actor: str, *, structured: bool = False) -> str:
    prefix = "refresh your work: " if structured else "report the result to main; refresh your work: "
    return "next: " + prefix + GEAR_COMMAND.removesuffix(" converge converge") + " cli coordination poll"


def _lines(cv: Converge, *args: str, code: int = 0) -> list[str]:
    return cv.ok(*args, code=code).stdout.splitlines()


def _attack(cv: Converge, angle: str, *extra: str, agent: str = R1, batch: Any = 1,
            outcome: str = "no-refutation", code: int = 0) -> Any:
    return cv.check_cli("F001", angle, *extra, agent=agent, batch=batch, outcome=outcome,
                         code=code)


def _cut(cv: Converge, claim: str, when: str, impact: str) -> list[str]:
    after = ("--difficulty", "cross-cutting", "--choice", CHOICE) if when == "after" else ()
    return _lines(cv, "cut", "s1", "--as", CUTTER, "--claim", claim, "--when", when,
                  "--round", "1", "--impact", impact, "--size", "one", "--reach", "normal",
                  *after, *CUT_EVIDENCE)


def _accept(cv: Converge, claim: str, when: str) -> list[str]:
    return _lines(cv, "accept", "s1", "--as", FINDER, "--claim", claim, "--when", when,
                  "--round", "1")


def _seq(lines: list[str]) -> str:
    return lines[0].split()[1].removeprefix("seq=")


def _to_attack(cv: Converge) -> None:
    """Two claims, find coverage, escalate, and cut-before: F001 kept, F002 unverified."""
    cv.init(config=TASK)
    cv.file(claim="None crashes the parser")
    cv.file(claim="log line typo")
    cv.cover()
    for claim in ("F001", "F002"):
        cv.ok("escalate", "s1", "--as", FINDER, "--claim", claim)
    _cut(cv, "F001", "before", "wrong-output")
    _accept(cv, "F001", "before")
    _cut(cv, "F002", "before", "cosmetic")
    _accept(cv, "F002", "before")


# -- find, escalate, cut before ----------------------------------------------------


def test_find_commands_print_the_finder_step(cv: Converge) -> None:
    cv.init(config=TASK)
    out = _lines(cv, "file", "s1", "--as", FINDER, "--lens", "correctness",
                 "--angle", "changed-contract", "--origin", "lens", "--loc", "a.py:1",
                 "--claim", "c", "--trigger", "t", *FILE_ARGS)
    assert out == ["FILED F001", _role_next(cv, FINDER, structured=False)]
    out = _lines(cv, "find-run", "s1", "--as", FINDER, "--lens", "correctness",
                 "--angle", "changed-contract", "--tell", "t", "--searches", "s",
                 "--positive-control", "p", "--result", "F001")
    assert out == ["FIND-RUN seq=3 lens=correctness angle=changed-contract", _role_next(cv, FINDER, structured=False)]
    out = _lines(cv, "angle-na", "s1", "--as", FINDER, "--phase", "find",
                 "--angle", "failure-path", "--lens", "correctness", "--reason", "no I/O")
    assert out == ["ANGLE-NA seq=4 phase=find angle=failure-path", _role_next(cv, FINDER, structured=False)]


def test_escalate_and_cut_before_print_the_plan_step(cv: Converge) -> None:
    cv.init(config=TASK)
    cv.file()
    cv.file(claim="another supported claim")
    cv.cover()
    out = _lines(cv, "escalate", "s1", "--as", FINDER, "--claim", "F001")
    assert out[-1] == _role_next(cv, FINDER, structured=False)
    out = _lines(cv, "escalate", "s1", "--as", FINDER, "--claim", "F002")
    assert out[0].endswith(" F002 wider=no")
    assert out[-1] == _role_next(cv, FINDER, structured=False)
    out = _cut(cv, "F001", "before", "wrong-output")
    assert out == [f"CUT seq={_seq(out)} F001 when=before round=1",
                   "CLAIM claim=F001 kind=finding status=survived",
                   (_role_next(cv, CUTTER, structured=False))]
    out = _lines(cv, "rebut", "s1", "--as", FINDER, "--claim", "F001", "--when", "before",
                 "--evidence", "prod shows every call")
    assert out == [f"REBUT seq={_seq(out)} F001 when=before",
                   "CLAIM claim=F001 kind=finding status=survived",
                   _role_next(cv, FINDER, structured=False)]


def test_cut_before_leads_to_the_attack(cv: Converge) -> None:
    cv.init(config=TASK)
    cv.file()
    cv.cover()
    cv.ok("escalate", "s1", "--as", FINDER, "--claim", "F001")
    _cut(cv, "F001", "before", "wrong-output")
    out = _accept(cv, "F001", "before")
    assert out == [f"ACCEPT seq={_seq(out)} F001 when=before round=1",
                   "CLAIM claim=F001 kind=finding status=survived",
                   _role_next(cv, FINDER, structured=False)]


# -- attack, reply, verdict ---------------------------------------------------------


def test_attack_reply_verdict_walk_the_dispute(cv: Converge) -> None:
    _to_attack(cv)
    out = _attack(cv, BATCH_1[0], outcome="refuted").stdout.splitlines()
    assert out == [f"ATTACK seq={_seq(out)} F001 batch=1 angle={BATCH_1[0]} outcome=refuted",
                   "CLAIM claim=F001 kind=finding status=survived batch=1 batch_state=open",
                   _role_next(cv, R1, structured=False)]
    for angle in BATCH_1[1:4]:
        _attack(cv, angle)
    out = _lines(cv, "angle-na", "s1", "--as", R1, "--phase", "attack", "--claim", "F001",
                 "--angle", BATCH_1[4], "--reason", "no default in the diff")
    assert out[-1] == _role_next(cv, R1, structured=False)
    out = _lines(cv, "reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1",
                 "--stance", "rebut", "--evidence", "the caller in b.py:4 passes None",
                 "--text", "None from b.py:4 crashes the parser")
    assert out == [f"REPLY seq={_seq(out)} F001 batch=1 stance=rebut",
                   "CLAIM claim=F001 kind=finding status=survived batch=1 batch_state=awaiting-verdict",
                   _role_next(cv, FINDER, structured=False)]
    out = _lines(cv, "verdict", "s1", "--as", R1, "--claim", "F001", "--batch", "1",
                 "--verdict", "accept-reply")
    assert out == [f"VERDICT seq={_seq(out)} F001 batch=1 verdict=accept-reply",
                   "CLAIM claim=F001 kind=finding status=survived batch=1 batch_state=done",
                   _role_next(cv, R1, structured=False)]
    out = _attack(cv, "retry timing", "--last", agent=R2, batch="fresh-eye").stdout.splitlines()
    assert out == [(f"NO-REFUTATION seq={_seq(out)} F001"),
                   "CLAIM claim=F001 kind=finding status=survived batch=fresh-eye batch_state=done",
                   _role_next(cv, R2, structured=True)]
    assert cv.status()["by_id"]["F001"]["claim"] == "None from b.py:4 crashes the parser"


def test_attack_reply_verdict_refusals_print_the_next_step(cv: Converge) -> None:
    _to_attack(cv)
    err = _attack(cv, BATCH_1[0], agent=FINDER, code=2).stderr.splitlines()
    assert err[0] == f"example: {GEAR_COMMAND} {_example('no-refutation')}"
    assert any("finder filed F001 and may not attack it" in line for line in err)
    assert err[-1].startswith("next: correct each listed problem and run ")
    assert err[-1].endswith(" again with the whole batch")
    err = _attack(cv, BATCH_1[0], batch=2, code=2).stderr
    assert "attack: F001's open batch is 1 (open); got batch 2" in err
    for angle in BATCH_1:
        _attack(cv, angle, outcome="refuted" if angle == BATCH_1[0] else "no-refutation")
    err = cv.ok("verdict", "s1", "--as", R1, "--claim", "F001", "--batch", "1",
                "--verdict", "accept-reply", code=2).stderr.splitlines()
    assert ("  - verdict: F001 batch 1 is awaiting-reply-1; verdict needs awaiting-verdict"
            in err)
    assert err[-1] == _role_next(cv, R1, structured=False)
    err = cv.ok("reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1",
                "--stance", "rebut", code=2).stderr
    assert "`evidence` must be a non-empty string" in err
    err = cv.ok("reply", "s1", "--as", R1, "--claim", "F001", "--batch", "1",
                "--stance", "withdraw", code=2).stderr
    assert "reply: only F001's finder finder may reply" in err
    cv.ok("reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1",
          "--stance", "rebut", "--evidence", "b.py:4 passes None")
    err = cv.ok("verdict", "s1", "--as", R1, "--claim", "F001", "--batch", "1",
                "--verdict", "reject-reply", code=2).stderr
    assert "verdict: reject-reply needs `evidence`" in err


def test_withdraw_kills_the_claim(cv: Converge) -> None:
    _to_attack(cv)
    for angle in BATCH_1:
        _attack(cv, angle, outcome="refuted" if angle == BATCH_1[0] else "no-refutation")
    out = _lines(cv, "reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1",
                 "--stance", "withdraw")
    assert out == [f"REPLY seq={_seq(out)} F001 batch=1 stance=withdraw",
                   "CLAIM claim=F001 kind=finding status=killed batch=1 batch_state=killed",
                   _role_next(cv, FINDER, structured=False)]
    claim = cv.status()["by_id"]["F001"]
    assert (claim["status"], claim["cut"], claim["batch"], claim["batch_state"]) == (
        "killed", "no", None, None)


# -- status ------------------------------------------------------------------------


def test_status_emits_trigger_evidence_tier(cv: Converge) -> None:
    cv.init(config=TASK)
    cv.file(claim="None crashes the parser", evidence="pytest -k parse: TypeError at a.py:10",
            tier="reproduced")
    cv.file(claim="log line typo", tier="inferred")
    claims = cv.status()["by_id"]
    assert {key: claims["F001"][key] for key in ("loc", "trigger", "evidence", "tier")} == {
        "loc": "src/a.py:10", "trigger": "caller passes None",
        "evidence": "pytest -k parse: TypeError at a.py:10", "tier": "reproduced"}
    assert (claims["F002"]["evidence"], claims["F002"]["tier"]) == (FILE_EVIDENCE, "inferred")
    out = _lines(cv, "status", "s1")
    assert " tier=reproduced " in out[1] and out[1].startswith("F001 ")
    assert " tier=inferred " in out[2] and out[2].startswith("F002 ")
    rendered = json.loads(cv.ok("render", "s1", "--json").stdout)
    assert rendered["claims"] == [
        {"id": "F001", "trigger": "caller passes None",
         "evidence": "pytest -k parse: TypeError at a.py:10", "tier": "reproduced", "artifact_patch_eligible": False},
        {"id": "F002", "trigger": "caller passes None", "evidence": FILE_EVIDENCE,
         "tier": "inferred", "artifact_patch_eligible": False}]


def test_status_prints_claims_plan_and_next(cv: Converge) -> None:
    _to_attack(cv)
    _attack(cv, BATCH_1[0])
    out = _lines(cv, "status", "s1")
    assert out[0] == ("SLATE s1 lenses=correctness,security phase=attack cutoff=none claims=2 "
                      f"difficulty_basis=artifact agents=4/5 advisor=- task_config={cv.root / 's1.task.yaml'}")
    assert out[1:] == [
        (f"F001 status=survived cut=no tier=traced batch=1 batch_state=open escalated=yes "
        f"fixed_remaining={','.join(BATCH_1[1:])} artifact_patch_eligible=false"),
        ("F002 status=unverified cut=yes tier=traced batch=- batch_state=- escalated=yes "
        f"fixed_remaining={','.join(BATCH_1)} artifact_patch_eligible=false"),
        "ADHOC -",
        f"PLAN 1 F001 attack r1 batch=1 angles={','.join(BATCH_1[1:])}",
        f"next: attack: r1 attack F001 batch 1; plan: {_plan(cv)}"]
    data = cv.status()
    assert data["phase"] == "attack"
    assert data["steps"] == TASK["steps"]
    assert data["caps"] == {"cut_rounds": 5, "per_lens": {"default": 50}, "agents": 5,
                            "angles_per_claim": 5, "batch_items": 30, "claims": 20}
    assert data["plan"] == [[{"claim": "F001", "action": "attack", "agent_role": "r1",
                              "batch": 1, "angles": list(BATCH_1[1:])}]]
    assert {key: data["by_id"]["F001"][key]
            for key in ("status", "cut", "batch", "batch_state", "fixed_remaining")} == {
        "status": "survived", "cut": "no", "batch": 1, "batch_state": "open",
        "fixed_remaining": list(BATCH_1[1:])}
    assert data["adhoc_angles"] == []
    assert data["by_id"]["F002"]["status"] == "unverified"
    assert data["next"] == f"attack: r1 attack F001 batch 1; plan: {_plan(cv)}"
    assert "--json" not in data["next"]


def test_status_prints_phase_cutoff_when_no_plan_row_is_left(cv: Converge) -> None:
    cv.ready(cut="none")
    cv.no_refutation()
    out = _lines(cv, "status", "s1")
    assert " phase=cutoff " in out[0]
    assert not [line for line in out if line.startswith("PLAN")]
    assert out[-1] == "next: " + _cmd(cv, "cutoff s1 --dir {dir}")
    data = cv.status()
    assert (data["phase"], data["plan"]) == ("cutoff", [])


def test_status_requires_gap_hunt_before_escalation(cv: Converge) -> None:
    cv.init(config={**TASK, "steps": {"cut": "both", "gap_hunt": True, "escalate": True}})
    cv.file()
    cv.cover()
    assert _lines(cv, "status", "s1")[-1] == (
        "next: give r2 its gap hunt assignment on its executing host, including the completion action")
    assert "phase gap-hunt" in cv.refused("escalate", "s1", "--as", FINDER, "--claim", "F001")
    cv.ok("gap-hunt-done", "s1", "--as", R2)
    cv.ok("escalate", "s1", "--as", FINDER, "--claim", "F001")
    assert _lines(cv, "status", "s1")[-1] == (
        f"next: cut-before: cutter cut-before F001; plan: {_plan(cv)}")


def test_gap_hunt_file_needs_lens_and_angle(cv: Converge) -> None:
    cv.init(config={**TASK, "steps": {"cut": "both", "gap_hunt": True, "escalate": True}})
    cv.file()
    cv.cover()
    err = cv.ok("file", "s1", "--as", R2, "--loc", "src/a.py:10", "--claim", "ticket asks for retries",
                "--trigger", "caller passes None", "--origin", "gap-hunt",
                "--evidence", FILE_EVIDENCE, "--tier", "traced", code=2).stderr
    assert "`lens` must be a non-empty string" in err
    assert "`angle` must be a non-empty string" in err
    assert cv.file(agent=R2, origin="gap-hunt", claim="ticket asks for retries") == "F002"


def _gap_slate(cv: Converge) -> None:
    cv.init(config={**TASK, "steps": {"cut": "both", "gap_hunt": True, "escalate": True}})
    cv.file()
    cv.cover()


def test_gap_hunt_file_accepts_a_free_angle_label(cv: Converge) -> None:
    _gap_slate(cv)
    result = cv("file", "s1", "--dir", str(cv.dir), "--as", R2, "--lens", "gap-hunt",
                "--angle", "retry timing", "--loc", "src/a.py:10", "--claim", "ticket asks for retries",
                "--trigger", "caller passes None", "--origin", "gap-hunt", *FILE_ARGS)
    assert result.stdout.split()[1] == "F002"
    assert cv.events()[-1]["angle"] == "retry timing"


@pytest.mark.parametrize("angle", ["", " retry timing", "retry timing ", "retry\ntiming"])
def test_gap_hunt_file_refuses_a_bad_angle_label(cv: Converge, angle: str) -> None:
    _gap_slate(cv)
    before = cv.path().read_bytes()
    result = cv("file", "s1", "--dir", str(cv.dir), "--as", R2, "--lens", "gap-hunt",
                "--angle", angle, "--loc", "src/a.py:10", "--claim", "ticket asks for retries",
                "--trigger", "caller passes None", "--origin", "gap-hunt", *FILE_ARGS, code=2)
    assert "`angle`" in result.stderr
    assert cv.path().read_bytes() == before


def test_unknown_find_angle_lists_the_find_angles(cv: Converge) -> None:
    cv.init()
    ids = "changed-contract, failure-path, god-object"
    suffix = f"(not in this slate's init snapshot); find angles: {ids}"
    d = str(cv.dir)
    err = cv("file", "s1", "--dir", d, "--as", FINDER, "--lens", "correctness", "--angle", "nope",
             "--loc", "a.py:1", "--claim", "c", "--trigger", "t", "--origin", "lens", *FILE_ARGS,
             code=2).stderr
    assert f"unknown find angle 'nope' {suffix}" in err
    err = cv("find-run", "s1", "--dir", d, "--as", FINDER, "--lens", "correctness", "--angle", "nope",
             "--tell", "t", "--searches", "s", "--positive-control", "p", "--result", "none",
             code=2).stderr
    assert f"unknown find angle 'nope' {suffix}" in err
    err = cv("angle-na", "s1", "--dir", d, "--as", FINDER, "--phase", "find", "--angle", "nope",
             "--lens", "correctness", "--reason", "r", code=2).stderr
    assert f"unknown find angle 'nope' {suffix}" in err


def test_unknown_find_angle_on_a_slate_without_find_angles(cv: Converge) -> None:
    cv.init(config={"angles": {"disable": ["changed-contract", "failure-path", "god-object"]}})
    err = cv("file", "s1", "--dir", str(cv.dir), "--as", FINDER, "--lens", "correctness",
             "--angle", "nope", "--loc", "a.py:1", "--claim", "c", "--trigger", "t",
             "--origin", "lens", *FILE_ARGS, code=2).stderr
    assert ("unknown find angle 'nope' (not in this slate's init snapshot); "
            "this slate has no find angles") in err


def test_attack_angle_refusal_keeps_its_text(cv: Converge) -> None:
    cv.ready()
    problems = cv.check("F001", "made-up")
    assert any(problem.endswith("unknown attack angle 'made-up' (not in this slate's init snapshot)")
               for problem in problems)
    assert not any("find angles" in problem for problem in problems)


def test_file_help_names_the_angle_by_origin(cv: Converge) -> None:
    file_help = " ".join(cv("file", "--help").stdout.split())
    assert ("a saved angle id for origin `lens`, a free one-line label for origin `gap-hunt`"
            in file_help)
    find_run_help = " ".join(cv("find-run", "--help").stdout.split())
    assert "saved angle id; fresh-eye attacks instead use a new printable one-line name" in find_run_help


def test_find_run_help_names_the_result_forms(cv: Converge) -> None:
    out = " ".join(cv.ok("find-run", "s1", "--help").stdout.split())
    assert "`none` if the find filed no claim, else the claim ids it filed, comma-separated" in out


def test_gap_hunt_files_only_between_coverage_and_the_first_escalate(cv: Converge) -> None:
    cv.init(config={**TASK, "steps": {"cut": "both", "gap_hunt": True, "escalate": True}})
    cv.file()
    err = cv.file(agent=R2, origin="gap-hunt", claim="ticket asks for retries", code=2)
    assert "file: gap-hunt claims are filed after find coverage is complete" in err
    assert err.splitlines()[-1] == (
        _role_next(cv, R2, structured=False))
    cv.cover()
    cv.ok("gap-hunt-done", "s1", "--as", R2)
    cv.ok("escalate", "s1", "--as", FINDER, "--claim", "F001")
    err = cv.file(agent=R2, origin="gap-hunt", claim="ticket asks for retries", code=2)
    assert "file: claims are filed before the first escalate, cut or attack event" in err
    assert err.splitlines()[-1] == _role_next(cv, R2, structured=False)


def test_one_refuter_slate_has_no_gap_hunt(cv: Converge) -> None:
    cv.init("s1", "correctness,security", MAIN, "--refuters", "1",
            config={**TASK, "steps": {"cut": "both", "gap_hunt": True, "escalate": True}})
    cv.file()
    cv.cover()
    assert _lines(cv, "status", "s1")[-1] == (
        f"next: escalate: finder escalate F001; plan: {_plan(cv)}")
    assert "a one-refuter slate has no gap hunt" in cv.file(
        agent=R2, origin="gap-hunt", claim="ticket asks for retries", code=2)


# -- cut after, cutoff, render, gate, converged -------------------------------------


def _to_cutoff(cv: Converge) -> None:
    _to_attack(cv)
    for angle in BATCH_1:
        _attack(cv, angle)
    _attack(cv, "retry timing", "--last", agent=R2, batch="fresh-eye")
    _cut(cv, "F001", "after", "wrong-output")


def test_cut_after_accept_names_the_cutoff(cv: Converge) -> None:
    _to_cutoff(cv)
    out = _accept(cv, "F001", "after")
    assert out == [f"ACCEPT seq={_seq(out)} F001 when=after round=1",
                   "CLAIM claim=F001 kind=finding status=survived",
                   _role_next(cv, FINDER, structured=False)]


def test_cutoff_gate_render_converged(cv: Converge) -> None:
    _to_cutoff(cv)
    cutoff_step = "next: " + _cmd(cv, "cutoff s1 --dir {dir}")
    err = cv.ok("cutoff", "s1", code=2).stderr.splitlines()
    assert err[0] == f"example: {GEAR_COMMAND} {_example('cutoff')}"
    assert err[-4:] == ["converge: refused:", "  - F001 is open in cut-after",
                        "OPEN claims=1 ids=F001",
                        f"next: cut-after: finder accept F001; plan: {_plan(cv)}"]
    out = _lines(cv, "gate", "s1", code=1)
    assert out == ["GATE fail s1", "F001 is open in cut-after",
                   f"no current cutoff (run `{GEAR_COMMAND} cutoff` after the last state change)",
                   "OPEN claims=1 ids=F001",
                   f"next: cut-after: finder accept F001; plan: {_plan(cv)}"]
    _accept(cv, "F001", "after")
    assert _lines(cv, "converged", "s1", code=1) == ["OPEN phase=cutoff claims=0", cutoff_step]
    assert _lines(cv, "gate", "s1", code=1) == [
        "GATE fail s1", f"no current cutoff (run `{GEAR_COMMAND} cutoff` after the last state change)",
        cutoff_step]
    out = _lines(cv, "cutoff", "s1")
    seq = out[0].split()[1].removeprefix("seq=")
    assert out == [f"CUTOFF seq={seq} fix-now=0 fixed=0 findings=1 follow-up=1 killed=0",
                   "F001 finding status=survived cut=no rank=1 reason=report_if[0]",
                   "F002 follow-up status=unverified cut=yes rank=2 reason=unverified",
                   "next: " + _cmd(cv, "render s1 --dir {dir}")]
    assert _lines(cv, "cutoff", "s1") == out
    render = cv.ok("render", "s1").stdout
    assert "findings=1 follow-up=1 killed=0 converged=yes" in render
    assert _lines(cv, "gate", "s1") == [f"GATE ok s1 cutoff_seq={seq}",
                                        "next: " + _cmd(cv, "converged s1 --dir {dir}")]
    assert _lines(cv, "status", "s1")[-1] == "next: " + _cmd(cv, "render s1 --dir {dir}")
    assert _lines(cv, "converged", "s1") == ["CONVERGED",
                                             "next: end the slate with outcome converged"]


def test_converged_lists_the_disputed_findings(cv: Converge) -> None:
    cv.ready(cut="after")
    cv.batch_1(refuted=(BATCH_1[0],))
    cv.ok("reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1", "--stance", "rebut",
          "--evidence", "b.py:4 passes None")
    cv.ok("verdict", "s1", "--as", R1, "--claim", "F001", "--batch", "1",
          "--verdict", "reject-reply", "--evidence", "b.py:4 is dead code")
    out = _lines(cv, "reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1",
                 "--stance", "rebut", "--evidence", "the router reaches b.py:4")
    assert out[1] == "CLAIM claim=F001 kind=finding status=disputed batch=1 batch_state=done"
    assert out[-1] == _role_next(cv, FINDER, structured=False)
    assert _lines(cv, "converged", "s1", code=1) == [
        "OPEN phase=attack claims=1", "F001 open in attack",
        f"next: attack: r2 attack F001 batch fresh-eye; plan: {_plan(cv)}"]
    cv.fresh_eye()
    cv.rate(impact="security")
    cv.ok("cutoff", "s1")
    assert _lines(cv, "converged", "s1", code=1) == [
        "OPEN phase=done claims=1", "F001 disputed cut=no",
        "next: end the slate with outcome unconverged; disputed findings: F001"]
    assert cv("gate", "s1", "--dir", str(cv.dir)).stdout.startswith("GATE ok s1 ")


def test_examples_and_frequent_list_the_attack_commands() -> None:
    from converge import cli_common

    for name in ("attack", "reply", "verdict"):
        assert name in cli_common.EXAMPLES and name in cli_common.FREQUENT


def _example(name: str) -> str:
    from converge import cli_common

    return cli_common.EXAMPLES[name]


def test_init_prints_its_head(cv: Converge) -> None:
    out = _lines(cv, "init", "s1", "--as", MAIN, "--lenses", "correctness",
                 "--angles", str(cv.angles), "--project-root", str(cv.project))
    assert out[0].startswith("INIT s1 lenses=correctness angles=")
    assert out[0].endswith(f"path={cv.path()}")
