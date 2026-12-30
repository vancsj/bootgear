"""Planner cost and derived slate state across every event (test-standard R001, R004)."""
from __future__ import annotations

import copy
import itertools
import json
import sys
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from converge import assignments, ledger, model, plan, protocol, render, review_evidence
from converge.model import Claim, Slate

from conftest import (
    CHOICE,
    CUT_DEFAULTS,
    CUT_EVIDENCE_MAP,
    CUTTER,
    FINDER,
    GAP,
    MAIN,
    R1,
    R2,
    Converge,
)

CHECK = {"tell": "t", "evidence": "read a.py:10", "searches": "rg x", "positive_control": "x found"}
CHEAP_FIX = {"difficulty": "trivial", "callers": "none", "migration": "none",
             "patch": "--- a/src/a.py\n+++ b/src/a.py\n@@ -10 +10 @@\n-x.y\n+x and x.y\n"}

# The course of a claim is its index modulo 6.
CHEAP, REBUT_CUT, REOPENED, SKIPPED, WITHDRAWN, DISPUTED = range(6)


def _init(cv: Converge, cut: str, *extra: str) -> dict[str, Any]:
    cv.init("s1", "correctness", MAIN, *extra, config={"steps": {"cut": cut, "gap_hunt": True, "escalate": True}})
    return json.loads(cv.path().read_text())


def _rebut(kind: str, evidence: str, **fields: Any) -> dict[str, Any]:
    return {"event": kind, "as": FINDER, **fields, "evidence": evidence,
            "evidence_sha256": ledger.evidence_hash(evidence)}


def _cut_event(claim: Claim, course: int, when: str) -> dict[str, Any]:
    track = claim.state.cuts[when]
    if track.accepted == 1 and track.pending == 0 and track.round == 1:
        return _rebut("rebut", f"new caller for the {when} cut", claim=claim.id, when=when)
    if track.awaits_finder():
        return {"event": "accept", "as": FINDER, "claim": claim.id, "when": when, "round": track.round}
    skipped = when == "before" and (course == SKIPPED or course == REOPENED and track.round == 0)
    after = {} if when == "before" else CHEAP_FIX if course == CHEAP else {"difficulty": "cross-cutting", "choice": CHOICE}
    return {"event": "cut", "as": CUTTER, "claim": claim.id, "when": when, "round": track.round + 1,
            **CUT_DEFAULTS, **({"impact": "cosmetic"} if skipped else {}), **after, "evidence": CUT_EVIDENCE_MAP}


def _attack_event(slate: Slate, claim: Claim, course: int, planned_batch=None) -> dict[str, Any]:
    batch = planned_batch if planned_batch is not None else protocol.next_batch(slate, claim)
    assert batch is not None
    state, base = protocol.batch_state(slate, claim, batch), {"claim": claim.id, "batch": batch}
    if state == "awaiting-verdict":
        return {"event": "verdict", "as": R2 if batch == protocol.FRESH_EYE else R1, **base,
                **({"verdict": "accept-reply"} if course == CHEAP else {"verdict": "reject-reply", "evidence": "a.py:9"})}
    if state != "open":
        if course == WITHDRAWN:
            return {"event": "reply", "as": FINDER, **base, "stance": "withdraw"}
        return _rebut("reply", f"evidence for {state} of batch {batch}", **base, stance="rebut")
    if batch == protocol.FRESH_EYE:
        if course in (CHEAP, DISPUTED):
            return {"event": "attack", "as": R2, **base, "last": True, "angle": "second-source", **CHECK}
        return {"event": "no-refutation", "as": R2, **base, "last": True, "checks": [{"angle": "second-source", **CHECK}]}
    assert isinstance(batch, int)
    angles = protocol.open_angles(slate, claim, batch)
    refute = batch == 1 and course in (CHEAP, WITHDRAWN, DISPUTED)
    if refute and len(angles) == 1:
        return {"event": "attack", "as": R1, **base, "angle": angles[0], **CHECK}
    if batch == 1 and len(angles) > 1:
        return {"event": "angle-na", "as": R1, "phase": "attack", "claim": claim.id, "angle": angles[0],
                "reason": "no such path"}
    return {"event": "no-refutation", "as": R1, **base,
            "checks": [{"angle": angle, **CHECK} for angle in (angles[:-1] if refute else angles)]}


def _open_in(slate: Slate, claim: Claim, course: int, phase: str) -> bool:
    """The claim has work in `phase`, or its finder reopens the first cut that it accepted."""
    track = claim.state.cuts.get(phase.removeprefix("cut-"))
    reopens = (track is not None and course in (REBUT_CUT, REOPENED) and track.accepted == 1
               and track.pending == 0 and protocol.slate_phase(slate) == phase)
    return claim.live and (reopens or protocol.claim_phase(slate, claim) == phase)


def _workflow(slate: Slate, claims: int) -> Iterator[dict[str, Any]]:
    """Each event of a slate from the first claim to a fix check, from the current state."""
    ids = [model.claim_id(n) for n in range(1, claims + 1)]
    for cid in ids:
        yield {"event": "file", "as": FINDER, "id": cid, "origin": "lens", "lens": "correctness",
               "angle": "broken-caller", "loc": "src/a.py:10", "claim": f"claim {cid}", "trigger": "x is None",
               "evidence": "a.py:10 reads x.y", "tier": "traced"}
    yield {"event": "find-run", "as": FINDER, "lens": "correctness", "angle": "broken-caller", "tell": "t",
           "searches": "rg x", "positive_control": "x found", "result": ids}
    yield {"event": "angle-na", "as": FINDER, "phase": "find", "lens": "correctness", "angle": "broken-write",
           "reason": "no I/O"}
    yield {"event": "gap-hunt-done", "as": GAP}
    if slate.request:
        yield {"event": "review-check", "as": FINDER, "requirements": {"complete": True, "quotes": [slate.request],
               "results": {"C1": {"check": "parse('')", "result": "empty list", "pass": ["Q1"]}}}}
        yield {"event": "review-check", "as": R1, "requirements": {"comparison": {
            "missing": [], "check": "Read the request", "result": "One requirement"}}}
    for phase in protocol.CLAIM_PHASES:
        if phase == "attack":
            while protocol.slate_phase(slate) == "attack":
                row = protocol.batch_plan(slate)[0][0]
                claim = slate.claims[row["claim"]]
                yield _attack_event(slate, claim, (int(claim.id[1:]) - 1) % 6, row["batch"])
            continue
        for index, claim in enumerate(slate.claims.values()):
            while _open_in(slate, claim, index % 6, phase):
                if phase == "escalate":
                    yield {"event": "escalate", "as": FINDER, "claim": claim.id}
                elif phase == "attack":
                    yield _attack_event(slate, claim, index % 6)
                else:
                    yield _cut_event(claim, index % 6, phase.removeprefix("cut-"))
    yield {"event": "cutoff", "as": "converge", "results": protocol.cutoff_results(protocol.compute_cutoff(slate))}
    if slate.config["steps"]["cut"] in ("after", "both"):
        yield {"event": "fix-check", "as": R1, "claim": ids[CHEAP], "outcome": "fail", "evidence": "a test fails"}


def _run(init: dict[str, Any], claims: int, until: str | None = None,
         check: Callable[[Slate, dict[str, Any]], None] | None = None) -> Slate:
    """A slate with `claims` claims, stopped at phase `until`; `check` runs after each event."""
    slate = Slate("s1")
    ledger.apply_event(slate, init)
    for event in _workflow(slate, claims):
        if protocol.slate_phase(slate) == until:
            break
        _, problems = ledger.step(slate, event)
        assert problems == [], event
        if check is not None:
            check(slate, event)
    return slate


def _scan(slate: Slate) -> dict[str, Any]:
    """The derived state, calculated from all claims and all events."""
    unverified = {claim.id for claim in slate.claims.values()
                  if not protocol.gate1(slate, claim, claim.state.cuts["before"].latest())[0]
                  and not claim.state.attacks} if slate.config["steps"]["cut"] in ("before", "both") else set()
    phases = {claim.id: next((phase for phase in protocol.CLAIM_PHASES
                              if protocol.claim_open(slate, claim, phase, unverified)), None)
              for claim in slate.claims.values()}
    if any(row.missing for row in render.coverage(slate).values()):
        phase = "find"
    elif assignments.needs_gap_hunt(slate) and not slate.gap_hunt_done:
        phase = "gap-hunt"
    else:
        phase = next((name for name in protocol.CLAIM_PHASES if name in phases.values()),
                     "done" if slate.cutoff_valid else "cutoff")
    roles = {}
    rows = []
    compared = False
    for event in slate.events:
        if event["event"] == "review-check":
            evidence = event["requirements"]
            for ref, result in evidence.get("results", {}).items():
                rows.extend({"quote": evidence["quotes"][int(qid[1:]) - 1], "check": result["check"],
                             "result": result["result"], "ref": ref, "outcome": "pass", "reader": event["as"],
                             "slate": slate.slate_id, "seq": event["seq"], "checked_pass": slate.review_pass or 1}
                            for qid in result["pass"])
            if audit := evidence.get("comparison"):
                compared = not audit["missing"] and all(event["as"] != row["reader"] for row in rows)
        if event["event"] in ("no-refutation", "attack") or event["event"] == "angle-na" and "claim" in event:
            roles.setdefault(R2 if event.get("batch") == protocol.FRESH_EYE else R1, event["as"])
    return {"unverified": unverified, "phases": phases, "phase": phase, "roles": roles,
            "rows": rows, "compared": compared,
            "kinds": {event["event"] for event in slate.events},
            "agents": list(dict.fromkeys(event["as"] for event in slate.events if event["as"] != "converge"))}


def _derived(slate: Slate) -> dict[str, Any]:
    report = review_evidence.report(slate)
    return {"unverified": protocol.unverified_ids(slate),
            "rows": report["rows"], "compared": report["inventory_compared"],
            "phases": {claim.id: protocol.claim_phase(slate, claim) for claim in slate.claims.values()},
            "phase": protocol.slate_phase(slate), "roles": protocol.role_agents(slate),
            "kinds": slate.event_kinds, "agents": slate.agent_ids()}


@pytest.mark.parametrize("cut", [pytest.param("none", id="no-cuts"), pytest.param("both", id="both-cuts")])
def test_derived_state_equals_a_full_scan_after_every_event(cv: Converge, cut: str) -> None:
    phases, unverified = set(), set()
    copied: dict[str, Any] = {}

    def check(slate: Slate, event: dict[str, Any]) -> None:
        derived = _derived(slate)
        assert derived == _scan(slate), event
        if derived["phase"] == "cutoff" and not copied:
            copied.update(slate=copy.deepcopy(slate), derived=copy.deepcopy(derived))
        if event["event"] == "cutoff":
            assert protocol.slate_phase(slate) == "done"
            assert _derived(copied["slate"]) == copied["derived"] == _scan(copied["slate"])
        phases.add(derived["phase"])
        unverified.update(derived["unverified"])

    slate = _run(_init(cv, cut, "--request", "Parse empty input."), 6, check=check)
    assert _derived(slate)["compared"]
    before, after = cut in ("before", "both"), cut in ("after", "both")
    assert phases == set(protocol.PHASES) - ({"cut-before"} if not before else set()) - ({"cut-after"} if not after else set())
    assert unverified == ({"F003", "F004"} if before else set())
    assert protocol.unverified_ids(slate) == ({"F004"} if before else set())
    assert [claim.state.status for claim in slate.claims.values()] == ["survived"] * 4 + ["killed", "disputed"]
    if cut == "both":
        assert slate.event_kinds == set(model.EVENTS)


def _planner_steps(cv: Converge, slate: Slate) -> int:
    """The bytecodes that one planner call executes; loops count on each pass."""
    store = cv.root / "store"
    path = ledger.slate_path(store / "slates", "s1")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(event) + "\n" for event in slate.events))
    roster = {MAIN: "main", **assignments.workers(slate), CUTTER: "cutter"}
    request = {"slate": {"id": "s1", "workflow": [], "roster": roster}, "store": str(store), "seat": MAIN,
               "role": "main", "discover": True, "deadline": time.monotonic() + 60, "seats": {}}
    steps = 0

    def trace(frame: Any, kind: str, _arg: object) -> Any:
        nonlocal steps
        frame.f_trace_opcodes, frame.f_trace_lines = True, False
        steps += kind == "opcode"
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        assert plan.plan(request) is not None
    finally:
        sys.settrace(previous)
    return steps


@pytest.mark.parametrize("until", ["attack", None])
def test_planner_work_for_each_event_does_not_grow_with_the_slate(cv: Converge, until: str | None) -> None:
    init = _init(cv, "both")
    slates = [_run(init, claims, until) for claims in (6, 24, 42)]
    _planner_steps(cv, slates[0])  # the first call also runs lazy imports
    steps = [_planner_steps(cv, slate) for slate in slates]
    # Each step adds the same 18 claims. The difference leaves out the fixed cost of a call.
    added = [after - before for before, after in itertools.pairwise(steps)]
    assert added[1] < added[0] * 1.02, steps
