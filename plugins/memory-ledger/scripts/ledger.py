#!/usr/bin/env python3
"""Command line for the memory-ledger skill.

The skill body is the constitution; `ledgerlib/` computes the parts that must
come out byte-identical for everyone — slug identity, signature hashes,
confidence — and this file is only the front door onto them.

    constants   the tunables, in one readable set
    config      where the two ledgers live, and which session is signing
    scoring     token identity and candidate ranking
    model       Answer, and the two computed values (h=, conf)
    store       entries on disk, and the identity cache
    gates       what `new` and `rival` refuse to write
    lint        drift, voided signatures, folder shape, cross-ledger collisions
    gitops      `save`: one commit per ledger
    rules       `rules`: each ledger's WHAT-BELONGS.txt, and the shipped defaults
    cleanup     `cleanup`: scope, two-verdict removal and the marker tags
    read        resolve, show, list, resolve-roots
    write       new, rival, sign, refute, promote, assert
    selftest    pins the constants the skill body states in prose
"""
from __future__ import annotations

import argparse
import shlex
import sys

from bootgear_cli.clikit import (
    Catalog,
    add_mode_flags,
    caller_path,
    current_program,
    parser_class,
    run,
)
from ledgerlib.audit import cmd_audit
from ledgerlib.cleanup import cmd_cleanup_finish, cmd_cleanup_remove, cmd_cleanup_start
from ledgerlib.config import locate, open_ledgers
from ledgerlib.constants import (
    CLAIM_MAX_WORDS,
    DEFAULT_DEPUTY_ROOT,
    DEFAULT_LOCAL_ROOT,
    DEFAULT_SHARED_ROOT,
    DEPUTY,
    KINDS,
    SLUG_ADDRESSED,
)
from ledgerlib.context import InvocationContext
from ledgerlib.doctor import cmd_doctor
from ledgerlib.gitops import cmd_save
from ledgerlib.lint import cmd_lint
from ledgerlib.preference import cmd_deputy_index, cmd_deputy_preference
from ledgerlib.read import cmd_list, cmd_resolve, cmd_resolve_roots, cmd_show
from ledgerlib.rules import cmd_rules
from ledgerlib.selftest import cmd_selftest
from ledgerlib.signatures import cmd_assert, cmd_hash, cmd_refute, cmd_sign
from ledgerlib.write import (
    cmd_add_evidence,
    cmd_new,
    cmd_promote,
    cmd_rival,
    cmd_set_repo,
    cmd_vote,
)

# The argv after Gear that a refusal prints as the runnable shape of a
# command; a test parses every one with the real parser.
EXAMPLES = {
    "deputy-index": "deputy-index --asserted",
    "deputy-preference": 'deputy-preference --question "<question>" --claim "<decision>" --confirmed-by-user',
    "resolve": 'resolve "<question>"',
    "new": 'new <folder>/<slug> --q "<question>" --claim "<claim>" --because "<why>" '
           '--evidence "<check>" --local',
    "rival": 'rival <slug> --claim "<claim>" --because "<why>" --evidence "<check>"',
    "show": "show <slug>",
    "vote": 'vote --question "<question>" --claim "<claim>" --evidence "<check>" --only deputy',
    "list": "list --filter <text>",
    "refute": 'refute <slug> a1 <signer-id> --output "<contradicting output>"',
    "hash": "hash <slug> a1",
    "sign": "sign <slug> a1",
    "lint": "lint",
    "promote": "promote <slug> a1 --to <ref>",
    "add-evidence": 'add-evidence <slug> a1 --evidence "<check>"',
    "assert": 'assert <slug> a1 --why "<ruling>"',
    "set-repo": "set-repo <slug> a1 <repo>",
    "save": "save",
    "rules": "rules",
    "cleanup start": "cleanup start",
    "cleanup remove": "cleanup remove --plan <file>",
    "cleanup finish": "cleanup finish",
    "resolve-roots": "resolve-roots",
    "audit": "audit",
    "doctor": "doctor --json",
    "selftest": "selftest",
}
FREQUENT = ("resolve", "show", "sign")
# resolve-roots, audit and doctor already own a `--json` that changes content or
# exit code, so it is never the mode flag; every command's prose is captured
# into `{"lines"}` in JSON mode.
CATALOG = Catalog(prog=current_program("memory-ledger", "ledger"), examples=EXAMPLES, frequent=FREQUENT,
                  own_json=frozenset({"resolve-roots", "audit", "doctor"}),
                  capture=frozenset(EXAMPLES))
# Writes whose next step is committing them.
SAVE_NEXT = {"new", "rival", "sign", "refute", "promote", "add-evidence", "vote", "assert",
             "set-repo"}


def build_parser() -> argparse.ArgumentParser:
    p = parser_class(CATALOG)(prog=CATALOG.display_prog(), description=__doc__)
    p.add_argument("--root", metavar="PATH",
                   help=f"shared ledger root (default: memory.root / $LEDGER_ROOT / "
                        f"{DEFAULT_SHARED_ROOT})")
    p.add_argument("--local-root", dest="local_root", metavar="PATH",
                   help=f"local ledger root (default: memory.local_root / "
                        f"$LEDGER_LOCAL_ROOT / {DEFAULT_LOCAL_ROOT})")
    p.add_argument("--deputy-root", dest="deputy_root", metavar="PATH",
                   help=f"deputy ledger root (default: memory.deputy_root / "
                        f"$LEDGER_DEPUTY_ROOT / {DEFAULT_DEPUTY_ROOT})")
    p.add_argument("--host", choices=("standalone", "claude", "codex", "pi", "gear"),
                   help="host adapter supplying context and signer identity")
    p.add_argument("--session-id", dest="session_id", metavar="ID",
                   help="the host session id; the environment normally supplies it")
    sub = p.add_subparsers(dest="cmd", required=True)

    def only_arg(p_):
        # Narrowing is opt-in and never the default. A read that silently covered
        # one ledger would let a session mint a question the other one already
        # answers, which is the single failure the resolver exists to prevent.
        p_.add_argument("--only", choices=KINDS, metavar="LEDGER",
                        help="restrict to one ledger (shared|local|deputy); shared and local "
                             "by default, the deputy ledger only when named")

    r = sub.add_parser("resolve", help="claim text → existing entry or minted slug")
    r.add_argument("text", help="question or claim to find in the configured ledgers")
    r.add_argument("--stale-after", dest="stale_after", type=int, metavar="DAYS",
                   help="flag answers not touched in this many days. Marks, never hides: "
                        "a candidate withheld for being old is one a session cannot see it "
                        "already has, so it writes the question again")
    r.add_argument("--data", action="store_true",
                   help="the matches as data: exact slug and candidates with scores")
    r.add_argument("--all", dest="show_all", action="store_true",
                   help="print every match, skipping the score-gap cut and the folder and "
                        "per-folder limits")
    r.add_argument("--in", dest="scope", metavar="FOLDER",
                   help="search only this folder, recomputing term weights within it. "
                        "Opt-in only: never infer the scope from the question — a wrong "
                        "guess searches a folder that cannot hold the answer, finds "
                        "nothing, and mints a duplicate")
    only_arg(r)

    def signer_arg(p_):
        p_.add_argument("--as", dest="as_", metavar="ID",
                        help="signer id (default: this session, from the environment)")

    def authoring_args(p_):
        p_.add_argument("--ref", help="code ref this claim is about; omit for claims that are "
                                      "not code-scoped (business rules, policy)")
        p_.add_argument("--repo", help="checkout the Evidence lines run in; defaults to the "
                                       "current one when --ref is given, since a bare ref "
                                       "resolves in whatever repo the reader happens to be in. "
                                       "On the shared ledger a repo name, never a machine path")
        p_.add_argument("--force", action="store_true",
                        help=f"accept a claim longer than {CLAIM_MAX_WORDS} words, a check "
                             f"that hardcodes a personal path, or a machine-path --repo on a "
                             f"shared answer")
        signer_arg(p_)

    n = sub.add_parser("new", help="seed an entry, carrying the author's own ✓")
    n.add_argument("slug", help="entry path, for example tech/example")
    for flag, meaning in {"q": "question this entry settles", "claim": "answer to that question",
                          "because": "reason supported by the evidence"}.items():
        n.add_argument(f"--{flag}", required=True, help=meaning)
    n.add_argument("--evidence", required=True, action="append", metavar="CHECK",
                   help="a single check you can execute. Repeatable: give it once per "
                        "check rather than chaining with ; — a chain exits 0 on a partial "
                        "run, so a failure in the middle reads as success")
    n.add_argument("--alt-terms", dest="alt_terms", help="other terms for the same question")
    n.add_argument("--anyway", action="store_true",
                   help="seed despite a near-identical existing question (read it first)")
    n.add_argument("--shared", action="store_true",
                   help="file in the team ledger — the team can read it, and history is "
                        "append-only, so ask the human first")
    n.add_argument("--local", action="store_true",
                   help="file in the local ledger — this machine's paths, config and setup")
    n.add_argument("--deputy", action="store_true",
                   help="file in the deputy ledger — your past decisions, read by the deputy; "
                        "opens that root for this call")
    only_arg(n)
    authoring_args(n)

    v = sub.add_parser("rival", help="add a contradicting answer to an existing entry")
    v.add_argument("slug", help="entry path, for example tech/example")
    for flag, meaning in {"claim": "rival answer to the same question", "because": "reason for this rival answer"}.items():
        v.add_argument(f"--{flag}", required=True, help=meaning)
    v.add_argument("--evidence", required=True, action="append", metavar="CHECK",
                   help="a single check you can execute; repeatable")
    v.add_argument("--keep-evidence", dest="keep_evidence", action="append", metavar="aN",
                   help="carry over the checks from an existing answer you still agree "
                        "with; repeatable. They are kept ahead of your new ones")
    authoring_args(v)
    only_arg(v)


    sh = sub.add_parser("show", help="print one entry: answers, conf, evidence, sigs")
    sh.add_argument("slug", help="entry path, for example tech/example")
    only_arg(sh)
    sh.add_argument("--data", action="store_true",
                    help="the answers as data: claim, conf, votes, evidence; cannot combine with --all-sigs")
    sh.add_argument("--stale-after", dest="stale_after", type=int, metavar="DAYS",
                    help="flag answers not touched in this many days")
    sh.add_argument("--all-sigs", dest="all_sigs", action="store_true",
                    help="print every signature, newest first, not every ✗ and the newest few ✓")

    index = sub.add_parser("deputy-index", help="print local Deputy entry IDs and questions as TSV")
    index.add_argument("--asserted", action="store_true", help="show entries with an active assertion")
    index.set_defaults(only="deputy")

    preference = sub.add_parser("deputy-preference", help="save a confirmed assertion in the local Deputy ledger")
    preference.set_defaults(only="deputy")
    preference.add_argument("--question", required=True, help="confirmed question with its scope")
    preference.add_argument("--claim", required=True, help="confirmed decision")
    preference.add_argument("--entry", help="existing entry ID to reuse")
    preference.add_argument("--replace", help="current assertion ID to replace; requires --entry and --previous-claim")
    preference.add_argument("--previous-claim", help="exact current answer shown in the confirmed replacement")
    preference.add_argument("--confirmed-by-user", action="store_true", help="required after the user confirms the preview")

    ls = sub.add_parser("list", help="every answer, one line each, computed live")
    ls.add_argument("--filter", help="only slugs/questions containing this text")
    ls.add_argument("--all", action="store_true", help="include _about entries")
    only_arg(ls)

    rf = sub.add_parser("refute", help="answer a standing signature with a contradicting run")
    rf.add_argument("slug", help="entry path, for example tech/example")
    rf.add_argument("answer", help="answer id within the entry, for example a1")
    rf.add_argument("sig", help="the signer id being answered")
    rf.add_argument("--output", required=True, help="the output that contradicts theirs")
    signer_arg(rf)

    h = sub.add_parser("hash", help="print h= for an answer")
    h.add_argument("slug", help="entry path, for example tech/example")
    h.add_argument("answer", help="answer id within the entry, for example a1")

    s = sub.add_parser("sign", help="record your ✓/✗, or correct the one you already cast")
    s.add_argument("slug", help="entry path, for example tech/example")
    s.add_argument("answer", help="answer id within the entry, for example a1")
    s.add_argument("--fail", action="store_true", help="record ✗ and its failing output under the signature")
    s.add_argument("--output", help="the failing output to record under the signature")
    only_arg(s)
    s.add_argument("--as", dest="as_", metavar="ID",
                   help="signer id (default: this session, from the environment)")

    li = sub.add_parser("lint", help="recompute conf, report drift/voids/orphans")
    li.add_argument("--fix", action="store_true", help="write recomputed confidence and signature status")
    only_arg(li)

    pr = sub.add_parser("promote", help="re-scope a landed branch claim onto mainline")
    pr.add_argument("slug", help="entry path, for example tech/example")
    pr.add_argument("answer", help="answer id within the entry, for example a1")
    # No default here: resolving the mainline runs git, and doing that at parse
    # time would cost every subcommand a subprocess. `cmd_promote` asks the repo
    # it is standing in, and says so if the repo cannot answer.
    pr.add_argument("--to", metavar="REF",
                    help="ref to promote onto (default: this repo's mainline, from "
                         "origin/HEAD, or `ref:` in the config / $LEDGER_REF)")
    pr.add_argument("--force", action="store_true",
                    help="promote a ref ancestry says is unmerged, or a check that hardcodes "
                         "a personal path")
    # promote writes an answer now, so it signs one — same as new and rival.
    pr.add_argument("--as", dest="as_", help="signer id (default: this session)")

    vt = sub.add_parser("vote", help="add checks to the recorded answer that has this claim on "
                                     "a similar question; exits 1 with NO-VOTE when none does")
    vt.add_argument("--question", required=True, help="question to match against existing entries")
    vt.add_argument("--claim", required=True, help="exact recorded answer to support with new checks")
    only_arg(vt)
    vt.add_argument("--evidence", required=True, action="append", metavar="CHECK",
                    help="a check you can execute; repeatable")
    vt.add_argument("--force", action="store_true",
                    help="append a check that hardcodes a personal path anyway")
    ae = sub.add_parser("add-evidence",
                        help="append a check to an existing answer; voids no signature")
    ae.add_argument("slug", help="entry path, for example tech/example")
    ae.add_argument("answer", help="answer id within the entry, for example a1")
    only_arg(ae)
    ae.add_argument("--evidence", required=True, action="append", metavar="CHECK",
                    help="a check you can execute; repeatable. Append only — there is no "
                         "command that edits or removes one")
    ae.add_argument("--force", action="store_true",
                    help="append a check that hardcodes a personal path anyway")

    at = sub.add_parser("assert", help="pin an answer at 1.00 on a human's ruling, for a "
                                       "question no check can settle")
    at.add_argument("slug", help="entry path, for example tech/example")
    at.add_argument("answer", help="answer id within the entry, for example a1")
    at.add_argument("--why", help="required unless --clear; what settles it — a decision, an intent, a system that no "
                                  "longer exists to be queried. Recorded in the entry")
    only_arg(at)
    at.add_argument("--by", metavar="NAME",
                    help="who ruled (default: git config user.name). A human, never a "
                         "session: a signature says a check was re-run, an assertion says "
                         "a person decided")
    at.add_argument("--clear", action="store_true",
                    help="lift the assertion and hand the header back to the tally")

    sr = sub.add_parser("set-repo", help="name the checkout an existing answer's checks run in")
    sr.add_argument("slug", help="entry path, for example tech/example")
    sr.add_argument("answer", help="answer id within the entry, for example a1")
    sr.add_argument("repo", help="the repo name (for example widgets); on the shared ledger "
                                 "a name, never a machine path")
    sr.add_argument("--force", action="store_true",
                    help="file a machine-path Repo: on a shared answer anyway")

    sv = sub.add_parser("save", help="lint --fix, stage every entry, commit, push — per ledger")
    sv.add_argument("-m", "--message", help="commit message (default: derived from what changed)")
    sv.add_argument("--no-push", action="store_true", help="commit only, even if a remote exists")
    sv.add_argument("--lint-detail", dest="lint_detail", action="store_true",
                    help="print every lint finding inline instead of the tally; "
                         f"default is a one-line count by tag, `{CATALOG.command('lint')}` for the rest")
    only_arg(sv)

    ru = sub.add_parser("rules", help="print each ledger's WHAT-BELONGS.txt, the rules for "
                                      "what it holds")
    ru.add_argument("--init", action="store_true",
                    help="seed the plugin's default into a ledger that has none; never "
                         "overwrites an existing file")
    only_arg(ru)

    cl = sub.add_parser("cleanup", help="remove stale or weak entries, when a person asks: "
                                        "start, remove, finish")
    steps = cl.add_subparsers(dest="step", required=True)
    start = steps.add_parser("start", help="tag each ledger and write the entries in scope to a "
                                           "review file")
    start.add_argument("--all", action="store_true",
                       help="take every entry, not only those added or changed since the last "
                            "finished cleanup")
    remove = steps.add_parser("remove", help="remove local entries with two `remove` verdicts, one "
                                             "commit per group; needs an open `cleanup start`")
    remove.add_argument("--plan", required=True, type=caller_path, metavar="FILE",
                        help="one line per entry: group<TAB>slug<TAB>verdict<TAB>verdict; group "
                             "is [a-z0-9-]; both verdicts must be `remove`")
    steps.add_parser("finish", help="move each ledger's marker to the commit `cleanup start` "
                                    "tagged")
    for name, step in steps.choices.items():
        step.set_defaults(cmd=f"cleanup {name}")

    rs = sub.add_parser("resolve-roots", help="print where each ledger is and whether it exists")
    rs.add_argument("--json", action="store_true", help="machine-readable, for setup")

    au = sub.add_parser("audit", help="Evidence lines that name an absolute or ~ path "
                                      "(tool caches and system dirs excepted); --json dumps "
                                      "every answer for review")
    au.add_argument("--json", action="store_true",
                    help="dump every answer (question, claim, check) uncategorised, for a "
                         "reader to judge which ledger it belongs in")
    au.add_argument("--filter", help="only slugs/questions containing this text")
    only_arg(au)

    dr = sub.add_parser("doctor", help="check python, git, config and both roots")
    dr.add_argument("--json", action="store_true", help=argparse.SUPPRESS)

    sub.add_parser("selftest", help="verify the confidence and hash constants")
    add_mode_flags(p)
    return p


def _dispatch(args) -> int:
    args.prog = CATALOG.display_prog()
    args.context = InvocationContext.from_environment(
        host=args.host, session_id=args.session_id)
    # Both run before any root has to exist: selftest checks arithmetic, and
    # resolve-roots reports on roots that setup has not created yet.
    if args.cmd == "selftest":
        return cmd_selftest(args, None) or 0
    if args.cmd == "resolve-roots":
        return cmd_resolve_roots(args) or 0
    if args.cmd == "doctor":
        return cmd_doctor(args) or 0

    args.ledgers = open_ledgers(args.root, args.local_root,
                                only=getattr(args, "only", None), context=args.context,
                                deputy_override=args.deputy_root,
                                with_deputy=getattr(args, "deputy", False)
                                or args.cmd.startswith("cleanup "))
    fn = {"deputy-index": cmd_deputy_index, "deputy-preference": cmd_deputy_preference,
          "resolve": cmd_resolve, "new": cmd_new, "rival": cmd_rival, "hash": cmd_hash,
          "show": cmd_show, "list": cmd_list,
          "sign": cmd_sign, "refute": cmd_refute, "promote": cmd_promote, "lint": cmd_lint,
          "save": cmd_save, "audit": cmd_audit, "set-repo": cmd_set_repo,
          "add-evidence": cmd_add_evidence, "vote": cmd_vote, "assert": cmd_assert,
          "rules": cmd_rules, "cleanup start": cmd_cleanup_start,
          "cleanup remove": cmd_cleanup_remove, "cleanup finish": cmd_cleanup_finish}[args.cmd]
    # A slug names exactly one entry, so the ledger that holds it is a lookup and
    # never a flag. Only `new` — where the entry does not exist yet — has to be
    # told, which is why that is the one command carrying --shared/--local.
    if args.cmd in SLUG_ADDRESSED:
        root = locate(args.ledgers, args.slug).root
    else:
        root = args.ledgers[0].root
    code = fn(args, root) or 0
    if code == 0 and args.cmd in SAVE_NEXT:
        deputy_write = getattr(args, "deputy", False) or getattr(args, "only", None) == DEPUTY
        scope = f" --only {DEPUTY}" if deputy_write else ""
        save = "save"
        if deputy_write and args.deputy_root:
            deputy_root = next(lg.root for lg in args.ledgers if lg.kind == DEPUTY)
            save = f"--deputy-root={shlex.quote(str(deputy_root))} {save}"
        print(f"next: {CATALOG.command(save)}{scope}")
    return code


def main():
    run(build_parser(), CATALOG, lambda a: a.cmd,
        dispatch=lambda a: sys.exit(_dispatch(a)))


if __name__ == "__main__":
    main()
