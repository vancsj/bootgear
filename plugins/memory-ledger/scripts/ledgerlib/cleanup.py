"""`cleanup`: the mechanical steps of a ledger cleanup that a person starts.

`start` tags each ledger and writes the entries in scope to a review file.
`remove` takes a plan with two verdicts per entry. It removes from the local
ledger only, one commit per group. `finish` moves the marker. The marker is a git
tag, so there is no state file. Nothing here pushes.
"""
from __future__ import annotations

import datetime
import os
import re
import shlex
import tempfile
from pathlib import Path

from bootgear_cli.clikit import refuse

from .config import Ledger, pick
from .constants import LOCAL
from .gitops import _git
from .rules import RULES_FILE, default_path, default_text, rules_path, rules_problem
from .store import Entry, load_entries

_START = "cleanup-start"
_DONE = "cleanup-done"
_GROUP = re.compile(r"[a-z0-9-]+")
_SHOWN_PER_GROUP = 5
_CHANGED = "new or changed since cleanup start"


def _command(args, rest: str) -> str:
    """A runnable ledger command that keeps the root flags of this call."""
    roots = {"root": args.root, "local-root": args.local_root, "deputy-root": args.deputy_root}
    flags = [f"--{name}={shlex.quote(str(value))}" for name, value in roots.items() if value]
    return " ".join([args.prog, *flags, rest])


def _rel(entry: Entry) -> str:
    return entry.path.relative_to(entry.root).as_posix()


def _is_charter(entry: Entry) -> bool:
    return entry.path.name == "_about.md"


def _has_commit(root: Path) -> bool:
    return ((root / ".git").exists()
            and _git(root, "rev-parse", "--quiet", "--verify", "HEAD", check=False).returncode == 0)


def _tags(root: Path, prefix: str) -> dict[str, str]:
    """{time: tag name}; the times sort in the order the tags were made."""
    return {name.split("/", 1)[1]: name for name in _git(root, "tag", "-l", f"{prefix}/*").stdout.split()}


def _tag(root: Path, prefix: str, commit: str = "HEAD") -> None:
    now = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    _git(root, "-c", "tag.gpgSign=false", "tag", f"{prefix}/{now}", commit)


def _open_start(root: Path) -> str | None:
    """The newest start tag, when no finished cleanup follows it."""
    if not _has_commit(root):
        return None
    started, done = _tags(root, _START), _tags(root, _DONE)
    newest = max(started, default=None)
    if newest is None or any(time > newest for time in done):
        return None
    return started[newest]


def _changed(root: Path, ref: str, paths: list[str]) -> set[str]:
    """The `paths` that are not in `ref`, or whose content differs from it."""
    if not paths:
        return set()
    rows = _git(root, "ls-tree", "-r", "-z", ref).stdout.split("\0")
    known = {path: meta.split()[2] for meta, _, path in (row.partition("\t") for row in rows if row)}
    hashes = _git(root, "hash-object", "--", *paths).stdout.split()
    return {path for path, digest in zip(paths, hashes, strict=True) if known.get(path) != digest}


# ---------------------------------------------------------------------------
# start


def _print_rules(lg: Ledger) -> None:
    path, default = rules_path(lg.root), default_path(lg.kind)
    why = rules_problem(path)
    if why or not path.is_file():
        print(f"RULES    {lg.kind}  {default}  (shipped default: the ledger's {RULES_FILE} "
              f"{why or 'is missing'})")
        return
    print(f"RULES    {lg.kind}  {path}")
    if path.read_text(encoding="utf-8") != default_text(lg.kind):
        print(f"WARN     {lg.kind} rules differ from the default {default}")


def _review_lines(kind: str, entry: Entry):
    yield f"## {kind} {entry.slug}"
    yield f"Q: {entry.question}"
    if entry.redirect:
        yield f"USE: {entry.redirect}"
    for answer in entry.answers:
        mark = " (asserted)" if answer.asserted else ""
        yield f"{answer.aid}{mark}: {answer.claim}"
        yield from (line for line in (answer.ref, answer.repo, *answer.evidences) if line)
    yield ""


def _is_empty(root: Path) -> bool:
    """No commit, rule file or entry: `start` skips the ledger and there is nothing to mark."""
    return not (_has_commit(root) or rules_path(root).is_file() or any(root.rglob("*.md")))


def cmd_cleanup_start(args, root):
    review: list[str] = []
    in_scope = 0
    started: list[str] = []
    saves: list[str] = []
    for lg in args.ledgers:
        if _is_empty(lg.root):
            print(f"SKIP     {lg.kind}  empty, nothing to clean")
            continue
        if not _has_commit(lg.root):
            saves.append(_command(args, f"save --only {lg.kind} --no-push"))
            print(f"SKIP     {lg.kind}  no commit yet — run: {saves[-1]}")
            continue
        entries = [e for e in load_entries(lg.root, lg.kind) if not _is_charter(e)]
        done = _tags(lg.root, _DONE)
        if args.all:
            scope, why = entries, "all entries (--all)"
        elif not done:
            scope, why = entries, "no finished cleanup"
        else:
            changed = _changed(lg.root, done[max(done)], [_rel(e) for e in entries])
            scope, why = [e for e in entries if _rel(e) in changed], "since the last finished cleanup"
        _tag(lg.root, _START)
        started.append(lg.kind)
        print(f"LEDGER   {lg.kind}  {lg.root}")
        _print_rules(lg)
        print(f"SCOPE    {lg.kind}  {len(scope)} of {len(entries)} entries, {why}")
        in_scope += len(scope)
        for entry in scope:
            review.extend(_review_lines(lg.kind, entry))

    finish = _command(args, "cleanup finish")
    again = _command(args, "cleanup start" + (" --all" if args.all else ""))
    if not started:
        print(f"next: {', then '.join([*saves, again])}" if saves else "next: nothing to clean")
        return 0
    handle, name = tempfile.mkstemp(prefix="ledger-cleanup-", suffix=".md")
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        out.write("".join(f"{line}\n" for line in review))
    print(f"REVIEW   {name}  ({in_scope} entries)")
    if saves:
        print(f"next: {', then '.join([*saves, again])}")
    elif not in_scope:
        print(f"next: no entry to judge — run {finish}")
    elif LOCAL in started:
        plan = _command(args, "cleanup remove --plan <plan-file>")
        print(f"next: get two independent verdicts for each entry in the review file, then {plan}")
    else:
        print(f"next: get two independent verdicts for each entry, propose the removals, then {finish}")
    return 0


# ---------------------------------------------------------------------------
# remove


def _read_plan(path: Path, entries: dict[str, Entry]) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """{slug: group} and every problem in the plan."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        refuse(f"cleanup remove refused: cannot read the plan {path}: {exc}")
    planned: dict[str, str] = {}
    problems: list[tuple[str, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        fields = [field.strip() for field in line.split("\t")]
        if len(fields) != 4:
            problems.append(("bad line", f"line {number}: use group<TAB>slug<TAB>verdict<TAB>verdict"))
            continue
        group, slug, *verdicts = fields
        if not _GROUP.fullmatch(group):
            problems.append(("bad group name", f"line {number}: `{group}` — use [a-z0-9-]"))
        if slug not in entries:
            problems.append(("not a local entry", f"line {number}: {slug}"))
        if verdicts != ["remove", "remove"]:
            problems.append(("not two `remove` verdicts", f"line {number}: {slug} has {', '.join(verdicts)}"))
        if slug in planned:
            problems.append(("listed twice", f"line {number}: {slug}"))
        planned[slug] = group
    return planned, problems


def _leaves(entry: Entry, leaving: set[str], entries: dict[str, Entry], changed: set[str]) -> bool:
    """Whether this local entry, or charter, goes when the `leaving` entries go.

    A charter goes only with the last entry below its folder, and only when the
    start tag holds it as it is now.
    """
    if not _is_charter(entry):
        return entry.slug in leaving
    folder = entry.slug.rpartition("/")[0]
    below = [s for s in entries if folder and s.startswith(f"{folder}/")]
    return bool(below) and leaving.issuperset(below) and _rel(entry) not in changed


def _kept(args, local: Ledger, entries: dict[str, Entry], planned: dict[str, str], start: str) -> dict[str, str]:
    """{slug: reason} for the planned entries that stay."""
    texts = [(lg.kind, e, "\n".join(e.lines)) for lg in args.ledgers for e in load_entries(lg.root, lg.kind)]
    charters = [_rel(e) for _, e, _ in texts if _is_charter(e) and e.root == local.root]
    changed = _changed(local.root, start, [*(_rel(entries[slug]) for slug in planned), *charters])
    kept: dict[str, str] = {}
    for slug in planned:
        if _rel(entries[slug]) in changed:
            kept[slug] = _CHANGED
        elif any(answer.asserted for answer in entries[slug].answers):
            kept[slug] = "asserted"
        else:
            cite = re.compile(rf"ledger:{re.escape(slug)}(?![\w/-])")
            for kind, entry, text in texts:
                if (kind, entry.slug) != (LOCAL, slug) and cite.search(text):
                    also = " (also in the plan)" if kind == LOCAL and entry.slug in planned else ""
                    kept[slug] = f"cited by {kind} {entry.slug}{also}"
                    break
    # A kept entry is a staying entry, so its links and redirects keep more entries.
    while True:
        leaving = set(planned) - set(kept)
        found = False
        for kind, entry, text in texts:
            if kind == LOCAL and _leaves(entry, leaving, entries, changed):
                continue
            for slug in leaving - set(kept):
                if f"[[{slug}]]" in text or entry.redirect == slug:
                    kept[slug] = f"linked by {kind} {entry.slug}"
                    found = True
        if not found:
            return kept


def _empty_charters(root: Path, removed: list[str]) -> list[str]:
    """Charters of the folders above `removed` that have no entry left below them."""
    folders = {folder for path in removed for folder in Path(path).parents if folder != Path()}
    staying = [Path(_rel(e)) for e in load_entries(root) if not _is_charter(e)]
    return [(folder / "_about.md").as_posix()
            for folder in sorted(folders, key=lambda f: (-len(f.parts), f.as_posix()))
            if (root / folder / "_about.md").is_file() and not any(folder in path.parents for path in staying)]


def cmd_cleanup_remove(args, root):
    local = pick(args.ledgers, LOCAL, args.context)
    entries = {e.slug: e for e in load_entries(local.root, LOCAL) if not _is_charter(e)}
    start = _open_start(local.root)
    planned, problems = _read_plan(args.plan, entries)
    if start is None:
        hint = f"{local.root} has no open start tag; run {_command(args, 'cleanup start')} first"
        problems.insert(0, ("no open cleanup", hint))
    if problems or start is None:
        refuse("cleanup remove refused; nothing changed", problems)

    kept = _kept(args, local, entries, planned, start)
    for slug, reason in kept.items():
        print(f"KEPT     {slug}  {reason}")
    groups: dict[str, list[str]] = {}
    for slug, group in planned.items():
        if slug not in kept:
            groups.setdefault(group, []).append(slug)

    kept_charters: set[str] = set()
    for group, slugs in groups.items():
        paths = [_rel(entries[slug]) for slug in slugs]
        _git(local.root, "--literal-pathspecs", "rm", "--quiet", "--", *paths)
        charters = _empty_charters(local.root, paths)
        # A charter the start tag does not hold as it is now cannot be restored from it.
        changed = _changed(local.root, start, charters)
        for path in sorted(changed - kept_charters):
            print(f"KEPT     {path.removesuffix('.md')}  {_CHANGED}")
        kept_charters |= changed
        charters = [path for path in charters if path not in changed]
        if charters:
            _git(local.root, "--literal-pathspecs", "rm", "--quiet", "--", *charters)

        count = f"{len(slugs)} {'entry' if len(slugs) == 1 else 'entries'}"
        body = "\n".join(f"- {path.removesuffix('.md')}" for path in [*paths, *charters])
        done = _git(local.root, "--literal-pathspecs", "commit", "--quiet",
                    "-m", f"Clean up {group}: remove {count}\n\n{body}", "--", *paths, *charters,
                    check=False)
        if done.returncode:
            _git(local.root, "--literal-pathspecs", "checkout", "--quiet", "HEAD", "--", *paths, *charters)
            refuse(f"cleanup remove: commit failed, group {group} restored: {done.stderr.strip()}")
        commit = _git(local.root, "rev-parse", "--short", "HEAD").stdout.strip()

        more = f" (+{len(slugs) - _SHOWN_PER_GROUP} more)" if len(slugs) > _SHOWN_PER_GROUP else ""
        print(f"REMOVED  {group}  {count}, commit {commit}")
        print(f"  {', '.join(slugs[:_SHOWN_PER_GROUP])}{more}")
        if charters:
            print(f"  folder charters: {', '.join(path.removesuffix('.md') for path in charters)}")
        print(f"  restore: git -C {shlex.quote(str(local.root))} revert --no-edit {commit}")

    print(f"removed {len(planned) - len(kept)}, kept {len(kept)}")
    print(f"next: {_command(args, 'lint')}, then {_command(args, 'cleanup finish')}")
    return 0


# ---------------------------------------------------------------------------
# finish


def cmd_cleanup_finish(args, root):
    open_starts = [(lg, tag) for lg in args.ledgers if (tag := _open_start(lg.root))]
    if not open_starts and all(_is_empty(lg.root) for lg in args.ledgers):
        print("DONE     every ledger is empty, nothing to mark")
    elif not open_starts:
        refuse("cleanup finish refused: no open cleanup",
               [("no open cleanup", f"run {_command(args, 'cleanup start')} first")])
    for lg, tag in open_starts:
        _tag(lg.root, _DONE, tag)
        print(f"DONE     {lg.kind}  the next cleanup takes the changes since {tag}")
    return 0
