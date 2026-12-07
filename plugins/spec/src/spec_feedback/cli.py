"""Intake, observation store, invariant lock and independent coverage through public commands."""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn, TypeGuard

from bootgear_cli.clikit import Catalog, add_help_examples, current_program, session_id
from bootgear_cli.gear import resolve_command

from spec_feedback import store

PROGRAM = current_program("spec", "spec-feedback")
COMMANDS = "settings, intake, gate, file, close, invariants lock, invariants check, impl-gate"
EXAMPLES = {
    "settings": f"{PROGRAM} settings --task-folder <folder> --json",
    "intake": (f"{PROGRAM} intake --task-folder <folder> --observations <file> "
               "--destination spec-review"),
    "gate": (f"{PROGRAM} gate --task-folder <folder> --slate <slate> --converge-dir <dir> "
            "--observations <file> --checks <file>"),
    "file": f"{PROGRAM} file --task-folder <folder> --id <id> --evidence-path <raw file>",
    "close": (f"{PROGRAM} close --task-folder <folder> --id <id> --disposition reviewed "
              "--evidence-ref <ref> --slate <slate> --converge-dir <dir> --checks <file>"),
    "invariants lock": f"{PROGRAM} invariants lock --task-folder <folder>",
    "invariants check": f"{PROGRAM} invariants check --task-folder <folder>",
    "impl-gate": f"{PROGRAM} impl-gate --task-folder <folder>",
}
DISPOSITIONS = ("reviewed", "deferred", "rejected")
OBSERVATION_FIELDS = {"id", "evidence_paths"}
CHECK_FIELDS = {"id", "state", "evidence_refs", "disposition", "claim_ids"}


class Unavailable(Exception):
    pass


class UsageError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise UsageError(message)


def _text(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value.strip())


def _identifier(value: Any, where: str, problems: list[str]) -> TypeGuard[str]:
    if not _text(value) or value.startswith("-") or "\n" in value or "\r" in value:
        problems.append(f"{where} must be nonempty text without an option prefix or line break")
        return False
    return True


def _path(value: Any, where: str, problems: list[str], *, absolute: bool = False) -> Path | None:
    if not _identifier(value, where, problems):
        return None
    path = Path(value).expanduser()
    if absolute and not path.is_absolute():
        problems.append(f"{where} must be an absolute path")
        return None
    if not path.is_absolute():
        path = Path(os.environ.get("GEAR_CALLER_CWD", os.getcwd())) / path
    try:
        return path.resolve()
    except (OSError, RuntimeError) as exc:
        problems.append(f"{where}: {exc}")
        return None


def _read(path: Path | None, where: str, problems: list[str]) -> Any:
    if path is None:
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, UnicodeError, ValueError) as exc:
        problems.append(f"{where} {path}: {exc}")
        return None


def _fields(value: dict[str, Any], expected: set[str], where: str, problems: list[str]) -> None:
    problems.extend(f"{where}: missing {key}" for key in sorted(expected - value.keys()))
    problems.extend(f"{where}: unknown field {key}" for key in sorted(value.keys() - expected))


def _entries(value: Any, key: str, fields: set[str], problems: list[str]) -> list[dict[str, Any]]:
    if not isinstance(value, dict):
        problems.append(f"{key}: expected an object")
        return []
    _fields(value, {key, "slate"} if key == "checks" else {key}, key, problems)
    rows = value.get(key)
    if not isinstance(rows, list):
        problems.append(f"{key}: expected an array")
        return []
    result = []
    seen: set[str] = set()
    singular = "observation" if key == "observations" else "check"
    for index, row in enumerate(rows):
        where = f"{singular}[{index}]"
        if not isinstance(row, dict):
            problems.append(f"{where}: expected an object")
            continue
        cid = row.get("id")
        if _identifier(cid, f"{where}.id", problems):
            where = f"{singular} {cid}"
            if cid in seen:
                problems.append(f"duplicate {singular} {cid}")
            seen.add(cid)
        _fields(row, fields, where, problems)
        result.append(row)
    return result


def _readable(path: Path | None, where: str, problems: list[str]) -> None:
    if path is None:
        return
    try:
        with path.open("rb") as stream:
            stream.read(1)
    except OSError as exc:
        problems.append(f"{where} {path}: {exc}")


def _observations(path: Path | None, problems: list[str]) -> list[dict[str, Any]]:
    rows = _entries(_read(path, "observations", problems), "observations", OBSERVATION_FIELDS, problems)
    for index, row in enumerate(rows):
        where = f"observation {row.get('id', index)}.evidence_paths"
        paths = row.get("evidence_paths")
        if not isinstance(paths, list) or not paths:
            problems.append(f"{where} must be a nonempty array")
            continue
        for item in paths:
            _readable(_path(item, where, problems), where, problems)
    return rows


def _strings(value: Any, where: str, problems: list[str], *, nonempty: bool = False) -> list[str]:
    if not isinstance(value, list) or (nonempty and not value):
        problems.append(f"{where} must be {'a nonempty' if nonempty else 'an'} array")
        return []
    for index, item in enumerate(value):
        if not _text(item):
            problems.append(f"{where}[{index}] must be nonempty text")
    return [item for item in value if _text(item)]


def _check_row(row: dict[str, Any], where: str, problems: list[str]) -> None:
    state = row.get("state")
    if state not in ("checked", "unassessed"):
        problems.append(f"{where}.state must be checked or unassessed")
    elif state == "unassessed":
        problems.append(f"{where}: unassessed observation")
    _strings(row.get("evidence_refs"), f"{where}.evidence_refs", problems, nonempty=state == "checked")
    if not isinstance(row.get("disposition"), str) or (state == "checked" and not _text(row.get("disposition"))):
        problems.append(f"{where}.disposition must be {'nonempty ' if state == 'checked' else ''}text")
    for claim in _strings(row.get("claim_ids"), f"{where}.claim_ids", problems):
        _identifier(claim, f"{where}.claim_ids", problems)


def _checks(path: Path | None, slate: str, observations: list[dict[str, Any]],
            problems: list[str]) -> list[dict[str, Any]]:
    value = _read(path, "checks", problems)
    rows = _entries(value, "checks", CHECK_FIELDS, problems)
    if isinstance(value, dict) and value.get("slate") != slate:
        problems.append(f"checks slate {value.get('slate')!r} does not match current slate {slate!r}")
    known = {row["id"] for row in observations if isinstance(row.get("id"), str)}
    assessed: set[str] = set()
    for index, row in enumerate(rows):
        cid = row.get("id")
        where = f"check {cid if isinstance(cid, str) else index}"
        if isinstance(cid, str):
            assessed.add(cid)
            if cid not in known:
                problems.append(f"{where}: unknown observation {cid}")
        _check_row(row, where, problems)
    problems.extend(f"{cid}: missing check" for cid in sorted(known - assessed))
    return rows


def _row_checks(path: Path | None, slate: str, row_id: str, problems: list[str]) -> list[dict[str, Any]]:
    """Validate the checks file for one row: the file is for the slate and has a check for the row."""
    value = _read(path, "checks", problems)
    rows = _entries(value, "checks", CHECK_FIELDS, problems)
    if isinstance(value, dict) and value.get("slate") != slate:
        problems.append(f"checks slate {value.get('slate')!r} does not match current slate {slate!r}")
    mine = [row for row in rows if row.get("id") == row_id]
    if not mine:
        problems.append(f"{row_id}: missing check")
    for row in mine:
        _check_row(row, f"check {row_id}", problems)
    return mine


def _command(name: str) -> list[str]:
    return resolve_command(name) or [shutil.which(name) or name]


def _public(name: str, argv: list[str], *, gate: bool = False) -> dict[str, Any]:
    try:
        result = subprocess.run([*_command(name), *argv], capture_output=True, text=True, check=False)
    except OSError as exc:
        raise Unavailable(f"{name} public command: {exc}") from exc
    try:
        value = json.loads(result.stdout)
    except ValueError as exc:
        diagnostic = result.stderr.strip() or result.stdout.strip() or str(exc)
        raise Unavailable(f"{name} public command returned no JSON handback (exit {result.returncode}): {diagnostic}") from exc
    if not isinstance(value, dict):
        raise Unavailable(f"{name} public command returned a non-object handback: {result.stdout.strip()}")
    if value.get("outcome") == "unavailable":
        raise Unavailable(f"{name} public command: {value.get('diagnostic') or result.stderr.strip() or value}")
    if result.returncode != 0 and not (gate and value.get("ok") is False):
        diagnostic = value.get("diagnostic") or value.get("problems") or result.stderr.strip() or value
        raise Unavailable(f"{name} public command failed (exit {result.returncode}): {diagnostic}")
    return value


def _converge(slate: str, directory: Path, checks: list[dict[str, Any]], problems: list[str]) -> dict[str, Any]:
    status = _public("converge", ["status", slate, "--dir", str(directory), "--json"])
    claims = status.get("claims")
    if status.get("slate") != slate or not isinstance(claims, list):
        raise Unavailable(f"converge status returned incomplete current-slate claims: {status}")
    if any(not isinstance(row, dict) or not _text(row.get("id")) for row in claims):
        raise Unavailable(f"converge status returned invalid current-slate claim entries: {status}")
    known = {row["id"] for row in claims}
    for row in checks:
        for claim in row.get("claim_ids", []) if isinstance(row.get("claim_ids"), list) else []:
            if isinstance(claim, str) and claim not in known:
                problems.append(f"check {row.get('id')}: unknown current-slate claim {claim}")
    gate = _public("converge", ["gate", slate, "--dir", str(directory), "--json"], gate=True)
    if gate.get("slate") != slate or not isinstance(gate.get("ok"), bool):
        raise Unavailable(f"converge gate returned no gate result: {gate}")
    if not gate["ok"]:
        failures = gate.get("problems")
        problems.extend(failures if isinstance(failures, list) and failures else ["converge gate has incomplete work"])
    return gate


def _base(task: Path | None) -> dict[str, Any]:
    return {"task_folder": str(task) if task else None,
            "requirements_path": str(task / "requirements.md") if task else None,
            "design_path": str(task / "design.md") if task and (task / "design.md").is_file() else None}


def cmd_settings(args: argparse.Namespace) -> dict[str, Any]:
    problems: list[str] = []
    task = _path(args.task_folder, "task_folder", problems) if args.task_folder else None
    return {**_base(task), "outcome": "refused" if problems else "ready", "problems": problems,
            "layout": {"requirements": "requirements.md", "design": "design.md (optional)",
                       "observation_store": store.STORE_FILE, "invariants_lock": store.LOCK_FILE},
            "schemas": {"observations": {"observations": [{"id": "<id>", "evidence_paths": ["<raw file>"]}]},
                        "checks": {"slate": "<current-slate>", "checks": [{"id": "<id>", "state": "checked|unassessed",
                            "evidence_refs": ["<independent evidence>"], "disposition": "<required behaviour>", "claim_ids": []}]}},
            "commands": EXAMPLES, "outcomes": ["ready", "passed", "refused", "unavailable"],
            "capabilities": {name: _command_status(name)
                             for name in ("self-review", "converge")},
            "next": f"Caller: supply the raw observations to {PROGRAM} intake, or supply independent checks to gate."}


def _command_status(name: str) -> dict[str, Any]:
    command = _command(name)
    available = shutil.which(command[0]) is not None
    return {"command": shlex.join(command), "available": available,
            "diagnostic": None if available else f"Executable lookup found no {name} public command"}


def cmd_intake(args: argparse.Namespace) -> dict[str, Any]:
    problems: list[str] = []
    task = _path(args.task_folder, "task_folder", problems)
    observations_path = _path(args.observations, "observations", problems)
    _observations(observations_path, problems)
    data = {**_base(task), "observations_path": str(observations_path) if observations_path else None,
            "destination": args.destination, "checkpoints": []}
    if task and task.exists() and not task.is_dir():
        problems.append(f"task_folder is not a directory: {task}")
    if not problems and task:
        history = _public("self-review", ["status", "--task-folder", str(task), "--stage", "spec", "--json"])
        checkpoints = history.get("checkpoints")
        if not isinstance(checkpoints, list) or not isinstance(history.get("record_exists"), bool):
            raise Unavailable(f"self-review status returned incomplete checkpoint history: {history}")
        data["checkpoints"] = checkpoints
        requirements = task / "requirements.md"
        design = task / "design.md"
        for path in (requirements, design):
            if path.exists():
                try:
                    path.read_text()
                except (OSError, UnicodeError) as exc:
                    problems.append(f"primary artifact {path}: {exc}")
        expected = "spec-review" if requirements.is_file() else "spec"
        if not requirements.is_file() and design.exists():
            problems.append("design exists without requirements; recover the incomplete package")
        if not requirements.is_file() and checkpoints:
            problems.append("requirements missing after a spec checkpoint; recover the same package")
        if args.destination != expected:
            problems.append(f"destination must be {expected}; got {args.destination}")
    limit_only = False
    if args.store_limit_reached and task and not problems:
        run = _run(problems)
        rows = _store_call(lambda: store.load_rows(task), problems)
        if run and rows is not None and store.run_count(rows, run) < store.RUN_LIMIT:
            problems.append(f"store limit not reached: {store.run_count(rows, run)} of "
                            f"{store.RUN_LIMIT} observations filed for this run")
            limit_only = True
    return {**data, "outcome": "refused" if problems else "ready", "problems": problems,
            "next": ("Caller: handle each stop inside impl and retry when the store limit is reached."
                     if limit_only else "Caller: correct the reported inputs and retry intake.") if problems else
                    f"Caller: hand the same task folder and raw observations to {args.destination}."}


def cmd_gate(args: argparse.Namespace) -> dict[str, Any]:
    problems: list[str] = []
    task = _path(args.task_folder, "task_folder", problems)
    directory = _path(args.converge_dir, "converge_dir", problems, absolute=True)
    observations_path = _path(args.observations, "observations", problems)
    checks_path = _path(args.checks, "checks", problems)
    valid_slate = _identifier(args.slate, "slate", problems)
    observations = _observations(observations_path, problems)
    checks = _checks(checks_path, args.slate, observations, problems)
    data = {**_base(task), "slate": args.slate, "converge_dir": str(directory) if directory else None,
            "observations_path": str(observations_path) if observations_path else None,
            "checks_path": str(checks_path) if checks_path else None, "checks": checks, "converge": None}
    if directory and valid_slate:
        data["converge"] = _converge(args.slate, directory, checks, problems)
    return {**data, "outcome": "refused" if problems else "passed", "problems": problems,
            "next": "Caller: retain the gaps, obtain independent checks, and complete normal converge work before retrying." if problems else
                    "Caller: link the independent dispositions to private todos, then resume the bound workflow within its scope."}


def _run(problems: list[str]) -> str | None:
    run = session_id()
    if not run or run.startswith("-"):
        problems.append("run ID missing: the host session variable is not set")
        return None
    return run


def _store_call(function: Callable[[], Any], problems: list[str]) -> Any:
    try:
        return function()
    except store.StoreError as exc:
        if exc.unavailable:
            raise Unavailable(str(exc)) from exc
        problems.extend(exc.problems)
        return None


def _task_dir(value: str, problems: list[str]) -> Path | None:
    task = _path(value, "task_folder", problems)
    if task is not None and not task.is_dir():
        problems.append(f"task_folder is not a directory: {task}")
        return None
    return task


def _done(data: dict[str, Any], problems: list[str], result: str,
          next_ok: str, next_refused: str, outcome: str = "passed") -> dict[str, Any]:
    refused = bool(problems)
    return {**data, "outcome": "refused" if refused else outcome, "problems": problems,
            "result": f"refused; no state changed ({len(problems)} problem(s))" if refused else result,
            "next": next_refused if refused else next_ok}


def cmd_file(args: argparse.Namespace) -> dict[str, Any]:
    problems: list[str] = []
    task = _task_dir(args.task_folder, problems)
    run = _run(problems)
    oid = args.id if _identifier(args.id, "id", problems) else None
    paths = []
    for item in args.evidence_path:
        where = f"observation {args.id}.evidence_paths"
        evidence = _path(item, where, problems)
        _readable(evidence, where, problems)
        if evidence is not None:
            paths.append(str(evidence))
    data = {"task_folder": str(task) if task else None, "id": args.id, "run": run}
    if task and run and oid and not problems:
        def add() -> None:
            with store.locked(task):
                rows = store.load_rows(task)
                if any(row["id"] == oid for row in rows):
                    problems.append(f"observation {oid} is already in the store")
                elif store.run_count(rows, run) >= store.RUN_LIMIT:
                    problems.append(f"run {run} already filed {store.RUN_LIMIT} observations; "
                                    f"the limit is {store.RUN_LIMIT}")
                else:
                    rows.append({"id": oid, "run": run, "evidence_paths": paths, "status": "open"})
                    store.save_rows(task, rows)
        _store_call(add, problems)
    return _done(
        data, problems, f"observation {args.id} filed as open for run {run}",
        f"Caller: revise the spec and review the revision with converge, then run {PROGRAM} close "
        f"--id {args.id} --disposition <reviewed|deferred|rejected> --evidence-ref <ref> "
        "--slate <slate> --converge-dir <dir> --checks <file>.",
        "Caller: correct the reported problems and retry file. The store is unchanged.", "ready")


def cmd_close(args: argparse.Namespace) -> dict[str, Any]:
    problems: list[str] = []
    task = _task_dir(args.task_folder, problems)
    directory = _path(args.converge_dir, "converge_dir", problems, absolute=True)
    checks_path = _path(args.checks, "checks", problems)
    valid_slate = _identifier(args.slate, "slate", problems)
    oid = args.id if _identifier(args.id, "id", problems) else None
    if not _text(args.evidence_ref) or "\n" in args.evidence_ref or "\r" in args.evidence_ref:
        problems.append("evidence_ref must be one nonempty line")
    data = {"task_folder": str(task) if task else None, "id": args.id, "slate": args.slate,
            "disposition": args.disposition, "converge": None}
    if task and oid and not problems:
        def close() -> None:
            with store.locked(task):
                rows = store.load_rows(task)
                row = next((item for item in rows if item["id"] == oid), None)
                if row is None:
                    problems.append(f"observation {oid} is not in the store")
                elif row["status"] == "closed":
                    problems.append(f"observation {oid} is already closed")
                else:
                    for item in row["evidence_paths"]:
                        _readable(Path(item), f"observation {oid}.evidence_paths", problems)
                    checks = _row_checks(checks_path, args.slate, oid, problems)
                    if directory and valid_slate:
                        data["converge"] = _converge(args.slate, directory, checks, problems)
                if not problems and row is not None:
                    row.update(status="closed", disposition=args.disposition, slate=args.slate,
                               evidence_ref=args.evidence_ref.strip())
                    store.save_rows(task, rows)
        _store_call(close, problems)
    return _done(
        data, problems, f"observation {args.id} closed as {args.disposition}",
        f"Caller: resume the agent with the new spec revision. Run {PROGRAM} impl-gate before you leave impl.",
        "Caller: obtain independent checks for the slate and complete converge work, then retry close. "
        "The store is unchanged.")


def cmd_lock(args: argparse.Namespace) -> dict[str, Any]:
    problems: list[str] = []
    task = _task_dir(args.task_folder, problems)
    locked_sections: dict[str, str] = {}
    if task and not problems:
        _store_call(lambda: store.digests(task), problems)
    if task and not problems:
        def lock() -> None:
            with store.locked(task):
                locked_sections.update(store.write_lock(task))
        _store_call(lock, problems)
    data = {"task_folder": str(task) if task else None, "sections": sorted(locked_sections)}
    return _done(
        data, problems, "locked sections: " + ", ".join(store.HEADINGS),
        f"Caller: continue the work. Run {PROGRAM} invariants lock again only after the user approves a change.",
        "Caller: add the missing headings to requirements.md and retry the lock. No lock was written.", "ready")


def cmd_check(args: argparse.Namespace) -> dict[str, Any]:
    problems: list[str] = []
    task = _task_dir(args.task_folder, problems)
    if task and not problems:
        problems.extend(_store_call(lambda: store.lock_differences(task), problems) or [])
    return _done(
        {"task_folder": str(task) if task else None}, problems,
        "the invariants match the lock",
        "Caller: continue the work.",
        "Caller: restore the listed sections. To keep a change, ask the user, then run "
        f"{PROGRAM} invariants lock.")


def cmd_impl_gate(args: argparse.Namespace) -> dict[str, Any]:
    problems: list[str] = []
    task = _task_dir(args.task_folder, problems)
    if task and not problems:
        rows = _store_call(lambda: store.load_rows(task), problems) or []
        problems.extend(f"observation {row['id']} (run {row['run']}) is open"
                        for row in rows if row["status"] == "open")
        problems.extend(_store_call(lambda: store.lock_differences(task), problems) or [])
    return _done(
        {"task_folder": str(task) if task else None}, problems,
        "no observation is open and the invariants match the lock",
        "Caller: leave impl for the validation node.",
        f"Caller: close each open observation with {PROGRAM} close. Lock the invariants with "
        f"{PROGRAM} invariants lock, or restore the changed sections. Then retry impl-gate.")


def _parser() -> Parser:
    parser = Parser(prog=PROGRAM, allow_abbrev=False,
                    description="Validate spec feedback, keep blocking observations, lock invariants and gate impl.")
    subs = parser.add_subparsers(dest="command", required=True)
    inventory = ("intake", "gate")
    leaves = (
        (subs, "settings", cmd_settings, "Show the task layout, input schemas, and available helpers."),
        (subs, "intake", cmd_intake, "Validate raw observations and their destination for spec or spec-review."),
        (subs, "gate", cmd_gate, "Verify independent checks cover every observation and the review slate passes the Converge gate."),
        (subs, "file", cmd_file, "File one open blocking observation for the current run."),
        (subs, "close", cmd_close, "Close one observation with a disposition after independent checks and the Converge gate pass."),
        (subs, "impl-gate", cmd_impl_gate, "Pass when no observation is open and the invariants match the lock."),
    )
    group = subs.add_parser("invariants", allow_abbrev=False, help="Lock and check the Goal, Acceptance checks and Contracts text.",
                            description="Lock and check the Goal, Acceptance checks and Contracts text of requirements.md.")
    invariant_subs = group.add_subparsers(dest="invariants_command", required=True)
    nested = (
        (invariant_subs, "lock", cmd_lock, "Store a digest of the three locked sections of requirements.md."),
        (invariant_subs, "check", cmd_check, "Pass when the locked sections are unchanged."),
    )
    for owner, name, function, description in (*leaves, *nested):
        sub = owner.add_parser(name, allow_abbrev=False, help=description, description=description)
        sub.set_defaults(function=function)
        sub.add_argument("--task-folder", required=name != "settings", help="fixed task folder; contains requirements.md and optional design.md")
        output = sub.add_mutually_exclusive_group()
        output.add_argument("--json", action="store_true")
        output.add_argument("--prose", action="store_true")
        if name in inventory:
            sub.add_argument("--observations", required=True, help="JSON file: observations array with id and nonempty evidence_paths for each observation")
        if name == "intake":
            sub.add_argument("--destination", required=True, choices=("spec", "spec-review"), help="feedback destination permitted by the current machine")
            sub.add_argument("--store-limit-reached", action="store_true",
                             help="also fail below 5 observations filed for the current run")
        if name in ("file", "close"):
            sub.add_argument("--id", required=True, help="observation id")
        if name == "file":
            sub.add_argument("--evidence-path", required=True, action="append", help="raw evidence file; repeat for more")
        if name in ("gate", "close"):
            sub.add_argument("--slate", required=True, help="current independent review slate id")
            sub.add_argument("--converge-dir", required=True, help="directory containing the public review slate")
            sub.add_argument("--checks", required=True, help="JSON file with slate and checks; each check has id, state, evidence_refs, disposition, claim_ids")
            sub.epilog = ("Check state: checked or unassessed. checked requires evidence_refs and disposition.\n"
                          "Evidence paths must name existing files. Every observation needs a current independent check.")
        if name == "close":
            sub.add_argument("--disposition", required=True, choices=DISPOSITIONS,
                             help="reviewed: the revision is in the spec; deferred: evidence-ref is a todo reference; "
                                  "rejected: evidence-ref is a one-line reason")
            sub.add_argument("--evidence-ref", required=True, help="revision, todo reference or one-line reason")
    add_help_examples(parser, Catalog(prog=PROGRAM, examples={
        name: example.removeprefix(PROGRAM + " ") for name, example in EXAMPLES.items()
    }))
    return parser


def _example_key(argv: list[str]) -> str:
    if argv and argv[0] == "invariants":
        key = " ".join(argv[:2])
        return key if key in EXAMPLES else "invariants lock"
    return argv[0] if argv and argv[0] in EXAMPLES else "settings"


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command = _example_key(argv)
    json_mode = "--json" in argv or ("--prose" not in argv and os.environ.get("BOOTGEAR_OUTPUT") == "json")
    try:
        args = _parser().parse_args(argv)
        data = args.function(args)
    except UsageError as exc:
        data = {"outcome": "refused", "problems": [str(exc)],
                "next": "Caller: correct the arguments and retry the same command."}
    except Unavailable as exc:
        data = {"outcome": "unavailable", "problems": [], "diagnostic": str(exc),
                "next": "Caller: return blocked with this diagnostic and retain pending observations and private todos."}
    if "result" not in data:
        data["result"] = f"{command} {data['outcome']}" + (
            f" ({len(data['problems'])} problem(s))" if data.get("problems") else "")
    if data["outcome"] in ("refused", "unavailable"):
        print(f"example: {EXAMPLES[command]}\ncommands: {COMMANDS}", file=sys.stderr)
    if json_mode:
        print(json.dumps(data, indent=2))
    else:
        if "schemas" in data:
            print("commands: " + COMMANDS)
            print("layout: requirements.md; design.md is optional")
            print("observations: object with observations array; each entry has id and nonempty evidence_paths")
            print("checks: current slate and checks array; each entry has id, state, evidence_refs, disposition, claim_ids")
            print("states: checked or unassessed; checked requires evidence_refs and disposition")
            for name, capability in data["capabilities"].items():
                print(f"{name}: {capability['command']} ({'available' if capability['available'] else capability['diagnostic']})")
        for key in ("task_folder", "requirements_path", "design_path", "destination", "slate", "id", "run", "disposition"):
            if key == "design_path" and key in data and data[key] is None:
                print("design_path: none (optional)")
            if data.get(key) is not None:
                print(f"{key}: {data[key]}")
        for problem in data.get("problems", []):
            print(f"- {problem}")
        if data.get("diagnostic"):
            print(f"diagnostic: {data['diagnostic']}")
        print(f"result: {data['result']}\noutcome: {data['outcome']}\nnext: {data['next']}")
    return 0 if data["outcome"] in ("ready", "passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
