"""`converge` command line: write events, query state, compute cutoff, gate, render."""
from __future__ import annotations

import argparse
import itertools
import sys
from pathlib import Path
from typing import Any

from bootgear_cli import coordination
from bootgear_cli.clikit import (
    Catalog,
    add_mode_flags,
    caller_cwd,
    caller_path,
    leaf_commands,
    parser_class,
    run,
)

from . import angles as angles_mod
from . import ledger, model, protocol
from .cli_actions import (
    _batch_arg,
    cmd_accept,
    cmd_action,
    cmd_angle_na,
    cmd_attack,
    cmd_cut,
    cmd_cutoff,
    cmd_escalate,
    cmd_file,
    cmd_find_run,
    cmd_fix_check,
    cmd_gap_hunt_done,
    cmd_rebut,
    cmd_reply,
    cmd_review_check,
    cmd_verdict,
)
from .cli_common import (
    CATALOG,
    EXAMPLES,  # noqa: F401
    FIND_CATALOG,
    MAIN_MUTATIONS,
    TRIAGE_CATALOG,
    _refuse,
)
from .cli_reports import (
    cmd_angles,
    cmd_config,
    cmd_converged,
    cmd_coverage,
    cmd_gate,
    cmd_prune,
    cmd_render,
    cmd_status,
)
from .cli_setup import cmd_init
from .coordination_commands import cmd_abort, cmd_fallback, cmd_finish

# ---------------------------------------------------------------------------
# parser


def _parser(catalog: Catalog = CATALOG) -> argparse.ArgumentParser:
    parser = parser_class(catalog)(prog=catalog.display_prog(), description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name: str, func: Any, *, write: bool = False, slate: bool = True,
                dir_required: bool = False, coordinated: bool = False) -> argparse.ArgumentParser:
        p = sub.add_parser(name)
        if slate:
            p.add_argument("slate", nargs="?" if coordinated else None)
            if dir_required:
                # gate refuses a relative --dir rather than resolving it;
                # leave_check passes the settlement's value.
                p.add_argument("--dir", type=Path)
            else:
                p.add_argument("--dir", type=caller_path,
                               default=None if coordinated else ledger.DEFAULT_DIR.expanduser())
        if write:
            p.add_argument("--as", dest="agent", required=not coordinated, help="declared agent id")
        p.set_defaults(func=func)
        return p

    def config_args(p: argparse.ArgumentParser, *, root_help: str =
                    "project directory for .bootgear/config layers; default is the caller directory") -> None:
        p.add_argument("--config", type=caller_path, help="task-layer converge.yaml")
        p.add_argument("--project-root", type=caller_path, default=caller_cwd(), help=root_help)

    p = command("init", cmd_init, write=True, coordinated=True)
    finish = command("finish", cmd_finish, slate=False)
    finish.add_argument("--force", action="store_true", help="override requirement coverage only; requires a nonempty --reason")
    finish.add_argument("--reason", help="recorded reason for an explicit coverage override")
    abort = command("abort", cmd_abort, slate=False)
    abort.add_argument("slate", nargs="?", help="active slate, or a named aborted slate for a retry")
    abort.add_argument("--reason", required=True, help="nonempty cancellation reason; keeps coverage incomplete")
    fallback = command("fallback", cmd_fallback, slate=False)
    fallback.add_argument("seat", help="advisor seat whose launch failed")
    fallback.add_argument("diagnostic", help="observed launch diagnostic")
    p.description = ("Open a slate. --mode finding (default) converges on finder findings and needs "
                     "--lenses. --mode claim converges on the artifact's own assertions and takes "
                     "no --lenses. --mode both converges on both and needs --lenses. Every mode "
                     "except finding adds the reserved lens claims; never pass claims in --lenses. "
                     "An ID without --dir or --as names a coordinated slate. "
                     "Use --as for an explicit standalone slate.")
    p.add_argument("--corrects", metavar="SOURCE_SLATE",
                   help="start a fresh coordinated review linked to a finished or aborted source; use its mode and lenses")
    p.add_argument("--correction-reason", metavar="REASON",
                   help="nonempty reason for --corrects; supply the normal review inputs for independent new checks")
    p.add_argument("--mode", choices=model.MODES, default="finding", metavar="{finding,claim,both}",
                   help="what the slate converges on; finding needs --lenses, claim takes no "
                        "--lenses, both needs --lenses")
    p.add_argument("--lenses", default="")
    p.add_argument("--angles", nargs="*", type=caller_path, default=[])
    p.add_argument("--snapshot", action="store_true",
                   help="pin a work-tree snapshot commit at refs/converge/<slate>; requires --pass")
    p.add_argument("--pass", dest="review_pass", type=int, metavar="N",
                   help="review pass number; N >= 1; snapshot passes 1 and 2 use full scope and cutoffs; patch scope starts at 3")
    p.add_argument("--since", metavar="PREV_SLATE",
                   help="previous slate with a snapshot; requires --snapshot and --pass equal to the previous pass + 1; prints their git diff")
    p.add_argument("--base", help="original review base commit or tree; supply the actual branch/PR base for committed changes; stays fixed")
    p.add_argument("--full-scope", action="store_true", help="explicitly review the full change after pass two; requires --snapshot")
    request = p.add_mutually_exclusive_group()
    request.add_argument("--request", help="original product request text for finding or both mode")
    request.add_argument("--request-file", type=caller_path, help="original request or ticket file for finding or both mode")
    p.add_argument("--settlement", type=caller_path, metavar="FILE",
                   help="engine settlement YAML; its converge_seats and advisor_roles seat the slate")
    p.add_argument("--artifact", type=caller_path, metavar="PATH",
                   help="common review input file for every role; use with --advisor-brief")
    p.add_argument("--advisor-brief", type=caller_path, metavar="FILE",
                   help="role scope YAML: stage (spec|code|artefact|generic), paths, limits, optional finder_paths and filing_paths; use with --artifact")
    p.add_argument("--refuters", type=int, choices=(1, 2), default=2,
                   help="refuter seats on the slate; 1 drops r2")
    p.add_argument("--no-gap-hunt", action="store_true",
                   help="turn the gap hunt off for this slate; the default follows steps.gap_hunt")
    p.add_argument("--require-advisor", action="store_true", help="require external advisor coverage")
    p.add_argument("--defaults", type=caller_path, metavar="FILE",
                   help="caller-layer converge.yaml, below the user layer: a skill's cutoff tables")
    p.add_argument("--report-rule", action="append", default=[], metavar="ID",
                   help="append a missing cutoff report rule; repeat in the required order")
    config_args(p, root_help="project directory for .bootgear/config layers and git refs/converge/<slate> snapshots")

    p = command("file", cmd_file, write=True)
    p.description = ("File a supported claim. Every claim requires lens and angle. origin=lens uses an init lens; "
                     "gap-hunt belongs to gap-hunter, which files at most 3 claims with lens tests.")
    p.add_argument("--lens")
    p.add_argument("--angle", help="a saved angle id for origin `lens`, a free one-line label for origin `gap-hunt`")
    p.add_argument("--loc", required=True)
    p.add_argument("--claim", required=True)
    p.add_argument("--trigger", required=True)
    p.add_argument("--evidence", required=True,
                   help="the command output or file:line hops the claim rests on")
    p.add_argument("--tier", required=True, metavar="{reproduced,traced,inferred}",
                   help="reproduced: you ran a command or test and quote output showing the "
                        "trigger; traced: no run, and you cite file:line for every hop from the "
                        "entry point to the effect; inferred: any other basis")
    p.add_argument("--origin", required=True)
    p.add_argument("--depends")
    p.add_argument("--rule")

    p = command("escalate", cmd_escalate, write=True)
    p.description = "Record the escalation check. For no widening, omit both wider and evidence; still record the check."
    p.add_argument("--claim", required=True)
    p.add_argument("--wider")
    p.add_argument("--evidence")

    p = command("find-run", cmd_find_run, write=True)
    for flag in ("--lens", "--angle", "--tell", "--searches", "--positive-control"):
        p.add_argument(flag, required=True)
    p.add_argument("--result", required=True,
                   help="`none` if the find filed no claim, else the claim ids it filed, comma-separated")

    p = command("gap-hunt-done", cmd_gap_hunt_done, write=True)
    p.description = "Record completion from gap-hunter after the gap hunt, including with zero claims."

    p = command("angle-na", cmd_angle_na, write=True)
    p.description = "Record an absent tell. find requires lens; attack requires claim and a current table angle."
    p.add_argument("--phase", required=True)
    p.add_argument("--angle", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--lens")
    p.add_argument("--claim")

    p = command("cut", cmd_cut, write=True)
    p.description = ("Rate the current cut. after requires difficulty. A matching choice policy requires choice. "
                     "Artifact trivial/local also requires patch, callers=none, and migration=none. "
                     "Implementation difficulty requires callers and migration. Read current work for the lens policy.")
    p.add_argument("--claim", required=True)
    p.add_argument("--when", required=True)
    p.add_argument("--round", required=True, type=int)
    for name in ("impact", "size", "reach"):
        p.add_argument(f"--{name}", required=True, metavar=f"{{{','.join(model.FIELD_ENUMS[name])}}}")
    p.add_argument("--rate", type=int,
                   help=f"the count an evaluate angle with field rate asks for "
                        f"({CATALOG.display_prog()} angles "
                        "--tag evaluate --angles <file>); required when the claim's lens policy "
                        "has a rate_at_least rule, else 0")
    p.add_argument("--difficulty", metavar=f"{{{','.join(model.DIFFICULTY)}}}",
                   help="after cuts only")
    p.add_argument("--patch", help="the fix as a unified diff; after cuts only")
    p.add_argument("--callers", metavar="{none,changed}",
                   help="whether the fix changes a signature, output format or config key")
    p.add_argument("--migration", metavar="{none,needed}",
                   help="whether the fix needs a data or interface migration")
    p.add_argument("--evidence", action="append", default=[], metavar="ANGLE=TEXT",
                   help="repeat ANGLE=TEXT for each applicable evaluate angle")
    p.add_argument("--exact", choices=("yes", "no"),
                   help="first cut stage for a patch finding with failed quotes: does a quote alone require the result? "
                        "Only a work-page answer carries the reviewed text. Direct cuts retain failure priority.")
    p.add_argument("--choice", help="decision options; required when choice_if matches or cheap policy requires a noncheap decision")

    p = command("attack", cmd_attack, write=True)
    p.description = "Record one refuted angle. Use no-refutation for checked angles that do not refute the claim."
    p.add_argument("--claim", required=True)
    p.add_argument("--batch", required=True, type=_batch_arg)
    for flag in ("--angle", "--tell", "--evidence", "--searches",
                 "--positive-control"):
        p.add_argument(flag, required=True)
    p.add_argument("--last", action="store_true",
                   help="close the fresh-eye batch with this attack")

    action_help = ("Each action has slate, source_seq, role, and action. "
                   "A no-refutation action also has claim, batch, and checks. "
                   "Each check has angle or angles, tell, evidence, searches, and positive_control. "
                   "Put last: true on the final fresh-eye action of each claim to close its batch below the cap. "
                   "With saved fresh-eye checks, no-refutation accepts checks: [] and last: true to close the batch. "
                   "Replace example context with current work and supply your own checked evidence.\n"
                   'JSON example: {"actions":[{"slate":"s1","source_seq":1,"role":"r1","action":"no-refutation",'
                   '"claim":"F001","batch":1,"checks":[{"angle":"cited-but-unread",'
                   '"tell":"claim cites a source","evidence":"a.py:1 defines the cited entry",'
                   '"searches":"rg entry a.py","positive_control":"entry found at a.py:1"}]}]}')
    for name in ("no-refutation", "act"):
        p = command(name, cmd_action, write=True, coordinated=name == "act")
        p.formatter_class = argparse.RawDescriptionHelpFormatter
        p.description = ("Send all actions in one JSON object. "
                         "For a separate slate, give its ID, --dir, and --as on the command line. "
                         "The object has only actions: a list of one or more action inputs"
                         + (", all with action no-refutation. " if name == "no-refutation" else ". ")
                         + "All actions validate before any write. "
                         "A refusal names each problem as actions[N] and writes nothing. "
                         "A find-run result can name a claim filed by the same batch as actions[N]. "
                         + action_help)
        p.add_argument("--input", required=True, metavar="FILE|-",
                       help="one batch JSON object; - reads stdin")
        if name == "act":
            p.description = ("Send all actions of one assignment in one JSON object. "
                             "For active work, the object has these keys. "
                             "assignment_id is required: use the ID from poll. "
                             'For each entry in actions, set "at" to its number in work.coordinates.actions. '
                             'Add only the template answers. For cut, map template evidence_keys to text inside '
                             'each action’s evidence. Never submit evidence_keys or a top-level evidence field. '
                             'For attack, supply evidence text in the action. For no-refutation, use each checks entry. '
                             'If cutoff is number 0, send {"assignment_id":"a1","actions":[{"at":0}]}. '
                             "complete is true or false; the default is true. "
                             "reply is optional text for the receiver; use it only with complete true. "
                             "Complete true completes the assignment and prints your next work. "
                             "Complete false keeps the assignment open. "
                             "The list can be empty only when the call completes the assignment, "
                             "for example a gap hunt with zero claims. "
                             "Gear resolves the slate and seat. "
                             "All actions validate before any write. "
                             "A refusal names each problem as actions[N] and writes nothing. "
                             "A find-run result can name a claim filed by the same batch as actions[N].\n\n"
                             "For a separate slate, give its ID, --dir, and --as on the command line. "
                             "Its object has only actions, with at least one action. "
                             + action_help)

    p = command("reply", cmd_reply, write=True)
    p.description = "Reply to the batch's refutation. rebut requires new evidence; withdraw carries no evidence or text."
    p.add_argument("--claim", required=True)
    p.add_argument("--batch", required=True, type=_batch_arg)
    p.add_argument("--stance", required=True)
    p.add_argument("--evidence")
    p.add_argument("--text", help="the clarified claim text, with stance rebut")

    p = command("verdict", cmd_verdict, write=True)
    p.description = "Answer the finder's rebuttal. reject-reply requires evidence; accept-reply does not require evidence."
    p.add_argument("--claim", required=True)
    p.add_argument("--batch", required=True, type=_batch_arg)
    p.add_argument("--verdict", required=True)
    p.add_argument("--evidence")

    p = command("rebut", cmd_rebut, write=True)
    p.add_argument("--claim", required=True)
    p.add_argument("--when", required=True)
    p.add_argument("--evidence", required=True)

    p = command("accept", cmd_accept, write=True)
    p.add_argument("--claim", required=True)
    p.add_argument("--when", required=True)
    p.add_argument("--round", required=True, type=int)

    p = command("review-check", cmd_review_check, write=True, coordinated=True)
    evidence = p.add_mutually_exclusive_group(required=True)
    evidence.add_argument("--input", metavar="FILE|-", help="independent requirement checks and repair relations; - reads JSON stdin")
    evidence.add_argument("--show", action="store_true",
                          help="read the request, all quotes and your own results without writing. Main sees all results. "
                               "Use review-check --show on your seat. Standalone reads require a slate, --dir and --as AGENT. "
                               "For large tables, use review-check --show --offset 0 --json.")
    p.add_argument("--offset", type=int, help="with --show, read one page at this UTF-8 byte offset. "
                   "Follow the next command in the same format. Restart if source_seq changes.")
    p.description = ('Index exact product quotes as Q1, Q2, ... in each submission. Name each executed check once in results. '
                     'List passing IDs in pass. Map fail IDs to findings or actions[N] in the same act. '
                     'Map unchecked IDs to {mechanism, diagnostic}. Include the observed result for every check. '
                     'Example: {"requirements":{"complete":true,"quotes":["Keep input.","Keep output."],'
                     '"results":{"C1":{"check":"round trip","result":"both retained","pass":["Q1","Q2"]}}}}. '
                     'Only the assigned finder completes the inventory. Other filing seats can link their own failures. '
                     'For patches supply affected exact quotes, or [] for none. Full reviews recheck every quote. '
                     'r1 records requirements.comparison {inventory, missing, check, result}. Copy inventory from --show. List omitted request quotes in missing. '
                     'repairs entries have source, claim, check, result and findings. '
                     'Each finding maps to {relation: related|unrelated|unknown, evidence, finding_text}.')

    p = command("fix-check", cmd_fix_check, write=True, coordinated=True)
    p.add_argument("--claim", required=True)
    p.add_argument("--outcome", required=True, metavar="{pass,fail}",
                   help="pass: the patch passed the tests and checks and the review slate "
                        "holds no finding (upheld, refuted and disputed assertions are not "
                        "findings); fail: it did not, and the patch is reverted")
    p.add_argument("--evidence", required=True, help="the checks run and their result")
    p.add_argument("--review-slate", metavar="SLATE",
                   help="the slate that re-reviewed only the patch; required with pass")

    p = command("status", cmd_status, coordinated=True)
    detail = p.add_mutually_exclusive_group()
    detail.add_argument("--claim", help="show one claim with its evidence and checks")
    detail.add_argument("--full", action="store_true", help="include slate configuration and all claim details")
    command("converged", cmd_converged, coordinated=True)
    command("cutoff", cmd_cutoff, coordinated=True)
    command("coverage", cmd_coverage, coordinated=True)
    p = command("gate", cmd_gate, dir_required=True, coordinated=True)
    p.add_argument("--kind", choices=("triage",),
                   help="triage: each surviving claim is reproduced, and --report backs it with "
                        "a row, a command, an output and a reproduction-rerun attack")
    p.add_argument("--report", type=Path, metavar="FILE",
                   help="the triage report, an absolute path; only with --kind triage")
    p.add_argument("--base-slate", metavar="SLATE",
                   help="triage: the first visit's slate; each report row must name one of its "
                        "claims, so a later visit adds no cause claim")
    p = command("render", cmd_render, coordinated=True)
    p.add_argument("--full", action="store_true", help="print the full Markdown review handback")

    p = command("prune", cmd_prune, slate=False)
    p.add_argument("slates", nargs="+", metavar="slate",
                   help="slate ids whose refs/converge/<slate> snapshot refs will be deleted")
    p.add_argument("--project-root", type=caller_path, default=caller_cwd(),
                   help="git repository that holds refs/converge/<slate> snapshot refs")

    p = command("angles", cmd_angles, slate=False)
    p.add_argument("--tag", choices=angles_mod.TAGS)
    p.add_argument("--angles", nargs="*", type=caller_path, default=[])
    config_args(p)

    p = command("config", cmd_config, slate=False)
    p.add_argument("action", choices=("validate", "resolve"))
    config_args(p)

    add_mode_flags(parser)
    guidance = {
        "slate": "saved slate id; lowercase letters, digits, dots, underscores, and hyphens",
        "dir": "slate directory; default ~/.bootgear/converge; gate requires an absolute path",
        "lenses": "comma-separated lens ids; required for modes finding and both, refused for mode claim",
        "angles": "YAML angle files; saved with effective built-in definitions during init",
        "lens": "lens id; required for every claim and phase=find",
        "angle": "saved angle id; fresh-eye attacks instead use a new printable one-line name",
        "loc": "source location as path:line or path:start-end; join ranges with ',' and files with ';', for example a.py:1-5,9;b.py:3",
        "claim": "claim text for file; saved claim id for other commands",
        "trigger": "concrete input or action that reaches the claimed effect",
        "origin": "lens for the finder; gap-hunt for gap-hunter after find coverage",
        "depends": "comma-separated earlier claim ids",
        "rule": "report rule id from the effective cutoff policy",
        "wider": "wider claim text; requires evidence; omit both for no widening",
        "evidence": "observed output or source:line evidence",
        "tell": "why this angle applies",
        "searches": "searches actually performed",
        "positive_control": "a known matching result from the search",
        "phase": "find checks one lens; attack checks one claim's current table batch",
        "reason": "one printable line explaining why the tell does not apply",
        "when": "before the attack or after it",
        "round": "positive cut round; work fills the current next round",
        "impact": "effect supported by evaluate evidence",
        "size": "affected user or record count class",
        "reach": "which caller can reach the trigger",
        "batch": "positive integer for a table batch, or fresh-eye",
        "stance": "rebut needs new evidence; withdraw kills the claim",
        "verdict": "accept-reply closes this batch; reject-reply requires evidence",
        "last": "finish this fresh-eye batch below its cap; invalid for numeric batches",
        "tag": "return definitions for this angle purpose",
        "action": "validate checks configuration; resolve prints the effective layers",
    }
    enums = {"origin": model.ORIGIN, "tier": model.TIER, "phase": model.PHASE,
             "when": protocol.WHEN, "stance": protocol.STANCE, "verdict": protocol.VERDICT}
    for leaf in leaf_commands(parser).values():
        for argument in leaf._actions:
            if argument.help is None:
                argument.help = guidance.get(argument.dest)
            if argument.dest in enums:
                argument.metavar = "{" + ",".join(enums[argument.dest]) + "}"
    return parser


REPORTS = {"status", "converged", "cutoff", "coverage", "gate", "render", "fix-check", "review-check"}


def _dispatch(args: argparse.Namespace) -> None:
    if args.command not in REPORTS:
        args.func(args)
        return
    owned = False
    if args.slate is not None and args.dir is None and args.command in {"status", "converged", "render", "coverage"}:
        snapshot = coordination.observe(coordination.Caller.from_environment())
        owned = snapshot is not None and args.slate in snapshot.state["slates"]
    if args.slate is not None and not owned and (args.command not in MAIN_MUTATIONS or args.dir is not None):
        if args.dir is None and args.command == "gate":
            _refuse(["a historical gate requires its absolute slate directory"])
        args.dir = args.dir or ledger.DEFAULT_DIR.expanduser()
        args.func(args)
        return
    if args.dir is not None:
        _refuse(["a historical slate directory requires its slate ID"])
    with coordination.transaction(coordination.Caller.from_environment()) as store:
        if args.command != "review-check":
            store.require_main()
        active = coordination.active_slate(store)
        if args.slate is None and active is None:
            _refuse(["no active coordination slate"])
        if args.slate is None:
            assert active is not None
            args.slate = active["id"]
        if args.slate not in store.state["slates"]:
            _refuse(["this slate does not belong to the current coordination store"])
        args.dir = store.path / "slates"
        args.coordination_authorized = True
        args.coordination_store = store
        if args.command == "review-check":
            args.agent = store.seat
        if args.command == "fix-check":
            args.agent = "main"
            if args.outcome == "pass" and args.review_slate is None and active:
                args.review_slate = active["id"]
        args.func(args)


def main(argv: list[str] | None = None) -> None:
    raw = sys.argv[1:] if argv is None else argv
    find = "--phase=find" in raw or any(
        flag == "--phase" and value == "find" for flag, value in itertools.pairwise(raw))
    triage = any(arg.partition("=")[0] in ("--kind", "--report") for arg in raw)
    catalog = FIND_CATALOG if find else TRIAGE_CATALOG if triage else CATALOG
    run(_parser(catalog), catalog, lambda a: a.command, argv, dispatch=_dispatch)


if __name__ == "__main__":
    main()
