"""Validate and write one batch of actions for `act` and `no-refutation`."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, NoReturn

from bootgear_cli import clikit

from . import decisions, ledger, protocol, review_evidence, work
from .cli_common import _refuse_next
from .model import Slate

Problem = tuple[str, str]
"""`(kind, item)`: kind is `input`, `actions[N]` (N is the zero-based list index), or `complete`."""

COORDINATED_KEYS = ("actions", "assignment_id", "complete", "reply")
_ASSIGNMENT_ID = re.compile(r"a[1-9][0-9]*")
_REFERENCE = re.compile(r"actions\[(0|[1-9][0-9]*)\]")
_MATCH_FIELDS = ("action", "context", "lens", "angle", "claim", "batch", "when", "round")
_HIDDEN = ("ts", "as", "action_id", "action_hash", "evidence_sha256")


@dataclass
class Batch:
    actions: list[Any]
    assignment_id: Any = None
    complete: bool = True
    reply: str | None = None


@dataclass
class Result:
    """The event of one action: the new event, or the saved event of a repeated action."""
    index: int
    event: dict[str, Any]
    saved: bool


@dataclass
class Applied:
    results: list[Result]
    slate: Slate
    completion_events: list[dict[str, Any]] = field(default_factory=list)
    wrote: bool = False

    @property
    def last_seq(self) -> int | None:
        """The highest `seq` that this call wrote, or `None` when it wrote nothing."""
        return max((result.event["seq"] for result in self.results if not result.saved), default=None)


class BatchRefused(Exception):
    """The batch has problems; nothing was written. `stale` and `recorded` pick the `next` step."""

    def __init__(self, problems: list[Problem], *, stale: bool = False, recorded: bool = False,
                 incomplete_fixed: bool = False, incomplete_fresh: bool = False):
        super().__init__("; ".join(item for _, item in problems))
        self.problems = problems
        self.stale = stale
        self.recorded = recorded
        self.incomplete_fixed = incomplete_fixed
        self.incomplete_fresh = incomplete_fresh


# ---------------------------------------------------------------------------
# input


def parse(value: Any, *, coordinated: bool, command: str = "act") -> tuple[Batch | None, list[Problem]]:
    """Check the shape of one batch object. `None` for the batch means no further check can run."""
    if not isinstance(value, dict):
        return None, [("input", "input must be one JSON object")]
    actions = value.get("actions")
    if not isinstance(actions, list):
        hint = " The one-object form is removed; send {\"actions\": [<action>]}." if "action" in value else ""
        return None, [("input", "`actions` must be a list of action inputs." + hint)]
    problems: list[Problem] = []
    allowed = COORDINATED_KEYS if coordinated else ("actions",)
    for key in value:
        if key in allowed:
            continue
        if key in COORDINATED_KEYS:
            problems.append(("input", f"`{key}` belongs to coordinated act only"))
        else:
            problems.append(("input", f"unknown key `{key}`; allowed: {', '.join(allowed)}"))
    batch = Batch(actions, value.get("assignment_id"), True, None)
    if coordinated:
        if not isinstance(batch.assignment_id, str) or not _ASSIGNMENT_ID.fullmatch(batch.assignment_id):
            problems.append(("input", "`assignment_id` must be the ID from poll, such as a1"))
        if "complete" in value:
            if isinstance(value["complete"], bool):
                batch.complete = value["complete"]
            else:
                problems.append(("input", "`complete` must be true or false"))
        if "reply" in value:
            if not isinstance(value["reply"], str):
                problems.append(("input", "`reply` must be a string"))
            elif not batch.complete:
                problems.append(("input", "`reply` requires complete true"))
            else:
                batch.reply = value["reply"]
    if not actions and not (coordinated and batch.complete):
        hint = "; an empty list needs complete true" if coordinated else ""
        problems.append(("input", "`actions` must hold at least one action" + hint))
    for index, item in enumerate(actions):
        label = f"actions[{index}]"
        if not isinstance(item, dict):
            problems.append((label, "action must be one JSON object"))
            continue
        if "assignment_id" in item:
            problems.append((label, "`assignment_id` belongs at the top level; omit it from the action"))
        if command == "no-refutation" and item.get("action") != "no-refutation":
            problems.append((label, "no-refutation accepts only action no-refutation"))
    return batch, problems


def kind_problems(batch: Batch) -> list[Problem]:
    """The action kind of each item. It needs no slate."""
    return [(f"actions[{index}]", f"action: choose from {', '.join(work.ACTION_KINDS)}")
            for index, item in enumerate(batch.actions)
            if isinstance(item, dict) and item.get("action") not in work.ACTION_KINDS]


# ---------------------------------------------------------------------------
# offered-action match and dedupe (coordinated only)


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _differs(suggestion: dict[str, Any], value: dict[str, Any]) -> list[str]:
    return [name for name in _MATCH_FIELDS if suggestion.get(name) and value.get(name) != suggestion[name]]


def _shown(item: Any) -> str:
    return item if isinstance(item, str) else json.dumps(item, sort_keys=True)


def _stale(assignment_id: str, suggestions: list[dict[str, Any]], value: dict[str, Any]) -> str:
    """The cause of a refusal when no suggestion of the assignment matches `value`."""
    kind = value.get("action")
    same = [suggestion for suggestion in suggestions if suggestion.get("action") == kind]
    if not same:
        held = ", ".join(dict.fromkeys(str(suggestion.get("action")) for suggestion in suggestions))
        return f"assignment_id {assignment_id} holds no action {kind}; it holds: {held}"
    closest = min(same, key=lambda suggestion: len(_differs(suggestion, value)))
    name = _differs(closest, value)[0]
    return (f"{name} is {_shown(value.get(name))}; assignment_id {assignment_id} "
            f"expects {_shown(closest[name])}")


def _action_id(assignment_id: str, value: dict[str, Any]) -> str:
    kind = value.get("action")
    focus = {key: value[key] for key in ("claim", "lens", "angle", "batch", "when", "context") if key in value}
    if kind == "file":
        focus.update({key: value.get(key) for key in ("loc", "trigger")})
    elif kind == "no-refutation":
        checks = value.get("checks")
        if isinstance(checks, list):
            focus["angles"] = [row.get("angles", row.get("angle")) for row in checks if isinstance(row, dict)]
    return digest([assignment_id, kind, focus])


def _is_workflow(value: Any) -> bool:
    return isinstance(value, dict) and (
        value.get("action") in ("find-run", "gap-hunt-done")
        or (value.get("action") == "angle-na" and value.get("phase") == "find"))


# ---------------------------------------------------------------------------
# build and write


def execute(path: Any, slate_id: str, batch: Batch, *, actor: str,
            workflow: list[dict[str, Any]] | None = None,
            assignment: dict[str, Any] | None = None, coordinated: bool = False,
            completion: Callable[[Slate, Slate], list[dict[str, Any]]] | None = None,
            problems: list[Problem] | tuple[Problem, ...] = (), stale: bool = False,
            guard: Callable[[Slate], None] | None = None) -> Applied:
    """Validate the whole batch under the slate lock, then write it, or raise `BatchRefused`.

    Build order: claim actions, then requirement checks and workflow actions; each group keeps list order.
    With `workflow` (a coordinated slate), workflow
    events go to that list after the claim lines. Without it, every event goes to the slate file.

    `problems` are the problems found before the lock (`parse`, the assignment); they join the
    one refusal. `stale` marks the assignment unusable. `assignment` is the store's assignment
    record when it is usable: it enables the offered-action match and the dedupe. With
    `coordinated`, each action gets the slate and `role` of `actor`. `completion(slate, basis)` runs
    on the post-batch slate; it returns workflow events or raises `ledger.LedgerError`.
    `guard(slate)` runs first and may refuse the whole call.
    """
    outcome: dict[str, Any] = {}

    def build(slate: Slate) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if guard is not None:
            guard(slate)
        basis = copy.deepcopy(slate)
        found: dict[int, list[str]] = {}
        results: dict[int, Result] = {}
        reported: list[Result] = []
        file_events: list[dict[str, Any]] = []
        workflow_events: list[dict[str, Any]] = []
        flags = {"stale": stale, "recorded": False}
        order = [index for index, item in enumerate(batch.actions) if isinstance(item, dict)
                 and "assignment_id" not in item]
        order.sort(key=lambda index: _is_workflow(batch.actions[index]) or batch.actions[index].get("action") == "review-check")
        for index in order:
            value = batch.actions[index]
            values = [value]
            if value.get("action") == "angle-na" and "angles" in value:
                names = value["angles"]
                if (value.get("phase") != "attack" or not isinstance(names, list) or not names
                        or not all(isinstance(name, str) and name for name in names) or value.get("angle")):
                    found[index] = ["angles: supply a nonempty list for phase attack; omit angle"]
                    continue
                values = [{**{key: item for key, item in value.items() if key != "angles"}, "angle": name}
                          for name in names]
                duplicates = sorted({name for name in names if names.count(name) > 1})
                if duplicates:
                    found[index] = ["angles: duplicate IDs: " + ", ".join(duplicates)]
            for expanded in values:
                problem = _one(slate, basis, index, expanded, batch, results, actor=actor, assignment=assignment,
                               coordinated=coordinated, flags=flags)
                if isinstance(problem, list):
                    found.setdefault(index, []).extend(problem)
                    continue
                results[index] = problem
                reported.append(problem)
                if not problem.saved:
                    (workflow_events if workflow is not None and _is_workflow(expanded) else file_events).append(problem.event)
        for index, result in results.items():
            if result.event["event"] != "file" or "requirement" not in result.event:
                continue
            linked = any(row["outcome"] == "fail" and row.get("claim") == result.event["id"]
                         and row["quote"] == result.event["requirement"].replace("\r\n", "\n")
                         for other in results.values() if other.event["event"] == "review-check"
                         for row in review_evidence._checks(other.event.get("requirements", {}), []))
            if not linked:
                found.setdefault(index, []).append("requirement filing needs its exact failed quote and finding link in the same batch")
        completion_events: list[dict[str, Any]] = []
        complete_problems: list[Problem] = []
        if completion is not None:
            try:
                completion_events = completion(slate, basis)
            except ledger.LedgerError as error:
                complete_problems = [("complete", item) for item in error.problems]
        every = [*problems, *((f"actions[{index}]", item) for index in sorted(found) for item in found[index]),
                 *complete_problems]
        if every:
            fixed = bool(complete_problems and assignment and any(
                item.get("action") == "attack" and isinstance(item.get("batch"), int)
                for item in assignment["work"]["items"]))
            fresh = bool(not found and not problems and complete_problems and assignment and any(
                item.get("action") == "attack" and item.get("batch") == protocol.FRESH_EYE
                for item in assignment["work"]["items"]))
            raise BatchRefused(every, stale=flags["stale"], recorded=flags["recorded"],
                               incomplete_fixed=fixed, incomplete_fresh=fresh)
        outcome["applied"] = Applied(sorted(reported, key=lambda item: item.index), slate, completion_events,
                                     bool(file_events or workflow_events))
        return file_events, workflow_events

    ledger.write(path, slate_id, build, workflow=workflow)
    return outcome["applied"]


def _one(slate: Slate, basis: Slate, index: int, value: dict[str, Any], batch: Batch,
         results: dict[int, Result], *, actor: str, assignment: dict[str, Any] | None,
         coordinated: bool, flags: dict[str, bool]) -> Result | list[str]:
    """Build and apply one action: its `Result`, or its list of problems."""
    stamp: dict[str, str] = {}
    if assignment is not None:
        suggestions = [suggestion["input"] for suggestion in assignment["work"]["actions"]]
        if not any(not _differs(suggestion, value) for suggestion in suggestions):
            flags["stale"] = True
            return [_stale(assignment["assignment_id"], suggestions, value)]
        action_hash = digest(value)
        action_id = _action_id(assignment["assignment_id"], value)
        for saved in slate.events:
            if saved.get("action_id") == action_id:
                if saved.get("action_hash") == action_hash:
                    return Result(index, saved, True)
                if saved["event"] in {"reply", "verdict"}:
                    flags["recorded"] = True
                    return [("the action already exists with different evidence; report the recorded mistake to "
                             f"main with source slate {slate.slate_id}. Main must start a linked fresh review")]
                return ["the action already exists with different evidence"]
        if assignment["status"] != "open":
            flags["stale"] = True
            return ["this assignment is complete"]
        stamp = {"action_id": action_id, "action_hash": action_hash}
    data = copy.deepcopy(value)
    if coordinated:
        data.update(slate=slate.slate_id, role=actor)
    if data.get("action") == "review-check" and isinstance(data.get("requirements"), dict):
        evidence = data.get("requirements", {})
        shared = evidence.get("results", {})
        missing_links = []
        for row in shared.values() if isinstance(shared, dict) else []:
            failures = row.get("fail", {}) if isinstance(row, dict) else {}
            for quote, reference in list(failures.items()) if isinstance(failures, dict) else []:
                match = _REFERENCE.fullmatch(reference) if isinstance(reference, str) else None
                if match:
                    target = results.get(int(match.group(1)))
                    if target is None or target.event["event"] != "file":
                        missing_links.append(f"fail.{quote}: {reference} must name a file action in this batch")
                    else:
                        failures[quote] = target.event["id"]
        if missing_links:
            return missing_links
    if data.get("action") == "find-run" and isinstance(data.get("result"), list):
        resolved: list[Any] = []
        refs: list[str] = []
        for item in data["result"]:
            match = _REFERENCE.fullmatch(item) if isinstance(item, str) else None
            if match is None:
                resolved.append(item)
                continue
            target = results.get(int(match.group(1)))
            if target is None or target.event["event"] != "file":
                refs.append(f"result: {item} uses a zero-based submitted position, not `at`. "
                            "Select a valid `file` action in this batch.")
            else:
                resolved.append(target.event["id"])
        if refs:
            return refs
        data["result"] = resolved
    try:
        event = {**work.event(slate, data, actor, basis=basis), **stamp}
    except ledger.LedgerError as error:
        if any(item.startswith("action: stale ") for item in error.problems):
            flags["stale"] = True
        elif data.get("action") in ("attack", "no-refutation"):
            # A different claim may advance without invalidating this one.
            claim_id, number = data.get("claim"), data.get("batch")
            claim = basis.claims.get(claim_id) if isinstance(claim_id, str) else None
            if (claim and (type(number) is int or number == protocol.FRESH_EYE)
                    and number in protocol.batch_ids(basis) and protocol.batch_complete(basis, claim, number)):
                flags["stale"] = True
        return error.problems
    event, found = ledger.step(slate, event)
    return found or Result(index, event, False)


# ---------------------------------------------------------------------------
# output


def _data(event: dict[str, Any]) -> dict[str, Any]:
    data = {key: item for key, item in event.items() if key not in _HIDDEN}
    if "requirements" in data:
        evidence = data["requirements"]
        counts = {key: len(evidence[key]) for key in ("quotes", "results", "affected") if key in evidence}
        if "comparison" in evidence:
            counts["missing"] = len(evidence["comparison"]["missing"])
        data["requirements"] = {**counts, **({"complete": evidence["complete"]} if "complete" in evidence else {})}
    return data


def report(applied: Applied) -> tuple[dict[str, Any], list[str]]:
    """Keep individual JSON events. Combine consecutive receipts for the same action and claim."""
    events: list[dict[str, Any]] = []
    lines: list[str] = []
    latest: dict[str, dict[str, Any]] = {}
    previous = None
    first = 0
    for result in applied.results:
        event = result.event
        claim = event.get("id") if event["event"] == "file" else event.get("claim")
        events.append({**_data(event), **({"saved": True} if result.saved else {})})
        kind, seq = event["event"], event["seq"]
        if isinstance(claim, str) and previous == (kind, claim, seq - 1):
            lines[-1] = f"{kind.upper()} seq={first}-{seq} {claim}"
        else:
            first = seq
            lines.append(f"{kind.upper()} seq={seq}" + (f" {claim}" if isinstance(claim, str) else ""))
        previous = kind, claim, seq
        if counts := events[-1].get("requirements"):
            lines[-1] += "".join(f" {key}={count}" for key, count in counts.items())
        if isinstance(claim, str) and (kind != "angle-na" or claim not in latest):
            latest[claim] = event
    claims = [state["claim_state"] for event in latest.values()
              if (state := decisions.result(applied.slate, event))]
    lines.extend(line for state in claims for line in decisions.lines({"claim_state": state}))
    return {"events": events, "claims": claims}, lines


def refusal_step(refusal: BatchRefused, *, act_step: str, stale_step: str, recorded_step: str) -> str:
    """The `next` step of a refusal: a recorded decision, then a stale problem, then a
    completion-only problem, then any other."""
    if refusal.recorded:
        return recorded_step
    if refusal.stale:
        return stale_step
    if refusal.incomplete_fixed:
        return ("this call wrote nothing. "
                "For named exclusions, use angle-na with phase=attack, claim, angles=[IDs], and one reason. "
                "Keep one source check per claim. Refresh owed IDs: "
                + clikit.gear_command("cli", "coordination") + " poll")
    if refusal.incomplete_fresh:
        return ("this call wrote nothing; keep submitted checks unchanged and apply the listed recovery for each claim; "
                f"supply missing checks, then run {act_step} again")
    if all(kind == "complete" for kind, _ in refusal.problems):
        return f"add the remaining actions to the batch, or set complete to false, then run {act_step} again"
    return f"correct each listed problem and run {act_step} again with the whole batch"


def refuse(args: argparse.Namespace, refusal: BatchRefused, *, act_step: str, stale_step: str,
           recorded_step: str, catalog: Any = None) -> NoReturn:
    """Print one grouped refusal for `refusal`; exit code 2."""
    _refuse_next(args, "refused", refusal.problems,
                 refusal_step(refusal, act_step=act_step, stale_step=stale_step, recorded_step=recorded_step),
                 catalog=catalog)
