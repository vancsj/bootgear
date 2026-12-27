"""`gate --kind triage --report <file>`: no claim is disputed or unverified; each surviving
claim is reproduced and has a report row with the slate tier, a command and an output; each
row names a slate claim and quotes its text; the report has the five headings; at least one
claim survives, or the cause is unresolved (`Status: unresolved` first in `## Cause`) and none
does; each surviving claim has a `reproduction-rerun` attack. A killed claim needs no tier and no
row. A gate call without the options keeps the plain checks."""
from __future__ import annotations

import os
import shlex
from pathlib import Path

import pytest
from events_test_support import has_problem

from conftest import BATCH_1, DISABLED, FIND_ANGLES, FINDER, GEAR_COMMAND, R1, Converge

RERUN = "reproduction-rerun"
TRIAGE_ANGLES = FIND_ANGLES + f"""\
- id: {RERUN}
  tag: attack
  tell: the claim quotes a reproduction command and its output
  asks: does a re-run of the command show the quoted output in substance?
"""
HEADINGS = ("Cause", "Impact", "Confidence", "Next action", "Solutions")
COLUMNS: tuple[str, ...] = ("id", "claim", "tier", "command", "output")
# The claim and output cells hold an escaped pipe and a line break: a split on `\|` shifts
# the tier cell, and the tier check then fails.
COMMAND = "uv run pytest -q tests/test_a.py"
OUTPUT = "1 failed<br>AssertionError: x is None"
TRIAGE_EXAMPLE = "gate <slate> --dir <abs-dir> --kind triage --report <abs-file>"


def _claim(cid: str) -> str:
    """The slate claim text of `cid`."""
    return f"x | y is None\nat a.py:{int(cid[1:])}"


def _slate(cv: Converge, *tiers: str, extra_check: bool = False) -> list[str]:
    """One claim per tier, with a rerun and optionally a separate evidence check."""
    cv.angles.write_text(TRIAGE_ANGLES)
    cv.init("s1", "correctness", config={
        "steps": {"cut": "none", "gap_hunt": False, "escalate": False},
        "angles": {"disable": [*(BATCH_1[1:] if extra_check else BATCH_1), *DISABLED]}})
    ids = [cv.file(claim=_claim(f"F{n:03d}"), tier=tier)
           for n, tier in enumerate(tiers, start=1)]
    cv.cover(lenses=("correctness",))
    return ids


def _survive(cv: Converge, cid: str) -> None:
    assert cv.check(cid, RERUN) == []
    cv.fresh_eye(cid)


def _cutoff(cv: Converge) -> None:
    cv.ok("cutoff", "s1")


def _row(cid: str, tier: str = "reproduced", command: str = COMMAND,
         output: str = OUTPUT, claim: str | None = None) -> tuple[str, ...]:
    """A `## Claims` row; the claim cell defaults to the slate text of `cid`, escaped."""
    text = _claim(cid) if claim is None else claim
    return (cid, text.replace("|", "\\|").replace("\n", "<br>"), tier, command, output)


def _report(cv: Converge, rows: list[tuple[str, ...]],
            headings: tuple[str, ...] = HEADINGS, cause: str | None = None) -> Path:
    lines = ["# Triage report", "", "## Claims", "",
             f"| {' | '.join(COLUMNS)} |", "|---|---|---|---|---|",
             *(f"| {' | '.join(row)} |" for row in rows)]
    for heading in headings:
        body = cause if heading == "Cause" and cause is not None else f"{heading} text."
        if heading == "Solutions":
            body = f"- {rows[0][0]} supports the fix." if rows else "- no-fact: no claim to cite."
        lines += ["", f"## {heading}", "", body]
    path = cv.root / "s1.triage-report.md"
    path.write_text("\n".join(lines) + "\n")
    return path


def _gate(cv: Converge, *options: str, code: int = 0) -> list[str]:
    return cv("gate", "s1", "--dir", str(cv.dir), *options, code=code).stdout.splitlines()


def _triage(cv: Converge, report: Path, code: int = 0) -> list[str]:
    return _gate(cv, "--kind", "triage", "--report", str(report), code=code)


def _fail(lines: list[str]) -> list[str]:
    """The problem lines of a `GATE fail` result."""
    assert lines[0] == "GATE fail s1" and lines[-1].startswith("next: "), lines
    return lines[1:-1]


# -- pass ----------------------------------------------------------------------------


@pytest.mark.parametrize("column", [pytest.param(None, id="plain-cells"), pytest.param("id", id="code-id"), pytest.param("tier", id="code-tier")])
def test_triage_gate_passes_a_reproduced_report(cv: Converge, column: str | None) -> None:
    kept, killed = _slate(cv, "reproduced", "inferred")
    _survive(cv, kept)
    assert cv.check(killed, RERUN, outcome="refuted") == []
    cv.finish_checks()
    cv.ok("reply", "s1", "--as", FINDER, "--claim", killed, "--batch", "1", "--stance", "withdraw")
    _cutoff(cv)
    assert cv.status()["by_id"][killed]["status"] == "killed"
    row = dict(zip(COLUMNS, _row(kept)))
    if column:
        row[column] = f"`{row[column]}`"
    lines = _triage(cv, _report(cv, [tuple(row.values())]))
    assert lines[0].startswith("GATE ok s1 cutoff_seq=")
    assert lines[-1] == f"next: {GEAR_COMMAND} converged s1 --dir {shlex.quote(str(cv.dir))}"


# -- D7 checks ---------------------------------------------------------------------------


@pytest.mark.parametrize(("state", "row", "unresolved", "fragments"), [
    pytest.param("withdrawn", True, True, (), id="withdrawn-unresolved"),
    pytest.param("withdrawn", True, False, ("no claim survived", "Status: unresolved"), id="withdrawn-needs-marker"),
    pytest.param("withdrawn", False, True, ("## Cause", "## Claims", "no row"), id="withdrawn-needs-row"),
    pytest.param("survived", True, True, ("## Cause", "unresolved", "survived"), id="survivor-conflicts"),
    pytest.param("absent", False, True, ("## Cause", "unresolved", "no claims"), id="absent-cause"),
])
def test_unresolved_cause_passes_when_no_claim_survives(cv: Converge, state: str, row: bool,
                                                       unresolved: bool, fragments: tuple[str, ...]) -> None:
    ids = _slate(cv, *(('reproduced',) if state != "absent" else ()))
    if ids:
        cid = ids[0]
        if state == "survived":
            _survive(cv, cid)
        else:
            assert cv.check(cid, RERUN, outcome="refuted") == []
            cv.finish_checks()
            cv.ok("reply", "s1", "--as", FINDER, "--claim", cid, "--batch", "1", "--stance", "withdraw")
    _cutoff(cv)
    report = _report(cv, [_row(ids[0])] if row else [], cause="Status: unresolved" if unresolved else None)
    if fragments:
        problems = _fail(_triage(cv, report, code=1))
        assert len(problems) == 1 and has_problem(problems, *fragments)
    else:
        assert _triage(cv, report)[0].startswith("GATE ok s1 ")


def _survived_report(cv: Converge, solutions: str) -> Path:
    """A report on a slate with one surviving reproduced claim; its Solutions body is `solutions`."""
    (cid,) = _slate(cv, "reproduced")
    _survive(cv, cid)
    _cutoff(cv)
    report = _report(cv, [_row(cid)])
    report.write_text(report.read_text().replace("- F001 supports the fix.", solutions))
    return report


@pytest.mark.parametrize(("solutions", "problem"), [
    pytest.param("- The fix is a process step.", "no-fact: <reason>", id="missing-reason"),
    pytest.param("- F099 is the fix.", "F099", id="unknown-reference"),
])
def test_invalid_solutions_are_refused(cv: Converge, solutions: str, problem: str) -> None:
    report = _survived_report(cv, solutions)
    report.write_text(report.read_text().replace("## Solutions", "## solutions"))
    problems = _fail(_triage(cv, report, code=1))
    assert len(problems) == 1
    assert "## Solutions" in problems[0] and problem in problems[0]


@pytest.mark.parametrize("solutions", [
    "- f001 supports the fix.",
    "- no-fact: the fix asks the reporter for logs.",
])
def test_valid_solutions_pass(cv: Converge, solutions: str) -> None:
    report = _survived_report(cv, solutions)
    assert _triage(cv, report)[0].startswith("GATE ok s1 ")


def test_surviving_claim_without_rerun_attack(cv: Converge) -> None:
    attacked, skipped = _slate(cv, "reproduced", "reproduced", extra_check=True)
    for cid in (attacked, skipped):
        cv.check_cli(cid, BATCH_1[0])
    lines = _triage(cv, _report(cv, [_row(attacked), _row(skipped)]), code=1)
    assert has_problem(_fail(lines), attacked, "open in attack")
    assert has_problem(_fail(lines), attacked, RERUN)
    assert any("OPEN" in line and attacked in line and skipped in line for line in lines)
    _survive(cv, attacked)
    cv.ok("angle-na", "s1", "--as", R1, "--phase", "attack", "--claim", skipped,
          "--angle", RERUN, "--reason", "no command to re-run")
    cv.fresh_eye(skipped)
    _cutoff(cv)
    report = _report(cv, [_row(attacked), _row(skipped)])
    problems = _fail(_triage(cv, report, code=1))
    assert len(problems) == 1
    assert has_problem(problems, skipped, RERUN)


def test_a_disputed_claim_fails_while_another_survives(cv: Converge) -> None:
    kept, disputed = _slate(cv, "reproduced", "reproduced")
    _survive(cv, kept)
    assert cv.check(disputed, RERUN, outcome="refuted") == []
    reply = ("reply", "s1", "--as", FINDER, "--claim", disputed, "--batch", "1",
             "--stance", "rebut")
    cv.finish_checks()
    cv.ok(*reply, "--evidence", "the re-run shows the quoted output")
    cv.ok("verdict", "s1", "--as", R1, "--claim", disputed, "--batch", "1",
          "--verdict", "reject-reply", "--evidence", "the re-run passes")
    cv.fresh_eye(disputed)
    _cutoff(cv)
    assert cv.status()["by_id"][disputed]["status"] == "disputed"
    report = _report(cv, [_row(kept), _row(disputed)])
    problems = _fail(_triage(cv, report, code=1))
    assert len(problems) == 1
    assert has_problem(problems, disputed, 'disputed')


def test_every_problem_in_one_run(cv: Converge) -> None:
    first, second = _slate(cv, "reproduced", "traced")
    for cid in (first, second):
        _survive(cv, cid)
    _cutoff(cv)
    report = _report(cv, [_row(first, tier="traced", claim="wrong claim", command="", output=""), _row("F009")],
                     ("Impact", "Confidence", "Next action"))
    lines = _triage(cv, report, code=1)
    problems = _fail(lines)
    expected = [(second, "tier", "traced", "reproduced"), (first, "tier", "traced", "reproduced"),
                (first, "claim", "wrong claim"), (first, "command", "empty"), (first, "output", "empty"),
                ("F009", "no slate claim"), (second, "no row", "## Claims"),
                ("## Cause", "heading"), ("## Solutions", "heading")]
    assert len(problems) == len(expected)
    for identifiers in expected:
        assert has_problem(problems, *identifiers), problems
    assert lines[-1].startswith("next: ") and "triage" in lines[-1]
    assert _gate(cv)[0].startswith("GATE ok s1 ")


# -- option mismatches ---------------------------------------------------------------


def _refused(cv: Converge, *options: str, code: int = 1) -> list[str]:
    result = cv("gate", "s1", "--dir", str(cv.dir), *options, code=code)
    assert result.stdout == ""
    return result.stderr.splitlines()


def _ready(cv: Converge) -> str:
    (cid,) = _slate(cv, "reproduced")
    _survive(cv, cid)
    _cutoff(cv)
    return cid


@pytest.mark.parametrize("case", [
    pytest.param("kind", id="kind-needs-report"), pytest.param("report", id="report-needs-kind"),
    pytest.param("missing-file", id="report-missing-file"), pytest.param("relative", id="report-relative"),
    pytest.param("base", id="base-needs-kind"), pytest.param("bad-kind", id="unknown-kind"),
])
def test_triage_options_require_each_other(cv: Converge, case: str) -> None:
    cid = _ready(cv)
    report = _report(cv, [_row(cid)])
    cases = {"kind": (("--kind", "triage"), ("needs --report",)),
             "report": (("--report", str(report)), ("needs --kind",)),
             "missing-file": (("--kind", "triage", "--report", str(cv.root / "absent.md")), ("--report", "not a file")),
             "relative": (("--kind", "triage", "--report", os.path.relpath(report, cv.project)), ("--report", "absolute")),
             "base": (("--base-slate", "s1"), ("--base-slate", "needs --kind triage")),
             "bad-kind": (("--kind", "review", "--report", str(report)), ("--kind", "'review'", "triage"))}
    args, fragments = cases[case]
    before = cv.path().read_bytes()
    err = _refused(cv, *args, code=2 if case == "bad-kind" else 1)
    assert all(fragment in "\n".join(err) for fragment in fragments)
    assert cv.path().read_bytes() == before


# -- base slate ------------------------------------------------------------------------


def test_base_slate_passes_when_every_row_is_a_base_claim(cv: Converge) -> None:
    kept, added = _slate(cv, "reproduced", "reproduced")
    for cid in (kept, added):
        _survive(cv, cid)
    _cutoff(cv)
    cv.init("s0", "correctness", config={"steps": {"cut": "none", "gap_hunt": False, "escalate": False},
                                            "angles": {"disable": [*BATCH_1, *DISABLED]}})
    cv.file(slate="s0", claim=_claim(kept), tier="reproduced")
    report = _report(cv, [_row(kept), _row(added)])
    assert _gate(cv, "--kind", "triage", "--report", str(report), "--base-slate", "s1")[0].startswith("GATE ok s1 ")
    problems = _fail(_gate(cv, "--kind", "triage", "--report", str(report), "--base-slate", "s0", code=1))
    assert len(problems) == 1 and has_problem(problems, added, "base slate s0")
