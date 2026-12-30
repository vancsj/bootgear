#!/usr/bin/env python3
"""Unified engine command line.

    task session init|validate|read|recall|record-decision|update-todo|next-question-id|
                 record-pitch|close|write-ticket ...
    task state   transition|current|amend|show|validate|diagram|rounds ...

`session` is the ledger (settlement, decisions, todos, pitches, close) —
see engine.session. `state` is the state machine (transition the run's
current node, print it with its reminder, amend or show the run's machine, validate or diagram a machine
file) — see engine.state.
"""
from __future__ import annotations

import argparse

from bootgear_cli.clikit import Catalog, add_mode_flags, caller_path, parser_class, run

from engine import artefact, config, process_records, readings, session, state
from engine.session_ledger import DEFAULT_DIR, PROG

# Leaf command -> runnable argv after the program, shown in every refusal.
EXAMPLES = {
    "reading record": "reading record --input <reading.json>",
    "reading compare": "reading compare --input <comparison.json>",
    "reading status": "reading status",
    "test run": "test run -- npm test",
    "test gate": "test gate --expect passed",
    "artefact settings": "artefact settings --project-root <dir>",
    "artefact prepare": "artefact prepare --dir <session-dir>",
    "artefact record": "artefact record --task-folder <folder> --stage inspect --record-file <file>",
    "artefact gate": "artefact gate --task-folder <folder> --stage inspect",
    "artefact report": "artefact report --task-folder <folder>",
    "session init": "session init --settlement-file <file>",
    "session validate": "session validate --dir <session-dir>",
    "session read": "session read --dir <session-dir> --section state",
    "session recall": "session recall --dir <session-dir>",
    "session check-decisions": "session check-decisions --slate review-1 --converge-dir <converge-dir>",
    "session record-decision": ('session record-decision --dir <session-dir> '
                                '--mode solo --summary "<decision>"'),
    "session update-todo": ('session update-todo --dir <session-dir> '
                            '--text "<todo text>" --done'),
    "session next-question-id": "session next-question-id --dir <session-dir>",
    "session record-pitch": ('session record-pitch --dir <session-dir> '
                             '--text "<what changed>"'),
    "session close": "session close --dir <session-dir> --outcome succeeded",
    "session write-ticket": ("session write-ticket --dir <session-dir> "
                             "--body-file <file>"),
    "state transition": ('state transition --dir <session-dir> --to <node> '
                         '--reason "<why>"'),
    "state amend": ('state amend --dir <session-dir> --machine-file '
                    '<machine.yaml> --reason "<why>"'),
    "state current": "state current --dir <session-dir>",
    "state show": "state show --dir <session-dir>",
    "state validate": "state validate <machine.yaml>",
    "state diagram": "state diagram <machine.yaml>",
    "state rounds": ("state rounds --dir <session-dir> --node <node> --limit <n> "
                     "--entry-node <node>"),
    "config resolve": "config resolve --name <name> --project-root <dir>",
}
CATALOG = Catalog(prog=PROG, examples=EXAMPLES,
                  frequent=("session recall", "session record-decision", "state transition"),
                  legacy_json=frozenset({"config resolve"}))


def build_parser() -> argparse.ArgumentParser:
    p = parser_class(CATALOG)(prog=CATALOG.prog, description=__doc__,
                              formatter_class=argparse.RawDescriptionHelpFormatter)
    top = p.add_subparsers(dest="group", required=True)

    dir_parent = argparse.ArgumentParser(add_help=False)
    dir_parent.add_argument("--dir", type=caller_path, default=None,
                             help=f"ledger directory (default: {DEFAULT_DIR})")

    session_parser = top.add_parser("session", help="ledger: settlement, decisions, "
                                                      "todos, pitches, close")
    session_sub = session_parser.add_subparsers(dest="cmd", required=True)
    session.add_subparsers(session_sub, dir_parent)

    state_parser = top.add_parser("state", help="state machine: transition, "
                                                  "current, amend, show, validate, diagram, rounds")
    state_sub = state_parser.add_subparsers(dest="cmd", required=True)
    state.add_subparsers(state_sub, dir_parent)

    config_parser = top.add_parser("config", help="resolve layered configuration")
    config_sub = config_parser.add_subparsers(dest="cmd", required=True)
    config.add_subparsers(config_sub)

    artefact_parser = top.add_parser("artefact", help="bound artefact review")
    artefact.add_subparsers(artefact_parser.add_subparsers(dest="cmd", required=True), dir_parent)

    tests = top.add_parser("test", help="record and verify tests on an opted-in node")
    process_records.add_subparsers(tests.add_subparsers(dest="cmd", required=True), dir_parent)
    reading = top.add_parser("reading", help="record and compare independent request readings before code")
    readings.add_subparsers(reading.add_subparsers(dest="cmd", required=True), dir_parent)
    add_mode_flags(p)
    return p


def main(argv: list[str] | None = None) -> None:
    run(build_parser(), CATALOG, lambda a: f"{a.group} {a.cmd}", argv)


if __name__ == "__main__":
    main()
