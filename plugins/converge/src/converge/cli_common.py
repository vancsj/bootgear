"""Shared Converge command input, output, and next steps."""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import io
import itertools
import json
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NoReturn

from bootgear_cli import coordination, coordination_cli
from bootgear_cli.clikit import (
    Catalog,
    Refusal,
    current_program,
    dumps,
    emit,
    gear_command,
    refuse,
    render_refusal,
)

from . import assignments, correction, decisions, ledger, protocol, render
from .model import CLAIM_LENS, Claim, Slate

EXIT_NO = 1
EXIT_REFUSED = 2
_MISSING = "continue the finder with the missing angles, then "

# Leaf command -> runnable argv after the program, shown in every refusal.
EXAMPLES = {
    "init": "init --mode both --lenses <a,b> --angles <file> --settlement <file>",
    "file": "file <slate> --dir <dir> --as finder --lens <lens> --angle <angle> --origin lens "
            '--loc <path:range[,range][;path:range[,range]]> --claim "<claim>" --trigger "<trigger>" --evidence "<evidence>" '
            "--tier <tier>",
    "escalate": 'escalate <slate> --dir <dir> --as finder --claim F001 --wider "<text>" '
                '--evidence "<route>"',
    "find-run": "find-run <slate> --dir <dir> --as finder --lens <lens> --angle <angle> "
                '--tell "<tell>" --searches "<searches>" --positive-control "<hit>" --result none',
    "angle-na": "angle-na <slate> --dir <dir> --as r1 --phase attack --claim F001 "
                '--angle <angle> --reason "<why>"',
    "gap-hunt-done": "gap-hunt-done <slate> --dir <dir> --as gap-hunter",
    "attack": "attack <slate> --dir <dir> --as r1 --claim F001 --batch 1 --angle <angle> "
              '--tell "<tell>" --evidence "<evidence>" --searches "<searches>" '
              '--positive-control "<hit>"',
    "no-refutation": "no-refutation <slate> --dir <dir> --as r1 --input <batch.json>",
    "act": "act --input <batch.json>",
    "review-check": "review-check --input <evidence.json>",
    "reply": 'reply <slate> --dir <dir> --as finder --claim F001 --batch 1 --stance rebut '
             '--evidence "<new evidence>"',
    "verdict": "verdict <slate> --dir <dir> --as r1 --claim F001 --batch 1 --verdict accept-reply",
    "cut": "cut <slate> --dir <dir> --as cutter --claim F001 --when after --round 1 "
           "--impact wrong-output --size one --reach normal --difficulty local "
           "--evidence <angle>=<evidence>",
    "rebut": 'rebut <slate> --dir <dir> --as finder --claim F001 --when after '
             '--evidence "<new evidence>"',
    "accept": "accept <slate> --dir <dir> --as finder --claim F001 --when after --round 1",
    "fix-check": 'fix-check <slate> --claim F001 --outcome pass '
                 '--evidence "<checks run and their result>" --review-slate <slate>',
    "status": "status <slate> --dir <dir>",
    "converged": "converged <slate> --dir <dir>",
    "cutoff": "cutoff <slate> --dir <dir>",
    "coverage": "coverage <slate> --dir <dir>",
    "gate": "gate <slate> --dir <abs-dir>",
    "render": "render <slate> --dir <dir>",
    "finish": "finish",
    "abort": 'abort <slate> --reason "<why this visit must stop>"',
    "fallback": 'fallback r2 "launcher exited 1"',
    "angles": "angles --tag find --angles <file>",
    "config": "config validate --project-root <dir>",
    "prune": "prune <slate> <slate> --project-root <dir>",
}
ANGLE_NA_FIND = ("angle-na <slate> --dir <dir> --as finder --phase find --lens <lens> "
                 '--angle <angle> --reason "<why>"')
GATE_TRIAGE = "gate <slate> --dir <abs-dir> --kind triage --report <abs-file>"
FREQUENT = ("file", "attack", "reply", "verdict", "cut", "status", "converged")
CATALOG = Catalog(prog=current_program("converge", "converge"), examples=EXAMPLES, frequent=FREQUENT)
# A `--phase find` call's refusals show the find form of the angle-na example.
FIND_CATALOG = dataclasses.replace(CATALOG, examples={**EXAMPLES, "angle-na": ANGLE_NA_FIND})
# A call that names --kind or --report shows the triage form of the gate example.
TRIAGE_CATALOG = dataclasses.replace(CATALOG, examples={**EXAMPLES, "gate": GATE_TRIAGE})
# A standalone slate's fix-check refusal shows the explicit --dir form.
STANDALONE_FIX_CHECK = ('fix-check <slate> --dir <dir> --as main --claim F001 --outcome pass '
                        '--evidence "<checks run and their result>" --review-slate <slate>')
STANDALONE_CATALOG = dataclasses.replace(CATALOG, examples={**EXAMPLES, "fix-check": STANDALONE_FIX_CHECK})
# Commands that main runs on a coordinated slate without --dir.
MAIN_MUTATIONS = {"cutoff", "fix-check", "review-check"}


def _refuse(problems: list[str], what: str = "refused", code: int = EXIT_REFUSED) -> NoReturn:
    refuse(f"converge: {what}:", [("", p) for p in problems], code=code)


def _refuse_next(args: argparse.Namespace, message: str, problems: Sequence[str | tuple[str, str]],
                 next_step: str, *, catalog: Catalog | None = None, summary: str = "") -> NoReturn:
    """A refusal with its example and command list, then the next step: the last prose
    line, or the error object's `next` in JSON. A problem is a text, or a `(kind, item)` pair
    that the refusal groups under `kind`."""
    buffer = io.StringIO()
    refusal = Refusal(f"converge: {message}:",
                      [("", p) if isinstance(p, str) else p for p in problems], code=EXIT_REFUSED)
    find = args.command == "angle-na" and args.phase == "find"
    standalone = args.command == "fix-check" and not _coordinated(args)
    with contextlib.redirect_stderr(buffer):
        render_refusal(catalog or (FIND_CATALOG if find else STANDALONE_CATALOG if standalone else CATALOG),
                       args.command, refusal, args.output_mode)
    if args.output_mode == "json":
        error = json.loads(buffer.getvalue())
        error["error"]["next"] = next_step
        print(dumps(error), file=sys.stderr)
    else:
        sys.stderr.write(buffer.getvalue())
        if summary:
            print(summary, file=sys.stderr)
        print(f"next: {next_step}", file=sys.stderr)
    sys.exit(EXIT_REFUSED)


def _coordinated(args: argparse.Namespace) -> bool:
    return getattr(args, "coordination_store", None) is not None


def _step(args: argparse.Namespace, name: str, *rest: str, slate: str | None = None) -> str:
    """Runnable `converge <name>` on this slate (or `slate`) and dir, for a `next:` line. The
    commands that main runs on a coordinated slate take no --dir."""
    tail = "".join(f" {part}" for part in rest)
    where = "" if _coordinated(args) and name in MAIN_MUTATIONS else f" --dir {shlex.quote(str(args.dir))}"
    return CATALOG.command(f"{name} {shlex.quote(slate or args.slate)}{where}{tail}")


def _path(args: argparse.Namespace) -> Path:
    try:
        return ledger.slate_path(args.dir, args.slate)
    except ledger.LedgerError as exc:
        _refuse(exc.problems)


def _workflow(args: argparse.Namespace, slate: str) -> list[dict[str, Any]] | None:
    store = getattr(args, "coordination_store", None)
    return store.state["slates"].get(slate, {}).get("workflow", []) if store else None


def _cancellation(args: argparse.Namespace) -> dict[str, Any] | None:
    live = getattr(args, "coordination_store", None)
    with (contextlib.nullcontext(live) if live else coordination.saved_store(_path(args))) as saved:
        return saved.state["slates"].get(args.slate, {}).get("cancellation") if saved else None


def _refuse_canceled(args: argparse.Namespace, slate: Slate) -> None:
    if _cancellation(args):
        _refuse_next(args, "refused", ["slate was aborted; its claim evidence cannot change"],
                     correction.recovery(slate)["command"])


def _read(args: argparse.Namespace) -> Slate:
    try:
        return ledger.read(_path(args), args.slate, workflow=_workflow(args, args.slate))
    except ledger.LedgerError as exc:
        _refuse(exc.problems)


def _write(args: argparse.Namespace, event: dict[str, Any], *, create: bool = False,
           build: Any = None) -> dict[str, Any]:
    """Append one event; a refusal ends with the slate's next step when the slate reads."""
    event = {"as": args.agent, **event} if "as" not in event else event

    def guarded(slate: Slate) -> dict[str, Any]:
        if slate.coordinated and not getattr(args, "coordination_authorized", False):
            if args.command in MAIN_MUTATIONS:
                _refuse(["this is a coordinated slate; omit --dir and --as, and name the slate ID"])
            _refuse(["submit active slate actions through the current coordination assignment"])
        if slate.coordinated:
            _refuse_canceled(args, slate)
        return build(slate) if build is not None else {}

    try:
        return ledger.append(_path(args), args.slate, event, create=create, build=guarded,
                             workflow=_workflow(args, args.slate))
    except ledger.LedgerError as exc:
        if create:
            _refuse(exc.problems)
        try:
            slate = ledger.read(_path(args), args.slate, workflow=_workflow(args, args.slate))
        except ledger.LedgerError:
            _refuse(exc.problems)
        _refuse_next(args, "refused", exc.problems,
                     getattr(args, "action_next", None) or _writer_next(args, slate))


def _written(args: argparse.Namespace, data: dict[str, Any], line: str) -> None:
    """Print a written event's result line and the slate's next step."""
    slate = _read(args)
    if data.get("claim") in slate.claims:
        data.update(decisions.result(slate, {"event": args.command, **data}))
    emit(args.output_mode, data, [line, *decisions.lines(data)],
         getattr(args, "action_next", None) or _writer_next(args, slate))


def _writer_next(args: argparse.Namespace, slate: Slate) -> str:
    actor = getattr(args, "agent", None)
    if actor is None or actor == slate.events[0]["as"]:
        return _next_step(args, slate)
    prefix = ("refresh your work: " if assignments.parallel(slate) and actor in assignments.workers(slate)
              else "report the result to main; refresh your work: ")
    return prefix + gear_command("cli", "coordination") + " poll"


# ---------------------------------------------------------------------------
# the next step, from the slate's phase


def _plan_text(slate: Slate) -> str:
    """The plan rows grouped by agent role and action, in plan order."""
    groups: dict[tuple[str, str], list[str]] = {}
    for row in itertools.chain.from_iterable(protocol.batch_plan(slate)):
        item = row["claim"] + (f" batch {row['batch']}" if row["batch"] is not None else "")
        groups.setdefault((row.get("agent", row["agent_role"]), row["action"]), []).append(item)
    return "; ".join(f"{role} {action} {', '.join(items)}"
                     for (role, action), items in groups.items())


def _next_step(args: argparse.Namespace, slate: Slate) -> str:
    """The next legal action on the slate, from `protocol.slate_phase`."""
    phase = protocol.slate_phase(slate)
    if slate.coordinated:
        store = args.coordination_store if _coordinated(args) else None
        with (contextlib.nullcontext(store) if store else coordination.saved_store(_path(args))) as saved:
            active = coordination.active_slate(saved) if saved else None
            if saved and saved.state["slates"].get(slate.slate_id, {}).get("cancellation"):
                return correction.recovery(slate)["command"]
        if phase == "cutoff" and saved and (active is None or active["id"] != slate.slate_id):
            return CATALOG.command(f"cutoff {shlex.quote(slate.slate_id)}")
        if phase == "done":
            return (f"{gear_command('converge', 'converge')} render" if active and active["id"] == slate.slate_id
                    else _step(args, "render"))
        if _coordinated(args):
            return coordination_cli.render("send", {}, coordination.Caller.from_environment(),
                                           gear_command("cli", "coordination"))[2] or ""
        return f"{gear_command('cli', 'coordination')} poll"
    if phase == "find":
        return _MISSING + _step(args, "coverage")
    if phase == "done":
        return _step(args, "render")
    step = (_step(args, "cutoff") if phase == "cutoff"
            else f"{phase}: {_plan_text(slate)}; plan: {_step(args, 'status')}")
    if phase == "gap-hunt":
        step = "give gap-hunter its gap hunt assignment on its executing host, including the completion action"
    return step


def rereview_step(slate: Slate) -> str:
    """The next review with its prior snapshot link; the CLI selects full or patch scope."""
    lenses = ",".join(lens for lens in slate.lenses if lens != CLAIM_LENS)
    command = f"{gear_command('converge', 'converge')} init --lenses {lenses}"
    if slate.snapshot is not None and slate.review_pass is not None:
        command += f" --snapshot --pass {slate.review_pass + 1} --since {slate.slate_id}"
    scope = "the full change" if (slate.review_pass or 1) < 2 else "only the patch"
    return f"re-review {scope} in a new slate with {command} and the original request and review inputs"


def _ids(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def _opt(event: dict[str, Any], **values: Any) -> dict[str, Any]:
    event.update({k: v for k, v in values.items() if v is not None})
    return event


def _open_summary(pending: list[tuple[Claim, str]]) -> str:
    """Keep the complete open set beside the next step when a host clips earlier lines."""
    if not pending:
        return ""
    return f"OPEN claims={len(pending)} ids=" + ",".join(claim.id for claim, _ in pending)


def _coverage_problems(slate: Slate) -> list[str]:
    problems = [f"lens {lens} has missing find angles: {', '.join(row.missing)}"
                for lens, row in render.coverage(slate).items() if row.missing]
    return problems
