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
    GAP,
    GEAR_COMMAND,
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


def _assert_role_next(cv: Converge, text: str, actor: str, *, structured: bool = False) -> None:
    command = GEAR_COMMAND.removesuffix(" converge converge") + " cli coordination poll"
    assert text.startswith("next: ") and text.endswith(command)
    if not structured:
        assert "main" in text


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


def _to_attack(cv: Converge, lenses: str = "correctness,security") -> None:
    """Two claims, find coverage, escalate, and cut-before: F001 kept, F002 unverified."""
    cv.init(lenses=lenses, config=TASK)
    cv.file(claim="None crashes the parser")
    cv.file(claim="log line typo")
    cv.cover(lenses=tuple(lenses.split(",")))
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
                 "--angle", "broken-caller", "--origin", "lens", "--loc", "a.py:1",
                 "--claim", "c", "--trigger", "t", *FILE_ARGS)
    assert out[:-1] == ['FILED F001']
    _assert_role_next(cv, out[-1], FINDER, structured=False)
    out = _lines(cv, "find-run", "s1", "--as", FINDER, "--lens", "correctness",
                 "--angle", "broken-caller", "--tell", "t", "--searches", "s",
                 "--positive-control", "p", "--result", "F001")
    assert out[:-1] == ['FIND-RUN seq=3 lens=correctness angle=broken-caller']
    _assert_role_next(cv, out[-1], FINDER, structured=False)
    out = _lines(cv, "angle-na", "s1", "--as", FINDER, "--phase", "find",
                 "--angle", "broken-write", "--lens", "correctness", "--reason", "no I/O")
    assert out[:-1] == ['ANGLE-NA seq=4 phase=find angle=broken-write']
    _assert_role_next(cv, out[-1], FINDER, structured=False)

    cv.cover()
    cv.ok("escalate", "s1", "--as", FINDER, "--claim", "F001")
    out = _cut(cv, "F001", "before", "wrong-output")
    _assert_role_next(cv, out[-1], CUTTER, structured=False)


# -- attack, reply, verdict ---------------------------------------------------------


@pytest.mark.real_gear
def test_attack_reply_verdict_walk_the_dispute(cv: Converge) -> None:
    _to_attack(cv)
    out = _attack(cv, BATCH_1[0], outcome="refuted").stdout.splitlines()
    assert out[:-1] == [f'ATTACK seq={_seq(out)} F001 batch=1 angle={BATCH_1[0]} outcome=refuted', 'CLAIM claim=F001 kind=finding status=survived batch=1 batch_state=open']
    _assert_role_next(cv, out[-1], R1, structured=False)
    for angle in BATCH_1[1:4]:
        _attack(cv, angle)
    out = _lines(cv, "angle-na", "s1", "--as", R1, "--phase", "attack", "--claim", "F001",
                 "--angle", BATCH_1[4], "--reason", "no default in the diff")
    _assert_role_next(cv, out[-1], R1, structured=False)
    cv.finish_checks()
    before = cv.path().read_bytes()
    err = cv.refused("reply", "s1", "--as", R1, "--claim", "F001", "--batch", "1", "--stance", "withdraw")
    assert "only F001's finder" in err
    err = cv.refused("reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1", "--stance", "rebut")
    assert "evidence" in err
    assert cv.path().read_bytes() == before
    out = _lines(cv, "reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1",
                 "--stance", "rebut", "--evidence", "the caller in b.py:4 passes None",
                 "--text", "None from b.py:4 crashes the parser")
    assert out[:-1] == [f'REPLY seq={_seq(out)} F001 batch=1 stance=rebut', 'CLAIM claim=F001 kind=finding status=survived batch=1 batch_state=awaiting-verdict']
    _assert_role_next(cv, out[-1], FINDER, structured=False)
    before = cv.path().read_bytes()
    err = cv.refused("verdict", "s1", "--as", R1, "--claim", "F001", "--batch", "1", "--verdict", "reject-reply")
    assert "reject-reply needs `evidence`" in err
    assert cv.path().read_bytes() == before
    out = _lines(cv, "verdict", "s1", "--as", R1, "--claim", "F001", "--batch", "1",
                 "--verdict", "accept-reply")
    assert out[:-1] == [f'VERDICT seq={_seq(out)} F001 batch=1 verdict=accept-reply', 'CLAIM claim=F001 kind=finding status=survived batch=1 batch_state=done']
    _assert_role_next(cv, out[-1], R1, structured=False)
    assert cv.status(full=True)["by_id"]["F001"]["claim"] == "None from b.py:4 crashes the parser"


def test_withdraw_kills_the_claim(cv: Converge) -> None:
    _to_attack(cv)
    for angle in BATCH_1:
        _attack(cv, angle, outcome="refuted" if angle == BATCH_1[0] else "no-refutation")
    cv.finish_checks()
    out = _lines(cv, "reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1",
                 "--stance", "withdraw")
    assert out[:-1] == [f'REPLY seq={_seq(out)} F001 batch=1 stance=withdraw', 'CLAIM claim=F001 kind=finding status=killed batch=1 batch_state=killed']
    _assert_role_next(cv, out[-1], FINDER, structured=False)
    claim = cv.status(full=True)["by_id"]["F001"]
    assert (claim["status"], claim["cut"], claim["batch"], claim["batch_state"]) == (
        "killed", "no", None, None)

    before = cv.path().read_bytes()
    assert "killed" in _attack(cv, "late check", agent=R2, batch="fresh-eye", code=2).stderr
    assert "killed" in cv.cut("F001", 1, code=2).stderr
    assert cv.path().read_bytes() == before
    event = cv.events()[-1]
    assert (event["event"], event["stance"]) == ("reply", "withdraw")


# -- status ------------------------------------------------------------------------


def test_status_emits_trigger_evidence_tier(cv: Converge) -> None:
    cv.init(config=TASK)
    cv.file(claim="None crashes the parser", evidence="pytest -k parse: TypeError at a.py:10",
            tier="reproduced")
    cv.file(claim="log line typo", tier="inferred")
    summary = cv.status()
    assert all({"claim", "loc", "evidence", "trigger", "na_reasons"}.isdisjoint(row) for row in summary["claims"])
    claims = {cid: json.loads(cv.ok("status", "s1", "--claim", cid, "--json").stdout)["claims"][0]
              for cid in ("F001", "F002")}
    assert {key: claims["F001"][key] for key in ("loc", "trigger", "evidence", "tier")} == {
        "loc": "src/a.py:10", "trigger": "caller passes None",
        "evidence": "pytest -k parse: TypeError at a.py:10", "tier": "reproduced"}
    assert (claims["F002"]["evidence"], claims["F002"]["tier"]) == (FILE_EVIDENCE, "inferred")
    out = _lines(cv, "status", "s1")
    assert summary["detail"] in "\n".join(out)
    detail = cv.ok("status", "s1", "--claim", "F001").stdout
    assert "TypeError at a.py:10" in detail and "reproduced" in detail and "log line typo" not in detail
    assert "F999" in cv.refused("status", "s1", "--claim", "F999")
    rendered = json.loads(cv.ok("render", "s1", "--json").stdout)
    assert rendered["claims"] == [
        {"id": "F001", "claim": "None crashes the parser", "loc": "src/a.py:10", "trigger": "caller passes None",
         "evidence": "pytest -k parse: TypeError at a.py:10", "tier": "reproduced", "artifact_patch_eligible": False},
        {"id": "F002", "claim": "log line typo", "loc": "src/a.py:10", "trigger": "caller passes None", "evidence": FILE_EVIDENCE,
         "tier": "inferred", "artifact_patch_eligible": False}]


@pytest.mark.parametrize("lenses", [pytest.param("correctness", id="one-lens"), pytest.param("correctness,security", id="mixed-lenses")])
def test_status_prints_claims_plan_and_next(cv: Converge, lenses: str) -> None:
    _to_attack(cv, lenses)
    compact = cv.status()["by_id"]
    assert compact["F001"]["status"] == "survived"
    assert compact["F001"]["fixed_remaining"] == list(BATCH_1)
    assert not compact["F002"].get("fixed_remaining")
    _attack(cv, BATCH_1[0])
    out = _lines(cv, "status", "s1")
    assert out[0] == (f"SLATE s1 lenses={lenses} phase=attack cutoff=none claims=2 "
                      f"difficulty_basis=artifact agents=4/5 advisor=- task_config={cv.root / 's1.task.yaml'}")
    assert "F001 status=survived cut=no" in out[1] and f"open_checks={len(BATCH_1)-1}" in out[1]
    assert "F002 status=unverified cut=yes" in out[2] and "open_checks=0" in out[2]
    assert "gap_hunt_done:" in "\n".join(out)
    assert f"PLAN 1 F001 attack r1 batch=1 angles={','.join(BATCH_1[1:])}" in out
    assert out[-1] == f"next: attack: r1 attack F001 batch 1; plan: {_plan(cv)}"
    data = cv.status(full=True)
    assert data["phase"] == "attack"
    assert data["steps"] == TASK["steps"]
    assert data["caps"] == {"cut_rounds": 5, "per_lens": {"default": 50}, "agents": 5,
                            "checks_per_batch": 225, "fresh_eye": 5, "batch_items": 30, "claims": 20}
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

    cv.no_refutation()
    cv.rate()
    data = cv.status()
    assert (data["phase"], data["plan"]) == ("cutoff", [])
    out = _lines(cv, "status", "s1")
    assert not [line for line in out if line.startswith("PLAN")]
    assert out[-1] == "next: " + _cmd(cv, "cutoff s1 --dir {dir}")


def test_status_requires_gap_hunt_before_escalation(cv: Converge) -> None:
    cv.init(config={**TASK, "steps": {"cut": "both", "gap_hunt": True, "escalate": True}})
    cv.file()
    before = cv.path().read_bytes()
    err = cv.file(agent=GAP, origin="gap-hunt", claim="ticket asks for retries", code=2)
    assert all(part in err for part in ("gap-hunt", "coverage"))
    assert cv.path().read_bytes() == before
    cv.cover()
    assert _lines(cv, "status", "s1")[-1] == (
        "next: give gap-hunter its gap hunt assignment on its executing host, including the completion action")
    assert "phase gap-hunt" in cv.refused("escalate", "s1", "--as", FINDER, "--claim", "F001")
    assert cv.file(agent=GAP, origin="gap-hunt", claim="ticket asks for retries") == "F002"
    cv.ok("gap-hunt-done", "s1", "--as", GAP)
    cv.ok("escalate", "s1", "--as", FINDER, "--claim", "F001")
    cv.ok("escalate", "s1", "--as", GAP, "--claim", "F002")
    assert "cut-before" in _lines(cv, "status", "s1")[-1]
    before = cv.path().read_bytes()
    err = cv.file(agent=GAP, origin="gap-hunt", claim="late gap", code=2)
    assert all(part in err for part in ("claims", "before", "escalate"))
    assert cv.path().read_bytes() == before


def _gap_slate(cv: Converge) -> None:
    cv.init(config={**TASK, "steps": {"cut": "both", "gap_hunt": True, "escalate": True}})
    cv.file()
    cv.cover()


@pytest.mark.parametrize("missing", [pytest.param("fields", id="missing-coordinates"), pytest.param("newline", id="split-label")])
def test_gap_hunt_file_accepts_a_free_angle_label(cv: Converge, missing: str) -> None:
    _gap_slate(cv)
    args = ["file", "s1", "--as", GAP, "--loc", "src/a.py:10", "--claim", "ticket asks for retries",
            "--trigger", "caller passes None", "--origin", "gap-hunt", *FILE_ARGS]
    before = cv.path().read_bytes()
    invalid = ["--lens", "gap-hunt", "--angle", "retry\ntiming"] if missing == "newline" else []
    err = cv.ok(*args, *invalid, code=2).stderr
    assert "`angle`" in err
    if missing == "fields":
        assert "`lens`" in err
    assert cv.path().read_bytes() == before
    result = cv.ok(*args, "--lens", "gap-hunt", "--angle", "retry timing")
    assert result.stdout.split()[1] == "F002"
    assert cv.events()[-1]["angle"] == "retry timing"


# -- cut after, cutoff, render, gate, converged -------------------------------------


def _to_cutoff(cv: Converge) -> None:
    _to_attack(cv)
    for angle in BATCH_1:
        _attack(cv, angle)
    _attack(cv, "retry timing", "--last", agent=R2, batch="fresh-eye")
    _cut(cv, "F001", "after", "wrong-output")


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
    render = cv.ok("render", "s1", "--full").stdout
    assert "findings=1 follow-up=1 killed=0 converged=yes" in render
    assert _lines(cv, "gate", "s1") == [f"GATE ok s1 cutoff_seq={seq}",
                                        "next: " + _cmd(cv, "converged s1 --dir {dir}")]
    assert _lines(cv, "status", "s1")[-1] == "next: " + _cmd(cv, "render s1 --dir {dir}")
    assert _lines(cv, "converged", "s1") == ["CONVERGED",
                                             "next: end the slate with outcome converged"]

    assert cv.status()["next"] == _cmd(cv, "render s1 --dir {dir}")


def test_converged_lists_the_disputed_findings(cv: Converge) -> None:
    cv.ready(cut="after")
    cv.batch_1(refuted=(BATCH_1[0],))
    cv.finish_checks()
    cv.ok("reply", "s1", "--as", FINDER, "--claim", "F001", "--batch", "1", "--stance", "rebut",
          "--evidence", "b.py:4 passes None")
    cv.ok("verdict", "s1", "--as", R1, "--claim", "F001", "--batch", "1",
          "--verdict", "reject-reply", "--evidence", "b.py:4 is dead code")
    cv.rate(impact="security")
    cv.ok("cutoff", "s1")
    assert _lines(cv, "converged", "s1", code=1) == [
        "OPEN phase=done claims=1", "F001 disputed cut=no",
        "next: end the slate with outcome unconverged; disputed findings: F001"]
    assert cv("gate", "s1", "--dir", str(cv.dir)).stdout.startswith("GATE ok s1 ")


def _example(name: str) -> str:
    from converge import cli_common

    return cli_common.EXAMPLES[name]
