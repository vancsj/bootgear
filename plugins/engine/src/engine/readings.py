"""Independent readings and disclosed choices before implementation."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import shlex
import sys
from pathlib import Path
from typing import Any

from bootgear_cli import clikit

from .session_ledger import (
    _check_open,
    _effective_run_id,
    _ledger_path,
    _read_text,
    _write_atomic,
)


def record_path(ledger: Path) -> Path:
    return ledger.with_suffix(".readings.json")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _identity() -> tuple[str, str]:
    host, session = clikit.host(), clikit.session_id()
    if not host or not session:
        sys.exit("request reading needs the executing host and session identity")
    participant = os.environ.get("BOOTGEAR_COORDINATION_PARTICIPANT") or ":host"
    return f"{host}:{session}:{participant}", host


def _load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"version": 1, "request": None, "readers": {}, "comparison": None, "history": []}
    value = json.loads(path.read_text())
    if (not isinstance(value, dict) or value.get("version") != 1 or not isinstance(value.get("readers"), dict)
            or not isinstance(value.get("history"), list)):
        sys.exit("request-reading record has an invalid structure")
    return value


def status(ledger: Path) -> dict[str, Any]:
    state = _load(record_path(ledger))
    comparison = state["comparison"]
    prefix = clikit.gear_command("engine", "task") + " reading "
    location = f"{shlex.quote(ledger.stem)} --dir {shlex.quote(str(ledger.parent))} --input <reading.json>"
    return {"ready": comparison is not None, "request": state["request"],
            "comparison": comparison, "choices": comparison["choices"] if comparison else [],
            "record_path": str(record_path(ledger)),
            **({"record": prefix + "record " + location, "compare": prefix + "compare " + location,
                "reader_input": {"request": "<raw original request>", "reading": "<independent reading>", "interpretations": []},
                "author_input": {"reading": "<author reading>", "interpretations": [], "choices": [], "overall": "equal|different"}}
               if comparison is None else {})}


def disclosure(ledger: Path) -> tuple[dict[str, Any], list[str]]:
    result = status(ledger)
    lines = [f"READINGS ready={str(result['ready']).lower()}"]
    if result["comparison"]:
        lines.append(f"OVERALL {result['comparison']['overall']}")
        if resolution := result["comparison"].get("resolution"):
            lines.append("RESOLUTION " + json.dumps(resolution))
    for row in result["choices"]:
        lines.extend([f"QUOTE {row['quote']}", f"CHOSEN {row['chosen']}",
                      f"ALTERNATIVES {'; '.join(row['alternatives'])}",
                      f"BASIS {row['basis']}", f"UNCERTAINTY {row['uncertainty'] or 'none recorded'}"])
        if conflict := row.get("conflict"):
            lines.extend([f"CONFLICT {conflict['quote']}; input={conflict['input']}",
                          f"DECIDED {conflict['decided_by']}; change={conflict['change']}"])
    return result, lines


def review_context(ledger: Path, decisions: str) -> dict[str, Any]:
    """Project settled conflicts without the author's basis or private reading."""
    return {"conflicts": [{"id": f"conflict-{index}", "quotes": [row["quote"], row["conflict"]["quote"]],
                            "input": row["conflict"]["input"], "chosen": row["chosen"]}
                           for index, row in enumerate(status(ledger)["choices"], 1) if row.get("conflict")],
            "reduction_returned": "whole-design-return:" in decisions}


def code_entry(machine: dict[str, Any], destination: str) -> str | None:
    """Classify a code step by its operation, or by name for legacy machines."""
    operation = machine.get("operations", {}).get(destination, {})
    if not operation:
        return {"impl": "author", "fix": "fix"}.get(destination)
    if operation.get("input") in {"implementation", "change"} and operation.get("uses") in {"author", "fix"}:
        return operation["uses"]
    return None


def _reading(data: dict[str, Any], request: str, actor: str, host: str) -> dict[str, Any]:
    if not _text(data.get("reading")):
        sys.exit("reading must state this reader's understanding of the raw request")
    if "family" in data and not _text(data["family"]):
        sys.exit("family must name the reader's approved model family")
    interpretations = data.get("interpretations", [])
    if not isinstance(interpretations, list):
        sys.exit("interpretations must be a list; use an empty list for a clear request")
    seen = set()
    for row in interpretations:
        if (not isinstance(row, dict) or set(row) != {"quote", "reading"}
                or not all(_text(item) for item in row.values()) or row["quote"] not in request):
            sys.exit("each interpretation needs an exact request quote and this reader's reading")
        if row["quote"] in seen:
            sys.exit("interpretations contain a duplicate quote")
        seen.add(row["quote"])
    return {"reader": actor, "host": host, "family": data.get("family") or {"codex": "openai", "claude": "anthropic"}.get(host),
            "reading": data["reading"], "interpretations": interpretations}


def _compare(state: dict[str, Any], data: dict[str, Any], actor: str, host: str) -> dict[str, Any]:
    if os.environ.get("BOOTGEAR_COORDINATION_PARTICIPANT") not in (None, "", ":host"):
        sys.exit("the main author compares readings; readers record only their own reading")
    author = _reading(data, state["request"], actor, host)
    readers = [row for identity, row in state["readers"].items() if identity != actor]
    if not readers:
        sys.exit("an independent reader must record the raw request before comparison")
    reader = next((row for row in readers if row["family"] and author["family"]
                   and row["family"] != author["family"]), readers[0])
    choices = data.get("choices", [])
    if not isinstance(choices, list):
        sys.exit("choices must be a list; use an empty list when the readings agree")
    return {"author": author, "reader": reader, "choices": choices, "overall": data["overall"],
            **({"resolution": data["resolution"]} if data["overall"] == "different" else {}),
            "notice": "challenge unsettled readings; honor settled conflicts unless new evidence permits reopening; disclose choices and uncertainties"}


def _input_problems(data: dict[str, Any], request: str, compare: bool) -> list[str]:
    problems = []
    if not _text(data.get("reading")):
        problems.append("reading: state this reader's understanding of the raw request")
    if "family" in data and not _text(data["family"]):
        problems.append("family: name the approved model family")
    for field in ("interpretations", "choices") if compare else ("interpretations",):
        rows = data.get(field, [])
        if not isinstance(rows, list):
            problems.append(f"{field}: must be a list")
            continue
        seen = set()
        for index, row in enumerate(rows):
            label = f"{field}[{index}]"
            keys = {"quote", "reading"} if field == "interpretations" else {"quote", "chosen", "alternatives", "basis", "uncertainty"}
            if not isinstance(row, dict) or set(row) - ({"conflict"} if field == "choices" else set()) != keys:
                problems.append(f"{label}: needs " + ", ".join(sorted(keys)))
                continue
            required = ("quote", "reading") if field == "interpretations" else ("quote", "chosen", "basis")
            if not all(_text(row.get(key)) for key in required) or row["quote"] not in request:
                problems.append(f"{label}: needs an exact request quote and nonempty reading or choice fields")
                continue
            if row["quote"] in seen:
                problems.append(f"{label}: duplicate quote")
            seen.add(row["quote"])
            if field == "choices" and (not isinstance(row["uncertainty"], str)
                    or not isinstance(row["alternatives"], list) or not all(_text(item) for item in row["alternatives"])):
                problems.append(f"{label}: alternatives must list readings; uncertainty must be text")
            if field == "choices" and "conflict" in row:
                conflict = row["conflict"]
                if (not isinstance(conflict, dict) or set(conflict) != {"quote", "input", "decided_by", "change"}
                        or not all(_text(value) for value in conflict.values())
                        or conflict["quote"] not in request or conflict["quote"] == row["quote"]
                        or conflict["decided_by"] not in {"solo", "resolve", "debate", "user"}):
                    problems.append(f"{label}.conflict: needs another exact quote, input, decided_by solo|resolve|debate|user, and change")
    if compare:
        if data.get("overall") not in {"equal", "different"}:
            problems.append("overall: explicitly judge both complete readings as equal or different")
        if data.get("overall") == "different":
            resolution = data.get("resolution")
            if (not isinstance(resolution, dict) or set(resolution) != {"chosen", "alternatives", "basis", "uncertainty"}
                    or not all(_text(resolution.get(key)) for key in ("chosen", "basis"))
                    or not isinstance(resolution.get("alternatives"), list) or not resolution["alternatives"]
                    or not all(_text(item) for item in resolution["alternatives"])
                    or not isinstance(resolution.get("uncertainty"), str)):
                problems.append("resolution: different readings need chosen, alternatives, actual decision basis, and uncertainty")
    return problems


def _dispatch(args: argparse.Namespace) -> None:
    args.run_id = _effective_run_id(args.run_id)
    ledger = _ledger_path(args.run_id, args.dir)
    _check_open(_read_text(ledger), ledger)
    path = record_path(ledger)
    actor, host = _identity()
    try:
        if args.cmd == "status":
            result = status(ledger)
        else:
            data = json.loads(sys.stdin.read() if args.input == "-" else args.input.read_text())
            if not isinstance(data, dict):
                sys.exit("reading input must be one JSON object")
            allowed = {"request", "reading", "interpretations", "family", "reason"} if args.cmd == "record" else {
                "reading", "interpretations", "family", "choices", "overall", "resolution"}
            if extra := sorted(set(data) - allowed):
                sys.exit("reading input cannot set: " + ", ".join(extra))
            with path.with_suffix(".lock").open("a+") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                state = _load(path)
                request = data.get("request")
                original = state["request"]
                # Keep the first copy verbatim for exact quotes and later readers.
                if isinstance(request, str) and isinstance(original, str) and request.strip() == original.strip():
                    request = original
                if problems := _input_problems(data, request or original or "", args.cmd == "compare"):
                    sys.exit("reading input refused:\n" + "\n".join(problems))
                if args.cmd == "record":
                    if not _text(request):
                        sys.exit("record needs the original request in request")
                    assert isinstance(request, str)
                    if state["request"] is not None and state["request"] != request:
                        if (not _text(data.get("reason"))
                                or os.environ.get("BOOTGEAR_COORDINATION_PARTICIPANT") not in (None, "", ":host")):
                            sys.exit("a changed request needs the main author's recorded reason and fresh independent readings")
                        history = [*state["history"], {key: value for key, value in state.items() if key != "history"}]
                        state = {"version": 1, "request": request, "readers": {}, "comparison": None, "history": history}
                    row = _reading(data, request, actor, host)
                    if actor in state["readers"] and state["readers"][actor] != row:
                        sys.exit("this reader's recorded interpretation is immutable; use a fresh independent reader")
                    state["request"] = request
                    state["readers"][actor] = row
                else:
                    if not state["request"]:
                        sys.exit("an independent reader must record the original request first")
                    state["comparison"] = _compare(state, data, actor, host)
                _write_atomic(path, json.dumps(state, indent=2))
                result = status(ledger)
        clikit.emit(args.output_mode, result,
                    [f"READING ready={str(result['ready']).lower()}",
                     *([f"RECORD {result['record']}", f"INPUT {json.dumps(result['reader_input'])}",
                        f"COMPARE {result['compare']}", f"INPUT {json.dumps(result['author_input'])}"] if not result["ready"] else []),
                     *([f"CHOICE {row['quote']}: chosen={row['chosen']}; alternatives={row['alternatives']}; uncertainty={row['uncertainty']}"
                        for row in result["choices"]])],
                    "report your own reading to main for comparison" if args.cmd == "record" else
                    "give reviewers the raw request, unsettled readings and settled conflicts; disclose choices and reversals in the final report"
                    if result["ready"] else "obtain an independent reading, compare interpretations, then continue before implementation")
    except (OSError, UnicodeError, ValueError) as error:
        sys.exit(f"request-reading record unavailable: {error}")


def add_subparsers(sub, dir_parent):
    for verb in ("record", "compare", "status"):
        parser = sub.add_parser(verb, parents=[dir_parent], help="record or compare independent readings of the original request")
        parser.add_argument("run_id", nargs="?", help="run identity; defaults to the host session")
        if verb != "status":
            parser.add_argument("--input", type=lambda value: value if value == "-" else clikit.caller_path(value),
                                required=True, help="JSON file or - for stdin; record: request, reading, interpretations; compare: reading, interpretations, choices, overall equal|different; different needs resolution {chosen, alternatives, basis, uncertainty}. A choice has quote, chosen, alternatives, basis, uncertainty; optional conflict {quote, input, decided_by: solo|resolve|debate|user, change}")
        parser.set_defaults(func=_dispatch)
