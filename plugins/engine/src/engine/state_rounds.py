"""`task state rounds`: count the entries into a node since an entry node."""

from __future__ import annotations

import argparse
import re
import sys

from bootgear_cli.clikit import Refusal, emit, refuse

from engine.session_ledger import (
    RUN_ID_HELP,
    _ledger_path,
    _read_text,
    _run_id_command,
    _section_body,
)
from engine.state_machine import START_NODE
from engine.state_views import _LOG_ENTRY_DEST_RE, _run_machine

LIMIT_RE = re.compile(r"\A[1-9][0-9]*\Z")
BAD_INPUT = 2


def _entered(text: str) -> list[str]:
    """Each node the run entered, oldest first. The start node comes first."""
    body = _section_body(text, "state")
    return [START_NODE, *(m.group("dest") for line in body.split("\n")
                          if (m := _LOG_ENTRY_DEST_RE.match(line)))]


def round_count(text: str, node: str, entry_node: str | None) -> int:
    """Entries into `node` after the latest entry into `entry_node`, or all of them."""
    entered = _entered(text)
    start = 0
    if entry_node is not None:
        start = max((i + 1 for i, name in enumerate(entered) if name == entry_node),
                    default=0)
    return sum(1 for name in entered[start:] if name == node)


def _machine_nodes(args: argparse.Namespace) -> tuple[str, dict]:
    """The ledger text and the machine's nodes. Any ledger fault exits with code 2."""
    path = _ledger_path(args.run_id, args.dir)
    try:
        text = _read_text(path)
        _, machine = _run_machine(text, path)
    except Refusal as refusal:
        raise Refusal(refusal.message, refusal.problems, code=BAD_INPUT) from None
    except SystemExit as exit_:
        if not isinstance(exit_.code, str):
            raise
        refuse("rounds refused: 1 problem(s) found", [("ledger", exit_.code)], BAD_INPUT)
    return text, machine["nodes"]


def _input_problems(args: argparse.Namespace, nodes: dict) -> list[tuple[str, str]]:
    problems: list[tuple[str, str]] = []
    if not LIMIT_RE.match(args.limit):
        problems.append(("--limit", f"'{args.limit}' is not a whole number of 1 or more"))
    if args.node not in nodes:
        problems.append(("--node", f"'{args.node}' is not a node in this run's machine"))
    if args.entry_node is not None:
        if args.entry_node not in nodes:
            problems.append(("--entry-node",
                             f"'{args.entry_node}' is not a node in this run's machine"))
        elif args.entry_node == args.node:
            problems.append(("--entry-node", "must differ from --node"))
    return problems


def _next_step(reached: bool, at_limit: bool) -> str:
    if at_limit:
        return ("the limit is reached; the move may go on." if reached
                else "the limit is not reached; do not make this move.")
    return ("the limit is reached; do not start another round." if reached
            else "another round is allowed; make the move.")


def cmd_rounds(args: argparse.Namespace) -> None:
    text, nodes = _machine_nodes(args)
    problems = _input_problems(args, nodes)
    if problems:
        refuse(f"rounds refused: {len(problems)} problem(s) found — fix each and rerun",
               problems, BAD_INPUT)
    limit = int(args.limit)
    count = round_count(text, args.node, args.entry_node)
    reached = count >= limit
    code = 0 if reached == args.at_limit_flag else 1
    since = f"entry into '{args.entry_node}'" if args.entry_node else "the run start"
    where = "at the limit" if reached else "below the limit"
    data = {"node": args.node, "limit": limit, "entry_node": args.entry_node,
            "round": count, "at_limit": reached, "exit_code": code}
    emit(args.output_mode, data,
         [f"ROUNDS   '{args.node}' entered {count} time(s) since {since}; limit {limit}",
          f"ROUND    round {count}",
          f"RESULT   {where}; exit {code}"],
         _next_step(reached, args.at_limit_flag))
    if code:
        sys.exit(code)


def add_subparsers(sub: argparse._SubParsersAction, dir_parent: argparse.ArgumentParser) -> None:
    s = sub.add_parser(
        "rounds", parents=[dir_parent],
        help="count entries into a node since an entry node (read-only check)",
        description="Exit 0 below the limit, 1 at or over it, 2 for bad input. "
                    "The count includes the current visit. The ledger stays unchanged.")
    s.add_argument("run_id", nargs="?", help=RUN_ID_HELP)
    s.add_argument("--node", required=True, metavar="NODE",
                   help="the node whose entries are counted")
    s.add_argument("--limit", required=True, metavar="N",
                   help="the number of entries that reaches the limit; 1 or more")
    s.add_argument("--entry-node", metavar="NODE",
                   help="count only entries after the latest entry into this node "
                        "(default: count from the run start)")
    s.add_argument("--at-limit", dest="at_limit_flag", action="store_true",
                   help="swap the exits: 0 at or over the limit, 1 below it")
    s.set_defaults(func=_run_id_command(cmd_rounds))
