"""Read, render, and gate Converge slates."""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from bootgear_cli import coordination, coordination_prose
from bootgear_cli.clikit import (
    emit,
    host,
)

from . import angles as angles_mod
from . import config as config_mod
from . import (
    correction,
    ledger,
    model,
    protocol,
    render,
    requirement_display,
    review_evidence,
    work,
)
from .cli_common import (
    _MISSING,
    CATALOG,
    EXIT_NO,
    _cancellation,
    _coverage_problems,
    _next_step,
    _open_summary,
    _path,
    _read,
    _refuse,
    _refuse_next,
    _step,
    _workflow,
)
from .cli_setup import _git, _git_error, _git_root, _ref, occupant_text
from .coordination_commands import finish_problems, uncovered_advisors
from .model import Slate
from .triage_report import report_problems

# ---------------------------------------------------------------------------
# read commands


def _claim_status(slate: Slate, claim: model.Claim, flags: dict[str, bool],
                  unverified: set[str]) -> dict[str, Any]:
    batch = (protocol.next_batch(slate, claim)
             if claim.live and claim.id not in unverified else None)
    rating = claim.state.rating
    stored = {row["claim"]: row["result"] for row in (slate.cutoff or {}).get("results", [])}
    result = {"result": stored[claim.id]} if claim.id in stored else {}
    return {
        "id": claim.id,
        "status": protocol.status(slate, claim, unverified),
        "cut": "yes" if flags.get(claim.id) else "no",
        "batch": batch,
        "batch_state": None if batch is None else protocol.batch_state(slate, claim, batch),
        "lens": claim.lens,
        "origin": claim.origin,
        "finder": claim.finder,
        "claim": claim.text,
        "loc": claim.loc,
        "trigger": claim.trigger,
        "evidence": claim.evidence,
        "tier": claim.tier,
        "escalated": claim.escalation is not None,
        "rating": ({f: rating.get(f) for f in (*model.CUT_FIELDS, *model.AFTER_FIELDS)}
                   if rating else None),
        "artifact_patch_eligible": protocol.artifact_patch_eligible(slate, claim),
        "fixed_remaining": slate.remaining_angles(claim),
        "fresh_eye": [angle for e in claim.state.attacks.get(protocol.FRESH_EYE, [])
                      for angle in protocol.check_angles(e)],
        "na_reasons": claim.na_reasons,
        **result,
        "fix_check": claim.fix_check["outcome"] if claim.fix_check else "none",
    }


def _claim_line(c: dict[str, Any]) -> str:
    rating = " ".join(f"{k}={v}" for k, v in (c["rating"] or {}).items() if v is not None)
    batch = f" batch={c['batch']} {c['batch_state']}" if c["batch"] is not None else ""
    checks = 0
    if c["batch_state"] == "open":
        checks = protocol.FRESH_EYE if c["batch"] == protocol.FRESH_EYE else len(c["fixed_remaining"])
    return f"{c['id']} status={c['status']} cut={c['cut']} {rating or 'unrated'}{batch} open_checks={checks}"


def _plan_lines(plan: list[list[dict[str, Any]]]) -> list[str]:
    lines = []
    for index, chunk in enumerate(plan, start=1):
        for row in chunk:
            line = f"PLAN {index} {row['claim']} {row['action']} {row['agent_role']}"
            if row["batch"] is not None:
                line += f" batch={row['batch']}"
            if row["angles"]:
                line += f" angles={','.join(row['angles'])}"
            lines.append(line)
    return lines


def _unresolved_choices(slate: Slate) -> list[dict[str, str]]:
    if not slate.cutoff_valid:
        return []
    return [{"claim": row.claim.id, "result": row.result, "choice": choice}
            for row in protocol.compute_cutoff(slate)
            if row.result in {"finding", "fix-now"}
            and (choice := (row.claim.state.rating or {}).get("choice"))]


def cmd_status(args: argparse.Namespace) -> None:
    slate = _read(args)
    cancellation = _cancellation(args)
    recovery = None
    if slate.coordinated and any(event["event"] in {"reply", "verdict"} for event in slate.events):
        recovery = correction.recovery(slate)
        if cancellation:
            recovery["before"] = "start a linked fresh review"
        recovery["before"] = "if a recorded reply or verdict was mistaken, " + recovery["before"]
    flags, unverified = protocol.cut_flags(slate), protocol.unverified_ids(slate)
    if args.claim is not None:
        if args.claim not in slate.claims:
            _refuse_next(args, "refused", [f"Unknown claim {args.claim}. Check the claim IDs in status."], _step(args, "status"))
        claim = _claim_status(slate, slate.claims[args.claim], flags, unverified)
        claim["events"] = [event for event in slate.events
                           if (event.get("id") if event["event"] == "file" else event.get("claim")) == args.claim]
        emit(args.output_mode, {"slate": slate.slate_id, "claims": [claim]}, coordination_prose.fields(claim),
             _step(args, "status"))
        return
    claims = [_claim_status(slate, c, flags, unverified) for c in slate.claims.values()]
    detail = _step(args, "status", "--claim", claims[0]["id"]) if claims else None
    cutoff = "current" if slate.cutoff_valid else ("stale" if slate.cutoff else "none")
    agents = slate.agent_ids()
    phase = "aborted" if cancellation else protocol.slate_phase(slate)
    plan = None if slate.coordinated else protocol.batch_plan(slate)
    step = _next_step(args, slate)
    ready = []
    advisor_gaps = {}
    finish_ready = False
    if (store := getattr(args, "coordination_store", None)) is not None and not cancellation:
        active = coordination.active_slate(store)
        current = active if active and active["id"] == args.slate else {}
        finish_ready = bool(current) and not finish_problems(store, current, slate)
        advisor_gaps = store.state["slates"][args.slate].get("advisor_gaps", {})
        for seat, role in current.get("roster", {}).items():
            record = store.state["seats"][seat]
            occupant = record["occupant"]
            role_host = occupant["host"] if occupant else (host() or "claude")
            if work.package(slate, seat, role_host, requested=role)["actions"]:
                member = {"seat": seat, "role": role, "joined": occupant is not None,
                          "occupant": occupant, "mechanism": record.get("mechanism", slate.mechanism(role))}
                if member["mechanism"] == "advisor" and record["invitation"]:
                    invitation = f"{store.path.name}/{record['invitation']}"
                    member["invitation"] = invitation
                    if launch := coordination.advisor_launch(store, seat):
                        member["launch"] = launch["launch"]
                ready.append(member)
    if args.output_mode == "json" or args.full:
        data: dict[str, Any] = {
            "slate": slate.slate_id, "mode": slate.mode, "lenses": slate.lenses, "refuters": slate.init_refuters,
            "difficulty_basis": slate.config["cutoff"]["difficulty_basis"],
            "cutoff": cutoff, "agents": agents, "agent_cap": slate.agent_cap,
            "task_config": slate.task_config,
            "gap_hunt_done": slate.gap_hunt_done,
            "phase": phase,
            **({"plan": plan} if plan is not None else {}),
            "claims": claims, "next": step,
            **({"decision_recovery": recovery} if recovery else {}),
            **({"cancellation": cancellation} if cancellation else {})}
        data.update(ready=ready, finish_ready=finish_ready, advisor_gaps=advisor_gaps)
        if slate.request:
            coverage = review_evidence.report(slate)
            data["requirements"] = requirement_display.compact(coverage) if args.full else review_evidence.summary(coverage)
        if args.full:
            data.update(adhoc_angles=protocol.adhoc_angles(slate), parallelism=slate.parallelism,
                        steps=slate.config["steps"], caps=slate.config["caps"], seats=slate.seats)
            if "review_context" in slate.events[0]:
                data["review_context"] = slate.events[0]["review_context"]
        else:
            if recovery:
                recovery.pop("inputs")
            compact = {"id", "status", "cut", "rating", "batch", "batch_state", "fixed_remaining", "result"}
            data["claims"] = [{key: value for key, value in row.items()
                               if key in compact and (value is not None or key == "rating")
                               and (key != "fixed_remaining" or row["batch"] is not None)} for row in claims]
            if detail:
                data["detail"] = detail
        if slate.review_scope:
            data["review_scope"] = slate.review_scope
            data["diff"] = model.delta_command(slate)
        full_lines = coordination_prose.fields({k: v for k, v in data.items() if k != "next"}) if args.output_mode == "prose" else []
        emit(args.output_mode, data, full_lines, step)
        return
    advisor = ",".join(seat for seat in slate.seats if slate.mechanism(seat) == "advisor")
    mode = f"mode={slate.mode} " if slate.mode != "finding" else ""
    lines = [(f"SLATE {slate.slate_id} {mode}lenses={','.join(slate.lenses) or '-'} "
              f"phase={phase} cutoff={cutoff} claims={len(claims)} "
              f"difficulty_basis={slate.config['cutoff']['difficulty_basis']} "
              f"agents={len(agents)}/{slate.agent_cap} advisor={advisor or '-'}"),
             *map(_claim_line, claims), *_plan_lines(plan or [])]
    if slate.request:
        lines.extend(requirement_display.lines(requirement_display.compact(review_evidence.report(slate)), short=True))
    lines.append(f"gap_hunt_done: {str(slate.gap_hunt_done).lower()}")
    if detail:
        lines.append("Claim details: " + detail)
    if slate.task_config is not None:
        lines[0] += f" task_config={slate.task_config}"
    if not ready and not plan:
        lines.append("READY none")
    lines.append(f"finish_ready: {str(finish_ready).lower()}")
    if cancellation:
        lines.extend([f"ABORTED {args.slate} coverage=incomplete", f"reason: {cancellation['reason']}"])
    for seat in ready:
        lines.append(f"READY {seat['seat']} joined={str(seat['joined']).lower()} "
                     f"occupant={occupant_text(seat['occupant'])}")
        if invitation := seat.get("invitation"):
            lines.append(f"INVITATION {seat['seat']} {invitation}")
        if launch := seat.get("launch"):
            lines.append(f"LAUNCH {seat['seat']} {launch}")
    if recovery:
        lines.extend(["DECISION RECOVERY: " + recovery["before"], "CORRECTION: " + recovery["command"]])
    lines.extend(f"ADVISOR GAP {seat} {message}" for seat, message in advisor_gaps.items())
    emit(args.output_mode, {}, lines, step)


def cmd_converged(args: argparse.Namespace) -> None:
    slate = _read(args)
    phase = protocol.slate_phase(slate)
    flags = protocol.cut_flags(slate)
    open_ids = {claim.id: claim_phase for claim, claim_phase in slate.open_claims()}
    pending, disputed = [], []
    for claim in slate.claims.values():
        if claim.id in open_ids:
            pending.append(f"{claim.id} open in {open_ids[claim.id]}")
        elif (claim.live and claim.state.status == "disputed" and not flags[claim.id]):
            disputed.append(claim.id)
            pending.append(f"{claim.id} disputed cut=no")
    done = protocol.converged(slate)
    data = {"converged": done, "phase": phase, "pending": pending}
    if done:
        emit(args.output_mode, data, "CONVERGED", "end the slate with outcome converged")
        return
    if phase == "done":
        what = "findings" if slate.mode == "finding" else "claims"
        step = f"end the slate with outcome unconverged; disputed {what}: " + ", ".join(disputed)
    else:
        step = _next_step(args, slate)
    emit(args.output_mode, data, [f"OPEN phase={phase} claims={len(pending)}", *pending], step)
    sys.exit(EXIT_NO)


def cmd_coverage(args: argparse.Namespace) -> None:
    slate = _read(args)
    coverage = render.coverage(slate)
    lines = []
    for lens, row in coverage.items():
        lines.append(f"LENS {lens} ran={','.join(row.ran) or '-'} na={','.join(row.na) or '-'} "
                     f"missing={','.join(row.missing) or '-'}")
        lines.extend(f"NA {lens} {angle_id} {reason}" for angle_id, reason in row.na.items())
    if any(row.missing for row in coverage.values()):
        step = _MISSING + _step(args, "coverage")
    else:
        step = _step(args, "status")
    data: dict[str, Any] = {"lenses": {lens: {"ran": row.ran, "na": row.na, "missing": row.missing}
                                     for lens, row in coverage.items()}}
    emit(args.output_mode, data, lines, step)


def _base_slate(args: argparse.Namespace) -> Slate | None:
    """The `--base-slate` slate, or None when the option is not given."""
    if args.base_slate is None:
        return None
    try:
        return ledger.read(ledger.slate_path(args.dir, args.base_slate), args.base_slate,
                           workflow=_workflow(args, args.base_slate))
    except ledger.LedgerError as exc:
        _refuse(exc.problems)


def _triage_report(args: argparse.Namespace) -> tuple[str | None, list[str]]:
    """The --report text for `--kind triage`, or every --kind/--report problem."""
    problems = []
    if args.base_slate is not None and args.kind is None:
        problems.append("--base-slate needs --kind triage")
    if args.kind is not None and args.report is None:
        problems.append("--kind triage needs --report <absolute file>")
    if args.report is None:
        return None, problems
    if args.kind is None:
        problems.append("--report needs --kind triage")
    if not args.report.is_absolute():
        problems.append(f"--report needs an absolute path; got {str(args.report)!r}")
    elif not args.report.is_file():
        problems.append(f"--report {args.report} is not a file")
    if problems:
        return None, problems
    try:
        return args.report.read_text(), []
    except (OSError, UnicodeError) as exc:
        return None, [f"--report {args.report} is unreadable: {exc}"]


def cmd_gate(args: argparse.Namespace) -> None:
    if not args.dir.is_absolute():
        _refuse([f"gate needs an absolute --dir; got {str(args.dir)!r}"])
    report, usage = _triage_report(args)
    if usage:
        _refuse(usage, code=EXIT_NO)
    base = _base_slate(args)
    path = _path(args)
    if not path.is_file():
        _refuse([f"no slate {args.slate!r} in {args.dir} (expected {path})"])
    live = getattr(args, "coordination_store", None)
    with (nullcontext(live) if live else coordination.saved_store(path)) as saved:
        args.coordination_store = saved
        slate = _read(args)
        override = saved.state["slates"].get(args.slate, {}).get("requirement_override") if saved else None
        problems = [*_coverage_problems(slate), *(review_evidence.problems(slate) if not override else [])]
        cancellation = saved.state["slates"].get(args.slate, {}).get("cancellation") if saved else None
        if cancellation:
            problems.append("slate was aborted; review coverage is incomplete")
        if (saved and (record := saved.state["slates"].get(args.slate))
                and record.get("advisor_required") and (missing := uncovered_advisors(saved, record))):
            problems.append(f"this task requires an external advisor on: {', '.join(missing)}")
    pending = slate.open_claims()
    for claim, phase in pending:
        problems.append(f"{claim.id} is open in {phase}")
    if not slate.cutoff_valid and not cancellation:
        problems.append(f"no current cutoff (run `{CATALOG.display_prog()} cutoff` after the last state change)")
    step = _next_step(args, slate) if problems else None
    if report is not None:
        problems.extend(report_problems(slate, report, base))
    cutoff_seq = slate.cutoff["seq"] if slate.cutoff else None
    data = {"slate": args.slate, "ok": not problems, "problems": problems, "cutoff_seq": cutoff_seq}
    if override:
        data["override"] = override
    if problems:
        if step is None:
            step = ("revise the report and return to triage" if report is not None
                    else "no revision is possible after this gate; end the run as failed")
        lines = [f"GATE fail {args.slate}", *problems]
        if pending:
            lines.append(_open_summary(pending))
        emit(args.output_mode, data, lines, step)
        sys.exit(EXIT_NO)
    shown = "-" if cutoff_seq is None else cutoff_seq
    emit(args.output_mode, data, [*([f"OVERRIDE requirement coverage; reason={override['reason']}"] if override else []),
                                 f"GATE ok {args.slate} cutoff_seq={shown}"],
         _step(args, "converged"))


def cmd_render(args: argparse.Namespace) -> None:
    slate = _read(args)
    full = args.full or args.output_mode == "json"
    markdown = render.render(slate, full=full)
    coverage = requirement_display.compact(review_evidence.report(slate)) if slate.request else None
    if coverage and not full:
        markdown += "\n".join(requirement_display.lines(coverage, short=True)) + "\n"
    elif coverage:
        markdown += "\n\n## Original requirements\n\n" + "\n\n".join(requirement_display.lines(coverage)) + "\n"
    cancellation = _cancellation(args)
    if cancellation:
        markdown = (f"ABORTED {args.slate}\n\nreason: {cancellation['reason']}\n\n"
                    "coverage: incomplete\n\n"
                    + "bypassed: " + ", ".join(cancellation["bypassed"]) + "\n\n" + markdown)
    if args.output_mode == "json":
        fix_now = [{"claim": row.claim.id, "patch": (row.claim.state.rating or {})["patch"]}
                   for row in protocol.compute_cutoff(slate) if row.result == "fix-now"]
        emit(args.output_mode, {"slate": args.slate, "markdown": markdown,
                                "choices": _unresolved_choices(slate),
                                "claims": render.claim_inputs(slate),
                                "difficulty_basis": slate.config["cutoff"]["difficulty_basis"],
                                "fix_now": fix_now,
                                **({"requirements": coverage} if coverage else {}),
                                **({"cancellation": cancellation} if cancellation else {})}, [])
        return
    if not full:
        markdown += "Full report: " + _step(args, "render", "--full") + "\n"
    sys.stdout.write(markdown)


def cmd_prune(args: argparse.Namespace) -> None:
    problems = [f"slate id must match {model.ID_RE.pattern}: {slate!r}"
                for slate in args.slates if not model.ID_RE.match(slate)]
    root, reason = _git_root(args.project_root)
    if reason:
        problems.append(reason)
    if problems:
        _refuse(problems)
    assert root is not None
    pruned, missing, failed, lines = [], [], [], []
    for slate in dict.fromkeys(args.slates):
        ref = _ref(slate)
        if _git(root, "show-ref", "--verify", "--quiet", ref).returncode != 0:
            missing.append(slate)
            lines.append(f"WARN no ref {ref}")
            continue
        out = _git(root, "update-ref", "-d", ref)
        if out.returncode != 0:
            failed.append(_git_error(f"git update-ref -d {ref}", out))
            continue
        pruned.append(slate)
        lines.append(f"PRUNED {ref}")
    if failed:
        _refuse([*failed, *lines])
    emit(args.output_mode, {"pruned": pruned, "missing": missing}, lines)


def cmd_angles(args: argparse.Namespace) -> None:
    warnings: list[str] = []
    try:
        resolved = config_mod.resolve(args.project_root, args.config)
        rows = angles_mod.resolve(args.angles, resolved["effective"], Path(resolved["project_root"]),
                                  warnings=warnings)
    except (config_mod.ConfigError, angles_mod.AngleError) as exc:
        _refuse(exc.problems)
    basis = resolved["effective"]["cutoff"]["difficulty_basis"]
    if basis == "implementation":
        rows = [{**row, "asks": "Cite concrete production remedy paths, scope, affected callers, "
                 "migration needs, and testing work. Rate that remedy independently of document patch size.",
                 "values": {
                     "redesign": "the production remedy needs a choice between reasonable designs",
                     "cross-cutting": "otherwise, production paths, callers, migration or testing cross the local limits",
                     "trivial": "otherwise, the production remedy fits one non-test file and at most three changed lines",
                     "local": "otherwise, the production remedy fits one non-test file, ten changed lines and one test file"}}
                if row["id"] == "files-touched" else row for row in rows]
    rows = [row for row in rows if not args.tag or row["tag"] == args.tag]
    if args.tag == "find" and not rows:
        _refuse_next(
            args,
            "no find angles found",
            ["no find angles were resolved from --angles or angles.files"],
            "add a find angle with --angles <file> or configure angles.files, then "
            f"rerun `{CATALOG.display_prog()} angles --tag find`",
        )
    lines = []
    for row in rows:
        extra = "".join(f" {k}={row[k]}" for k in ("field", "lens") if k in row)
        lines.append(f"{row['tag']} {row['id']}{extra} — tell: {row['tell']} — asks: {row['asks']}")
        lines.extend(f"  {value}: {test}" for value, test in row.get("values", {}).items())
    data: dict[str, Any] = {"angles": rows, "difficulty_basis": basis}
    if warnings:
        data["warnings"] = warnings
        lines.extend(f"WARN {warning}" for warning in warnings)
    emit(args.output_mode, data, lines)


def cmd_config(args: argparse.Namespace) -> None:
    try:
        resolved = config_mod.resolve(args.project_root, args.config)
    except config_mod.ConfigError as exc:
        _refuse(exc.problems, "invalid configuration")
    if args.action == "validate":
        emit(args.output_mode, {"valid": True, "sources": resolved["sources"]},
             [*(f"SOURCE {source['layer']} {'present' if source['present'] else 'missing'} "
                f"{source['path']}" for source in resolved["sources"]), "CONFIG valid"])
        return
    emit(args.output_mode, resolved, json.dumps(resolved, indent=2))
