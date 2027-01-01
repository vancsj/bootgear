"""Create slates and manage their Git snapshots."""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml
from bootgear_cli import coordination, coordination_delivery
from bootgear_cli.clikit import argv_template, emit, gear_command

from . import angles as angles_mod
from . import (
    assignments,
    correction,
    finder_routing,
    ledger,
    model,
    native_profiles,
    review_evidence,
    role_inputs,
    seats,
)
from . import config as config_mod
from .cli_common import (
    CATALOG,
    _ids,
    _next_step,
    _path,
    _read,
    _refuse,
    _refuse_next,
    _workflow,
    _write,
)
from .model import Slate

# ---------------------------------------------------------------------------
# git snapshots


def _ref(slate_id: str) -> str:
    return f"refs/converge/{slate_id}"


def _git(root: Path, *argv: str, env: dict[str, str] | None = None
         ) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *argv], capture_output=True, text=True,
                          env=env, check=False)


def _git_error(what: str, out: subprocess.CompletedProcess[str]) -> str:
    return f"{what} failed (exit {out.returncode}): {out.stderr.strip() or out.stdout.strip()}"


def _git_root(project_root: Path) -> tuple[Path | None, str | None]:
    """The work-tree top level of `project_root`, or the reason it is not a git repo."""
    try:
        out = _git(project_root, "rev-parse", "--show-toplevel")
    except OSError as exc:
        return None, f"git is not runnable: {exc}"
    if out.returncode != 0:
        return None, (f"--project-root {project_root} is not a git work tree: "
                      f"{out.stderr.strip()}")
    return Path(out.stdout.strip()), None


def _snapshot_commit(root: Path, slate_id: str) -> str:
    """Commit the work tree, untracked files included, through a temp index."""
    head = _git(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    has_head = head.returncode == 0
    with tempfile.TemporaryDirectory(prefix="converge-index-") as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        steps = [("read-tree", "HEAD")] if has_head else []
        for step in [*steps, ("add", "-A")]:
            out = _git(root, *step, env=env)
            if out.returncode != 0:
                _refuse([_git_error(f"snapshot: git {' '.join(step)}", out)])
        tree = _git(root, "write-tree", env=env)
        if tree.returncode != 0:
            _refuse([_git_error("snapshot: git write-tree", tree)])
        parent = ["-p", "HEAD"] if has_head else []
        commit = _git(root, "-c", "user.name=converge", "-c", "user.email=converge@localhost",
                      "commit-tree", tree.stdout.strip(), *parent,
                      "-m", f"converge snapshot {slate_id}", env=env)
        if commit.returncode != 0:
            _refuse([_git_error("snapshot: git commit-tree", commit)])
    return commit.stdout.strip()


def _since_problems(args: argparse.Namespace, root: Path | None
                    ) -> tuple[dict[str, str] | None, list[str]]:
    """The previous slate's {slate, snapshot}, or every failed --since check."""
    try:
        prev_path = ledger.slate_path(args.dir, args.since)
    except ledger.LedgerError as exc:
        return None, [f"--since: {p}" for p in exc.problems]
    if not prev_path.is_file():
        return None, [f"--since: prev exists: no slate {args.since!r} in {args.dir}"]
    try:
        prev = ledger.read(prev_path, args.since, workflow=_workflow(args, args.since))
    except ledger.OlderSlate:
        raise
    except ledger.LedgerError as exc:
        return None, [f"--since: prev exists: slate {args.since!r} is unreadable: "
                      + "; ".join(exc.problems)]
    problems = []
    if prev.snapshot is None:
        problems.append(f"--since: prev has a snapshot sha: {args.since!r} was not started "
                        f"with --snapshot")
    elif root is not None:
        out = _git(root, "cat-file", "-e", f"{prev.snapshot}^{{commit}}")
        if out.returncode != 0:
            problems.append(f"--since: git cat-file -e {prev.snapshot}^{{commit}} failed in "
                            f"{root}: {out.stderr.strip() or 'no such commit'}")
    if prev.review_pass is None or args.review_pass != prev.review_pass + 1:
        expected = "prev pass + 1" if prev.review_pass is None else str(prev.review_pass + 1)
        problems.append(f"--since: --pass must equal {args.since!r}'s pass + 1 ({expected}); "
                        f"got {args.review_pass}")
    if problems or prev.snapshot is None:
        return None, problems
    return {"slate": args.since, "snapshot": prev.snapshot}, []


def _snapshot_problems(args: argparse.Namespace) -> list[str]:
    """Flag checks that need no git or ledger read."""
    problems = []
    if args.review_pass is not None and args.review_pass < 1:
        problems.append(f"--pass must be >= 1; got {args.review_pass}")
    if args.snapshot and args.review_pass is None:
        problems.append("--snapshot requires --pass <n>")
    if args.since is not None and not args.snapshot:
        problems.append("--since requires --snapshot")
    if (args.base is not None or args.full_scope) and not args.snapshot:
        problems.append("--base and --full-scope require --snapshot")
    return problems


# ---------------------------------------------------------------------------
# seats


def _slate_seats(refuters: int, gap_hunt: bool) -> tuple[str, ...]:
    """The seats a slate with this refuter count and gap hunt switch holds."""
    absent = model.absent_seats(refuters, gap_hunt)
    return tuple(seat for seat in seats.SEATS if seat not in absent)


def _init_seats(args: argparse.Namespace, gap_hunt: bool) -> tuple[dict[str, Any], list[str]]:
    """The init event's `seats`/`advisor` fields and the NOTE texts, from
    --settlement; refuses a malformed or mismatched settlement before any write."""
    if args.settlement is None:
        return {}, []
    fix = (f"correct converge_seats or advisor_roles in {args.settlement} so they agree, then "
           f"rerun init; in an engine run the settlement is fixed: stop blocked and report "
           f"this refusal")
    try:
        settlement = yaml.safe_load(args.settlement.read_text())
    except (OSError, yaml.YAMLError) as exc:
        _refuse_next(args, "invalid settlement seats",
                     [f"--settlement {args.settlement} is unreadable: {exc}"], fix)
    if not isinstance(settlement, dict):
        _refuse_next(args, "invalid settlement seats",
                     ["--settlement must be a YAML mapping (the engine settlement)"], fix)
    roles, chosen = settlement.get("advisor_roles"), settlement.get("converge_seats")
    shape = [*seats.roles_problems(roles), *seats.seat_problems(chosen)]
    if shape:
        _refuse_next(args, "invalid settlement seats", [f"{f}: {m}" for f, m in shape], fix)
    mismatch = seats.seat_mismatch(roles, chosen)
    if mismatch:
        _refuse_next(args, "settlement seats do not match its advisor roles",
                     [f"{f}: {m}" for f, m in mismatch], fix)
    every = seats.resolved(chosen or {})
    held = _slate_seats(args.refuters, gap_hunt)
    fields: dict[str, Any] = {"seats": {seat: every[seat] for seat in held}}
    if "review_context" in settlement:
        fields["review_context"] = settlement["review_context"]
    notes: list[str] = []
    advisors: dict[str, dict[str, Any]] = {}
    inherited = seats.inherited(chosen or {})
    for seat in seats.ADVISOR_SEATS:
        if every[seat] != "advisor":
            continue
        if seat not in held:
            if seat not in inherited:
                notes.append(f"{seat} is advisor in the settlement, but this slate has no {seat}; "
                             "the advisor holds no seat there")
            continue
        if seat in inherited:
            notes.append(f"{seat} has no converge_seats entry; it inherits advisor and the launcher "
                         f"from {inherited[seat]}")
        named, brief, defaulted = seats.seat_roles(roles, seat)
        advisors[seat] = {"roles": named, "brief": brief,
                          "startup": roles.get("startup", "direct") if roles is not None else "direct"}
        if launcher := seats.seat_launcher(roles, chosen, seat):
            advisors[seat]["launcher"] = launcher
        if defaulted:
            notes.append(f"{seat} is advisor with no advisor role in the settlement; it takes "
                         f"{', '.join(named)} and the stock brief")
    if advisors:
        fields["advisor"] = advisors
    return fields, notes


def _launch_argvs(advisors: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """The launch command of each advisor seat that has a launcher."""
    result, problems = {}, []
    for seat, record in advisors.items():
        if launcher := record.get("launcher"):
            markers = ("{invitation}", "{seat}") if "{seat}" in launcher else ("{invitation}",)
            try:
                result[seat] = argv_template(launcher, markers)
            except ValueError as error:
                problems.append(f"advisor launcher of {seat}: {error}")
    if problems:
        _refuse(problems)
    return result


def occupant_text(occupant: dict[str, Any] | None) -> str:
    """`<host>/<shared_host_id>/<participant>`, with `none` for a missing part."""
    if occupant is None:
        return "none"
    return f"{occupant['host']}/{occupant['shared_host_id']}/{occupant['participant'] or 'none'}"


# ---------------------------------------------------------------------------
# write commands


def cmd_init(args: argparse.Namespace) -> None:
    if args.slate is not None and (args.dir is not None or args.agent is not None):
        if args.require_advisor or args.artifact is not None or args.advisor_brief is not None:
            _refuse_next(args, "refused",
                         ["a slate ID opens a standalone slate, which has no coordination store"],
                         f"omit the slate ID, --dir and --as, after {gear_command('cli', 'coordination')} init")
        args.dir = args.dir or ledger.DEFAULT_DIR.expanduser()
        if args.agent is None:
            _refuse(["explicit slate initialization requires --as"])
        _init(args)
        return
    if args.dir is not None or args.agent is not None:
        _refuse(["the active slate derives its directory and seat from the coordination store"])
    with coordination.transaction(coordination.Caller.from_environment()) as store:
        args.dir = store.path / "slates"
        if args.slate is None:
            while True:
                args.slate = f"review-{uuid4().hex[:8]}"
                if args.slate not in store.state["slates"] and not ledger.slate_path(args.dir, args.slate).exists():
                    break
        args.agent = "main"
        args.coordination_store = store
        coordination.activate(store, args.slate, "converge", "plan")
        _init(args, store)


def _mode_problems(mode: str, lenses: list[str]) -> list[str]:
    """Every way `--lenses` breaks the rule of `--mode`."""
    if mode == "claim":
        return [f"mode claim takes no --lenses; claims is its only lens; got {', '.join(lenses)}"] if lenses else []
    problems = []
    if model.CLAIM_LENS in lenses:
        problems.append(f"`{model.CLAIM_LENS}` is reserved: mode {mode} "
                        + ("takes it from the mode, not from --lenses" if mode == "both"
                           else "never takes it"))
    if not [lens for lens in lenses if lens != model.CLAIM_LENS]:
        problems.append(f"mode {mode} needs at least one lens in --lenses")
    return problems


def _check_inventory(slate_id: str, event: dict[str, Any]) -> None:
    if not event.get("request"):
        return
    if event["mode"] == "claim":
        _refuse(["product checks need --mode both and a finding lens, or omit the request"])
    scope = Slate(slate_id, lenses=event["lenses"], angles=event["angles"])
    if not review_evidence.writer(scope):
        _refuse(["product checks need a finding lens with an active search angle. Supply --angles."])


def _init(args: argparse.Namespace, store: coordination.Store | None = None) -> None:
    lenses = _ids(args.lenses)
    if problems := _mode_problems(args.mode, lenses):
        _refuse(problems)
    if args.mode != "finding":
        lenses = [*lenses, model.CLAIM_LENS]
    try:
        correction_link = correction.source(args, store, lenses)
    except ledger.LedgerError as error:
        _refuse(error.problems)
    project_root = args.project_root.expanduser().resolve()
    task_config = args.config
    try:
        resolved = config_mod.resolve(project_root, task_config, args.defaults)
    except config_mod.ConfigError as exc:
        _refuse(exc.problems, "invalid configuration")
    effective = resolved["effective"]
    if args.no_gap_hunt:
        effective["steps"]["gap_hunt"] = False
    seat_fields, notes = _init_seats(args, effective["steps"]["gap_hunt"])
    try:
        selected_scope = role_inputs.scope(args.artifact, args.advisor_brief)
    except ledger.LedgerError as error:
        _refuse(error.problems)
    host = os.environ.get("BOOTGEAR_HOST", "claude")
    routing = effective.get("finder_routing")
    stage_profiles = None
    if routing and any(stage in routing for stage in finder_routing.STAGES):
        stage_profiles = {stage: {"host": host, **routing[stage]} for stage in finder_routing.STAGES}
        effective["finder_routing"] = {"default": routing.get(selected_scope["stage"], routing["default"])}
    launch_argvs = _launch_argvs(seat_fields.get("advisor", {})) if store is not None else {}
    report_rules = effective["cutoff"]["report_rules"]
    for rule in args.report_rule:
        if rule not in report_rules:
            report_rules.append(rule)
    if any(not rule.strip() for rule in args.report_rule):
        _refuse(["--report-rule requires a nonempty rule ID"])
    counts = effective["parallelism"]
    warnings: list[str] = []
    try:
        rows = angles_mod.resolve(args.angles, effective, Path(resolved["project_root"]), args.mode,
                                  warnings)
    except angles_mod.AngleError as exc:
        _refuse(exc.problems, "invalid angles")
    if (args.review_pass is not None and args.review_pass >= (3 if args.snapshot else 2)
            and not args.full_scope):
        effective = config_mod.rereview(effective)
    event: dict[str, Any] = {"event": "init", "mode": args.mode, "lenses": lenses, "angles": rows,
                             "config": effective, "refuters": args.refuters,
                             "seat_model": model.SEAT_MODEL, "project_root": resolved["project_root"]}
    if args.request is not None or args.request_file is not None:
        try:
            raw_request = args.request_file.read_bytes() if args.request_file is not None else None
            event["request"] = raw_request.decode() if raw_request is not None else args.request
            if raw_request is not None and args.request_file is not None:
                event["request_source"] = {"path": str(args.request_file.resolve()),
                    "sha256": hashlib.sha256(raw_request).hexdigest()}
        except (OSError, UnicodeError) as error:
            _refuse([f"cannot read original request: {error}"])
    if correction_link is not None:
        event["correction"] = correction_link
    if store is not None:
        event["coordinated"] = True
    if task_config is not None:
        event["task_config"] = str(task_config.resolve())
    if routing is not None:
        initial = Slate(args.slate, mode=args.mode, lenses=lenses, angles=rows, config=effective)
        plan = assignments.finder_plan(initial, host)
        if plan.problems:
            _refuse(plan.problems, "finder capacity")
    if routing is not None or effective.get("native_profiles"):
        event["native_host"] = host
    if args.review_pass is not None:
        event["pass"] = args.review_pass
    event.update(seat_fields)
    participants = None
    inventory_briefs = {}
    if store is not None:
        slate = Slate(args.slate)
        initial = {**event, "as": args.agent}
        if problems := ledger.validate_event(slate, initial):
            _refuse(problems)
        ledger.apply_event(slate, initial)
        active = coordination.active_slate(store)
        assert active is not None
        try:
            writer = review_evidence.writer(slate)
            roster = {**assignments.workers(slate), "cutter": "cutter"}
            active["roster"] = roster
            active["role_inputs"] = {}
            for seat, role in roster.items():
                if seat in (writer, "r1") and (slate.request or args.since):
                    inventory_briefs[seat] = role_inputs.brief(role, selected_scope, args.mode, inventory=True)
                if seat not in inventory_briefs or not slate.request:
                    active["role_inputs"][seat] = role_inputs.brief(role, selected_scope, args.mode)
        except ledger.LedgerError as error:
            _refuse(error.problems)
        participants = _prepare_seats(store, slate, launch_argvs, args.require_advisor)
    problems = _snapshot_problems(args)
    if not args.snapshot:
        if problems:
            _refuse(problems)
        _check_inventory(args.slate, event)
        event = _write(args, event, create=True)
    else:
        event = _init_snapshot(args, event, problems, resolved["effective"])
    if store is not None and participants is not None:
        active = coordination.active_slate(store)
        assert active is not None
        if event.get("request"):
            active["role_inputs"].update(inventory_briefs)
        for member in participants:
            if stage_profiles is not None and member["role"] == "finder":
                member["stage_profiles"] = stage_profiles
            if member["mechanism"] != "advisor" and member.get("invitation"):
                member.update(coordination_delivery.native_brief(store, member["seat"], member["invitation"]))
    path = _path(args)
    data: dict[str, Any] = {"slate": args.slate, "lenses": event["lenses"], "angles": len(rows),
                            "path": str(path),
                            "parallelism": effective["parallelism"]}
    workers = " ".join(f"{seat}={counts[seat]}" for seat in ("finder", "r1", "r2"))
    mode = f"mode={args.mode} " if args.mode != "finding" else ""
    head = (f"INIT {args.slate} {mode}lenses={','.join(event['lenses']) or '-'} "
            f"angles={len(rows)} {workers} path={path}")
    for key in ("pass", "snapshot"):
        if key in event:
            data[key] = event[key]
            head += f" {key}={event[key]}"
    lines = [head]
    if correction_link is not None:
        data["correction"] = correction_link
        lines.append(f"CORRECTION source={correction_link['slate']} reason={correction_link['reason']}")
    if "task_config" in event:
        data["task_config"] = event["task_config"]
    if "review_scope" in event:
        base = event["review_base"] if event["review_scope"] == "full" else event["since"]["snapshot"]
        data.update(review_scope=event["review_scope"], base=event["review_base"],
                    diff=f"git diff {base} {event['snapshot']}")
        lines.append(f"DIFF {event['review_scope']}: {data['diff']}")
    if "since" in event:
        data["since"] = event["since"]["slate"]
        data["previous_diff"] = f"git diff {event['since']['snapshot']} {event['snapshot']}"
        lines.append(f"PREVIOUS since {data['since']}: {data['previous_diff']}")
    if warnings:
        data["warnings"] = warnings
        lines.extend(f"WARN {warning}" for warning in warnings)
    if participants is not None:
        data["participants"] = participants
        lines.extend("SEAT " + " ".join(
            f"{key}={occupant_text(value) if key == 'occupant' else value}" for key, value in member.items()
            if key == "occupant" or value is not None) for member in participants)
        emit(args.output_mode, data, lines, "start the invited native participants; after each successful spawn run "
             + gear_command("cli", "coordination") + " launched <invitation>; then run "
             + gear_command("cli", "coordination") + " poll")
        return
    slate_seats = event.get("seats", {})
    if event.get("advisor") or notes:
        data.update(seats=slate_seats, notes=notes)
        lines.append("SEATS " + " ".join(f"{seat}={m}" for seat, m in slate_seats.items()))
        lines.extend(f"NOTE {note}" for note in notes)
    next_step = _next_step(args, _read(args)) if "native_host" in event else None
    emit(args.output_mode, data, lines, next_step)


def _prepare_seats(store: coordination.Store, slate: Slate,
                   launch_argvs: dict[str, list[str]], require_advisor: bool) -> list[dict[str, Any]]:
    active = coordination.active_slate(store)
    assert active is not None
    roster = active["roster"]
    active["max_workers"] = slate.parallelism["max_workers"]
    advisors = [seat for seat, role in roster.items() if slate.mechanism(role) == "advisor"]
    if require_advisor and not advisors:
        _refuse(["this task requires an external advisor seat in its settlement"])
    native = [seat for seat in advisors if (entry := store.state["seats"].get(seat)) and entry["occupant"]
              and not coordination.linked(store, seat)]
    if require_advisor and native:
        _refuse([(f"release a seated native refuter or gap hunter ({', '.join(native)}) before opening "
                  "a review that requires an external advisor")])
    launches = {seat: launch_argvs[roster[seat]] for seat in advisors if roster[seat] in launch_argvs}
    active.update(advisors=advisors, advisor_launches=launches, advisor_required=require_advisor,
                  advisor_gaps={})
    profiles = native_profiles.profiles(slate)
    participants = []
    for seat, role in roster.items():
        reservation = _seat_invitation(store, seat, role)
        record = store.state["seats"][seat]
        if seat in advisors:
            if record["occupant"] and not coordination.linked(store, seat):
                active["advisor_gaps"][seat] = "Using the seated native participant."
                record["mechanism"] = "native_subagent"
            else:
                record["mechanism"] = "advisor"
                reservation.pop("invitation", None)
        else:
            record.pop("mechanism", None)
        member = {**reservation, "mechanism": record.get("mechanism", slate.mechanism(role)),
                  "profile": profiles.get(seat), "occupant": record["occupant"]}
        if role == "cutter" and seat not in profiles and os.environ.get("BOOTGEAR_HOST") in {"codex", "pi"}:
            member["model_rule"] = native_profiles.CUTTER_MODEL_RULE
        participants.append(member)
    return participants


def _seat_invitation(store: coordination.Store, seat: str, role: str) -> dict[str, Any]:
    previous = store.state["seats"].get(seat)
    if previous and previous.get("writer"):
        _refuse(["A native writer cannot join the review roster."])
    if previous and previous["occupant"] and previous["role"] == role:
        return {"seat": seat, "role": role, "status": "joined"}
    return coordination.reserve(store, seat, role)


def _init_snapshot(args: argparse.Namespace, event: dict[str, Any],
                   problems: list[str], full_config: dict[str, Any]) -> dict[str, Any]:
    """Check every --snapshot/--since precondition, pin the snapshot ref, then append init;
    a failed append deletes the ref."""
    root, reason = _git_root(args.project_root)
    if reason:
        problems.append(f"--snapshot requires a git --project-root: {reason}")
    since = None
    original = None
    prior: dict[str, Any] = {}
    if args.since is not None and args.review_pass is not None:
        try:
            since, since_problems = _since_problems(args, root)
            problems.extend(since_problems)
        except ledger.OlderSlate as older:
            prior_pass = older.init.get("pass")
            if type(prior_pass) is not int or args.review_pass != prior_pass + 1:
                problems.append("--since: --pass must equal the older slate's pass + 1")
            original = older.init.get("review_base") or args.base
            if original is None:
                problems.append("older prior review has no original base; supply its original --base for a full review")
            args.full_scope = True
            event["config"] = full_config
            prior = older.init
    if since is not None:
        assert args.since is not None
        previous = ledger.read(ledger.slate_path(args.dir, args.since), args.since, workflow=_workflow(args, args.since))
        original = previous.review_base
        prior = previous.events[0]
        if previous.request:
            event["requirement_basis"] = {"slate": previous.slate_id, "rows": review_evidence.report(previous)["rows"]}
    if prior.get("request"):
        if event.setdefault("request", prior["request"]) != prior["request"]:
            problems.append("--since must retain the original request; record amendments in review evidence")
        if source := prior.get("request_source"):
            coordination_delivery.validate_request(source, main=True)
            event.setdefault("request_source", source)
    _check_inventory(args.slate, event)
    if args.base and args.base.startswith("-"):
        problems.append("--base cannot start with a dash")
    if root is not None and not (args.base and args.base.startswith("-")):
        base = _git(root, "rev-parse", "--verify", "--end-of-options", f"{args.base or original or 'HEAD'}^{{}}")
        if base.returncode != 0 and args.base is None and original is None:
            base = _git(root, "hash-object", "-w", "-t", "tree", os.devnull)
        if base.returncode != 0:
            problems.append(_git_error("resolve review base", base))
        elif _git(root, "cat-file", "-t", base.stdout.strip()).stdout.strip() not in {"commit", "tree"}:
            problems.append("--base must resolve to a commit or tree")
        elif original and base.stdout.strip() != original:
            problems.append("--base must retain the original review base")
        else:
            event.update(review_base=base.stdout.strip(),
                         review_scope="full" if args.review_pass is None or args.review_pass <= 2 or args.full_scope else "patch")
    if args.review_pass and args.review_pass >= 3 and not args.full_scope and since is None:
        problems.append("patch review requires --since <previous-slate>; use --full-scope only for an explicit full review")
    path = _path(args)
    if path.is_file():
        try:
            ledger.read(path, args.slate, workflow=_workflow(args, args.slate))
            problems.append(f"slate {args.slate!r} is already initialised in {args.dir}")
        except ledger.LedgerError as exc:
            if path.stat().st_size:
                problems.extend(exc.problems)
    if problems:
        _refuse(problems)
    assert root is not None
    sha = _snapshot_commit(root, args.slate)
    ref = _ref(args.slate)
    # Generated IDs must not take an existing snapshot from a different store.
    expected = ("",) if getattr(args, "coordination_store", None) is not None else ()
    pinned = _git(root, "update-ref", ref, sha, *expected)
    if pinned.returncode != 0:
        _refuse([_git_error(f"pin: git update-ref {_ref(args.slate)} {sha}", pinned)])
    event = {"as": args.agent, **event, "snapshot": sha}
    if since is not None:
        event["since"] = since
    try:
        return ledger.append(path, args.slate, event, create=True, workflow=_workflow(args, args.slate))
    except BaseException as exc:
        removed = _git(root, "update-ref", "-d", ref, sha)
        if removed.returncode == 0:
            cleanup = f"removed {_ref(args.slate)}"
        else:
            cleanup = (_git_error(f"remove {_ref(args.slate)}", removed)
                       + f"; run: {CATALOG.display_prog()} prune {args.slate} --project-root {root}")
        if isinstance(exc, ledger.LedgerError):
            _refuse([*exc.problems, cleanup])
        raise
