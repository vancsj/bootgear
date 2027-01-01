"""Write validated actions to Converge slates."""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from typing import Any

from bootgear_cli import clikit, coordination, coordination_prose
from bootgear_cli.clikit import (
    caller_path,
    emit,
    gear_command,
)

from . import act_batch, ledger, model, protocol, render, requirement_display
from .cli_common import (
    _coordinated,
    _coverage_problems,
    _ids,
    _next_step,
    _open_summary,
    _opt,
    _path,
    _read,
    _refuse,
    _refuse_canceled,
    _refuse_next,
    _step,
    _workflow,
    _write,
    _written,
    rereview_step,
)
from .model import Slate

DEFAULT_WORK_WAIT = 300


def cmd_file(args: argparse.Namespace) -> None:
    event = _opt({"event": "file", "loc": args.loc, "claim": args.claim,
                  "trigger": args.trigger, "evidence": args.evidence, "tier": args.tier,
                  "origin": args.origin},
                 lens=args.lens, angle=args.angle, rule=args.rule,
                 depends=_ids(args.depends) if args.depends else None)
    written = _write(args, event, build=lambda s: {"id": model.claim_id(len(s.claims) + 1)})
    _written(args, {"id": written["id"]}, f"FILED {written['id']}")


def cmd_escalate(args: argparse.Namespace) -> None:
    event = _opt({"event": "escalate", "claim": args.claim},
                 wider=args.wider, evidence=args.evidence)
    written = _write(args, event)
    wider = "yes" if "wider" in written else "no"
    _written(args, {"seq": written["seq"], "claim": args.claim, "wider": wider == "yes"},
             f"ESCALATE seq={written['seq']} {args.claim} wider={wider}")


def cmd_gap_hunt_done(args: argparse.Namespace) -> None:
    written = _write(args, {"event": "gap-hunt-done"})
    _written(args, {"seq": written["seq"]}, f"GAP HUNT DONE seq={written['seq']}")


def cmd_find_run(args: argparse.Namespace) -> None:
    result: Any = "none" if args.result.strip() == "none" else _ids(args.result)
    written = _write(args, {"event": "find-run", "lens": args.lens, "angle": args.angle,
                            "tell": args.tell, "searches": args.searches,
                            "positive_control": args.positive_control, "result": result})
    _written(args, {"seq": written["seq"], "lens": args.lens, "angle": args.angle},
             f"FIND-RUN seq={written['seq']} lens={args.lens} angle={args.angle}")


def cmd_angle_na(args: argparse.Namespace) -> None:
    event = _opt({"event": "angle-na", "phase": args.phase, "angle": args.angle,
                  "reason": args.reason}, lens=args.lens, claim=args.claim)
    written = _write(args, event)
    _written(args, {"seq": written["seq"], "phase": args.phase, "angle": args.angle},
             f"ANGLE-NA seq={written['seq']} phase={args.phase} angle={args.angle}")


def cmd_rebut(args: argparse.Namespace) -> None:
    written = _write(args, {"event": "rebut", "claim": args.claim, "when": args.when,
                            "evidence": args.evidence,
                            "evidence_sha256": ledger.evidence_hash(args.evidence)})
    _written(args, {"seq": written["seq"], "claim": args.claim, "when": args.when},
             f"REBUT seq={written['seq']} {args.claim} when={args.when}")


def cmd_review_check(args: argparse.Namespace) -> None:
    from . import review_evidence, role_inputs

    identity = () if _coordinated(args) else ("--as", shlex.quote(args.agent or ""))
    if args.show:
        if not _coordinated(args) and not args.agent:
            _refuse(["a standalone requirement read needs --as <agent>"])
        slate = _read(args)
        if slate.coordinated and not _coordinated(args):
            _refuse(["read coordinated requirements through your current seat; omit --dir and --as"])
        actor = None if args.agent == slate.events[0]["as"] else args.agent
        coverage = requirement_display.compact(review_evidence.report(slate, actor))
        try:
            if _coordinated(args) and actor is not None:
                role_inputs.validate_request(slate)
        except ledger.LedgerError as error:
            _refuse(error.problems)
        if actor is not None and slate.coordinated:
            coverage.pop("request", None)
        source = next((event["seq"] for event in reversed(slate.events)
                       if "requirements" in event or event["event"] == "reply" and event.get("stance") == "withdraw"), 1)
        command = _step(args, "review-check", *identity, "--show")
        step = "resume assigned work"
        if args.output_mode == "prose":
            header = f"source_seq={source}"
            lines = [*([f"REQUEST: {slate.request}"] if actor is None or not slate.coordinated else []),
                     *requirement_display.lines(coverage)]
            chunk, step = coordination_prose.page(list(coordination_prose.paragraphs(lines)), args.offset or 0,
                                                  command, step, coordination_prose.size([header]))
            emit(args.output_mode, chunk, [header, chunk["text"]], step)
        elif args.offset is not None:
            from bootgear_cli.coordination_delivery import page

            chunk = page(json.dumps(coverage, ensure_ascii=False, separators=(",", ":")), args.offset)
            chunk["source_seq"] = source
            if chunk["next_offset"] is not None:
                step = f"{command} --offset {chunk['next_offset']} --json"
            emit(args.output_mode, chunk, [], step)
        else:
            emit(args.output_mode, {"requirements": coverage}, [],
                 "if truncated, repeat with --offset 0 --json. Otherwise resume assigned work.")
        return
    if args.offset is not None:
        _refuse(["--offset requires --show"])
    try:
        data = json.loads(sys.stdin.read() if args.input == "-" else caller_path(args.input).read_text())
    except (OSError, UnicodeError, ValueError) as error:
        _refuse([f"cannot read review evidence: {error}"])
    if not isinstance(data, dict):
        _refuse(["review evidence must be one JSON object"])
    if extra := sorted(set(data) - {"requirements", "repairs"}):
        _refuse([f"review-check input cannot set {name}" for name in extra])
    def check_source(slate: Slate) -> dict:
        role_inputs.validate_request(slate)
        requirements = data.get("requirements")
        audit = requirements.get("comparison") if isinstance(requirements, dict) else None
        if isinstance(audit, dict) and audit.get("inventory") != review_evidence.report(slate)["inventory"]:
            raise ledger.LedgerError(["comparison needs the inventory ID from review-check --show; read it again before retrying"])
        return {}

    _write(args, {**data, "event": "review-check"}, build=check_source)
    coverage = review_evidence.summary(review_evidence.report(_read(args), args.agent))
    coverage["read"] = _step(args, "review-check", *identity, "--show")
    emit(args.output_mode, {"requirements": coverage},
         requirement_display.lines(coverage),
         "report the evidence to main and resume assigned work")


def cmd_cut(args: argparse.Namespace) -> None:
    evidence: dict[str, str] = {}
    problems = []
    for item in args.evidence:
        key, sep, text = item.partition("=")
        if not sep:
            problems.append(f"--evidence must be ANGLE=TEXT; got {item!r}")
        elif key in evidence:
            problems.append(f"--evidence given twice for {key!r}")
        else:
            evidence[key] = text
    if problems:
        _refuse(problems)
    event = _opt({"event": "cut", "claim": args.claim, "when": args.when, "round": args.round,
                  "impact": args.impact, "size": args.size, "reach": args.reach,
                  "evidence": evidence},
                 rate=args.rate, difficulty=args.difficulty, patch=args.patch,
                 callers=args.callers, migration=args.migration, choice=args.choice, exact=args.exact)
    written = _write(args, event)
    _written(args,
             {"seq": written["seq"], "claim": args.claim, "when": args.when, "round": args.round},
             f"CUT seq={written['seq']} {args.claim} when={args.when} round={args.round}")


def cmd_accept(args: argparse.Namespace) -> None:
    written = _write(args, {"event": "accept", "claim": args.claim, "when": args.when,
                            "round": args.round})
    _written(args,
             {"seq": written["seq"], "claim": args.claim, "when": args.when, "round": args.round},
             f"ACCEPT seq={written['seq']} {args.claim} when={args.when} round={args.round}")


def _batch_arg(value: str) -> int | str:
    """`--batch`: a table batch number, or `fresh-eye`."""
    return int(value) if value.isdigit() else value


def cmd_attack(args: argparse.Namespace) -> None:
    event = {"event": "attack", "claim": args.claim, "batch": args.batch, "angle": args.angle,
             "tell": args.tell, "evidence": args.evidence,
             "searches": args.searches, "positive_control": args.positive_control}
    if args.last:
        event["last"] = True
    written = _write(args, event)
    _written(args, {"seq": written["seq"], "claim": args.claim, "batch": args.batch,
                    "angle": args.angle, "outcome": "refuted"},
             f"ATTACK seq={written['seq']} {args.claim} batch={args.batch} angle={args.angle} "
             "outcome=refuted")


def cmd_action(args: argparse.Namespace) -> None:
    if args.command == "act":
        from .coordination_commands import cmd_act, refuse_active_action

        message = ["omit the slate, --dir, and --as. Use the action and assignment_id from poll"]
        if args.slate is None:
            if args.dir is not None or args.agent is not None:
                refuse_active_action(args, "refused", message)
            cmd_act(args)
            return
        try:
            store = coordination.observe(coordination.Caller.from_environment())
        except (clikit.Refusal, OSError, ValueError):
            store = None
        active = coordination.active_slate(store) if store is not None else None
        if active and args.slate == active["id"]:
            refuse_active_action(args, "refused", message)
        args.dir = args.dir or ledger.DEFAULT_DIR.expanduser()
        if args.agent is None:
            _refuse(["explicit slate action requires --as"])
    stale_step = f"refresh your work: {gear_command('cli', 'coordination')} poll"
    try:
        text = sys.stdin.read() if args.input == "-" else caller_path(args.input).read_text()
        value = json.loads(text)
    except (OSError, json.JSONDecodeError) as exc:
        _refuse_next(args, "invalid action", [str(exc)], stale_step)
    batch, problems = act_batch.parse(value, coordinated=False, command=args.command)
    act_step = f"{gear_command('converge', 'converge')} {args.command} {args.slate} --dir {args.dir} --as {args.agent} --input <batch.json>"

    def guard(slate: Slate) -> None:
        if slate.coordinated and not getattr(args, "coordination_authorized", False):
            _refuse(["submit active slate actions through the current coordination assignment"])
        if slate.coordinated:
            _refuse_canceled(args, slate)

    try:
        if batch is None:
            raise act_batch.BatchRefused(problems)
        applied = act_batch.execute(_path(args), args.slate, batch, actor=args.agent,
                                    workflow=_workflow(args, args.slate), problems=problems, guard=guard)
    except act_batch.BatchRefused as refusal:
        act_batch.refuse(args, refusal, act_step=act_step, stale_step=_step(args, "status"), recorded_step=stale_step)
    except ledger.LedgerError as exc:
        _refuse_next(args, "refused", exc.problems, stale_step)
    data, lines = act_batch.report(applied)
    emit(args.output_mode, data, lines, stale_step)


def cmd_reply(args: argparse.Namespace) -> None:
    event: dict[str, Any] = {"event": "reply", "claim": args.claim, "batch": args.batch,
                             "stance": args.stance}
    if args.evidence is not None:
        event.update(evidence=args.evidence, evidence_sha256=ledger.evidence_hash(args.evidence))
    written = _write(args, _opt(event, text=args.text))
    _written(args, {"seq": written["seq"], "claim": args.claim, "batch": args.batch,
                    "stance": args.stance},
             f"REPLY seq={written['seq']} {args.claim} batch={args.batch} stance={args.stance}")


def cmd_verdict(args: argparse.Namespace) -> None:
    event = _opt({"event": "verdict", "claim": args.claim, "batch": args.batch,
                  "verdict": args.verdict}, evidence=args.evidence)
    written = _write(args, event)
    _written(args, {"seq": written["seq"], "claim": args.claim, "batch": args.batch,
                    "verdict": args.verdict},
             f"VERDICT seq={written['seq']} {args.claim} batch={args.batch} "
             f"verdict={args.verdict}")


def cmd_cutoff(args: argparse.Namespace) -> None:
    slate = _read(args)
    _refuse_canceled(args, slate)
    problems = _coverage_problems(slate)
    pending = slate.open_claims()
    problems.extend(f"{claim.id} is open in {phase}" for claim, phase in pending)
    if problems:
        _refuse_next(args, "refused", problems, _next_step(args, slate), summary=_open_summary(pending))
    if not slate.cutoff_valid:
        def build(current: Slate) -> dict[str, Any]:
            return {"results": protocol.cutoff_results(protocol.compute_cutoff(current))}
        _write(args, {"event": "cutoff", "as": model.CONVERGE_AGENT}, build=build)
        slate = _read(args)
    assert slate.cutoff is not None
    if _coordinated(args):
        args.coordination_store.state["slates"][args.slate].pop("cutoff_pending", None)
    rows = protocol.compute_cutoff(slate)
    counts = render.counts(rows, slate.mode)
    emit(args.output_mode,
         {"seq": slate.cutoff["seq"], "rows": protocol.cutoff_results(rows)},
         [f"CUTOFF seq={slate.cutoff['seq']} {counts}",
          *(f"{row.claim.id} {row.result} status={row.status} cut={row.cut} rank={row.rank} "
            f"reason={row.reason}" for row in rows)],
         _step(args, "render"))


def _fix_baseline(slate: Slate) -> dict[str, Any] | None:
    """The last `cutoff` event written before the slate's first `fix-check`, else its latest."""
    baseline = None
    for event in slate.events:
        if event["event"] == "fix-check":
            break
        if event["event"] == "cutoff":
            baseline = event
    return baseline


def _review_problems(args: argparse.Namespace, slate: Slate) -> tuple[list[str], bool]:
    """Every failed check of `--review-slate`, and whether it holds findings: it reads from
    the same --dir, has a current cutoff no older than this slate's last cutoff before its
    first fix-check, and reports no claim with `cut: no` that is not killed or an assertion result."""
    name = args.review_slate
    try:
        path = ledger.slate_path(args.dir, name)
    except ledger.LedgerError as exc:
        return [f"--review-slate: {p}" for p in exc.problems], False
    if not path.is_file():
        return [f"--review-slate: no slate {name!r} in {args.dir}"], False
    try:
        review = ledger.read(path, name, workflow=_workflow(args, name))
    except ledger.LedgerError as exc:
        return [f"--review-slate: slate {name!r} is unreadable: " + "; ".join(exc.problems)], False
    if not review.cutoff_valid or review.cutoff is None:
        cutoff = _step(args, "cutoff", slate=name)
        return [f"--review-slate: slate {name!r} has no current cutoff; run {cutoff}"], False
    problems = []
    baseline = _fix_baseline(slate)
    if baseline is not None and review.cutoff["ts"] < baseline["ts"]:
        problems.append(f"--review-slate: slate {name!r}'s cutoff ({review.cutoff['ts']}) is older "
                        f"than {args.slate}'s cutoff seq={baseline['seq']} ({baseline['ts']}), "
                        f"its last before the first fix-check; re-review the patch")
    from . import review_evidence

    found = [row["claim"] for row in review.cutoff["results"]
             if row["cut"] == "no" and row["result"] not in ("killed", *model.ASSERTION_RESULTS)
             and not review_evidence.unrelated(review, args.slate, args.claim, row["claim"])]
    if found:
        problems.append(f"--review-slate: slate {name!r} holds findings ({', '.join(found)}); "
                        f"the patch fails check 7")
    unknown = any(not any(event["event"] == "review-check" and any(
        row["source"] == args.slate and row["claim"] == args.claim
        and row["findings"].get(cid, {}).get("relation") == "related" for row in event.get("repairs", []))
        for event in review.events) for cid in found)
    args.relation_check = bool(found) and review.review_scope == "full" and unknown
    return problems, bool(found) and (review.review_scope != "full" or not unknown)


def cmd_fix_check(args: argparse.Namespace) -> None:
    _refuse_canceled(args, _read(args))
    if args.outcome == "pass" and args.review_slate is None and _coordinated(args):
        args.action_next = (f"{rereview_step(_read(args))}. If the patch-only slate is already "
                            "finished, rerun fix-check with --review-slate <that slate>")
    if args.outcome == "pass" and args.review_slate is not None and args.review_slate != args.slate:
        slate = _read(args)
        problems, found = _review_problems(args, slate)
        if problems:
            fail = _step(args, "fix-check", f"--as {args.agent} --claim {args.claim} "
                         '--outcome fail --evidence "<the findings>"')
            cutoff = _step(args, "cutoff", slate=args.review_slate)
            step = (f"ask an independent finder to record repair relations on {args.review_slate} with review-check --input <evidence.json>; "
                    f"then run {cutoff} and retry fix-check; keep unrelated findings open" if getattr(args, "relation_check", False)
                    else f"record --outcome fail and revert the patch: {fail}" if found
                    else f"re-review the patch, run {cutoff}, then retry fix-check")
            _refuse_next(args, "refused", problems, step)
    written = _write(args, _opt({"event": "fix-check", "claim": args.claim,
                                 "outcome": args.outcome, "evidence": args.evidence},
                                review_slate=args.review_slate))
    if _coordinated(args):
        args.coordination_store.state["slates"][args.slate]["cutoff_pending"] = True
    _written(args, {"seq": written["seq"], "claim": args.claim, "outcome": args.outcome},
             f"FIX-CHECK seq={written['seq']} {args.claim} outcome={args.outcome}")
