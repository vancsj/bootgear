"""Apply accepted events to the in-memory slate."""

from __future__ import annotations

from typing import Any

from . import model, render
from .model import Claim, Slate
from .protocol import (
    CLAIM_PHASES,
    FRESH_EYE,
    ClaimState,
    _cut_steps,
    check_angles,
    claim_open,
    fresh_eye_role,
    gate1,
    worst,
)

# ---------------------------------------------------------------------------
# apply


def apply_event(slate: Slate, event: dict[str, Any]) -> None:
    """Replay one event after init; the event is already in `slate.events`."""
    kind = event["event"]
    if kind == "cutoff":
        slate.cutoff = event
        slate.cutoff_valid = True
        return
    if kind == "review-check":
        slate.cutoff_valid = False
        return
    if kind == "file":
        slate.claims[event["id"]] = Claim(
            id=event["id"], finder=event["as"], lens=event.get("lens"), angle=event.get("angle"),
            loc=event["loc"], original=event["claim"], text=event["claim"],
            trigger=event["trigger"], evidence=event["evidence"], tier=event["tier"],
            origin=event["origin"], depends=list(event.get("depends", [])),
            rule=event.get("rule"), filed_seq=event["seq"], state=ClaimState(),
        )
    elif kind == "find-run":
        slate.find_runs.append(event)
    elif kind == "gap-hunt-done":
        slate.gap_hunt_done = True
    elif kind == "angle-na":
        slate.angle_na.append(event)
        if "claim" in event:
            claim = slate.claims[event["claim"]]
            claim.na_reasons[event["angle"]] = event["reason"]
    else:
        _apply_claim_event(slate.claims[event["claim"]], event)
    if kind == "fix-check":
        slate.cutoff_valid = False
    # Any event after a cut round makes the cutoff stale. `event_kinds` holds the earlier
    # kinds only, so this event's own kind is checked separately.
    if kind == "cut" or "cut" in slate.event_kinds:
        slate.cutoff_valid = False


def _apply_claim_event(claim: Claim, event: dict[str, Any]) -> None:
    kind = event["event"]
    state = claim.state
    if kind == "escalate":
        claim.escalation = event
        if "wider" in event:
            claim.text = event["wider"]
    elif kind in ("no-refutation", "attack"):
        rows = event["checks"] if kind == "no-refutation" else [{}]
        if event["batch"] == FRESH_EYE and event.get("last") is True:
            state.fresh_eye_closed = True
        for index, row in enumerate(rows):
            check = {key: value for key, value in event.items() if key not in ("checks", "last")}
            check.update(row, outcome="no-refutation" if kind == "no-refutation" else "refuted")
            if index == len(rows) - 1 and "last" in event:
                check["last"] = event["last"]
            state.attacks.setdefault(event["batch"], []).append(check)
            claim.used_angles.update(check_angles(check))
        state.refuters.add(event["as"])
    elif kind == "reply":
        replies = state.replies.setdefault(event["batch"], [])
        replies.append(event)
        if event["stance"] == "withdraw":
            state.status = "killed"
            return
        state.rebut_hashes["reply"].add(event["evidence_sha256"])
        if "text" in event:
            claim.text = event["text"]
    elif kind == "verdict":
        state.verdicts.setdefault(event["batch"], []).append(event)
        if event["verdict"] == "accept-reply":
            state.status = worst(state.status, "survived")
        else:
            state.status = worst(state.status, "disputed")
    elif kind == "cut":
        # A cut without `rate` rates it 0.
        state.cuts[event["when"]].rounds[event["round"]] = {"rate": 0, **event}
        state.cutters.add(event["as"])
    elif kind == "accept":
        state.cuts[event["when"]].accepted = event["round"]
    elif kind == "fix-check":
        claim.fix_check = event
    elif kind == "rebut":
        track = state.cuts[event["when"]]
        state.rebut_hashes["cut"].add(event["evidence_sha256"])
        track.pending = track.round
        track.rebuttals.append({"round": track.round, "evidence": event["evidence"]})


# ---------------------------------------------------------------------------
# derived state


def _attack_role(slate: Slate, event: dict[str, Any]) -> str:
    if event.get("batch") == FRESH_EYE:
        return fresh_eye_role(slate)
    return "r1"


def track_event(slate: Slate, event: dict[str, Any]) -> None:
    """Update the state derived from `event` after it is applied. An event changes the phase
    of its own claim only."""
    kind, agent = event["event"], event["as"]
    slate.event_kinds.add(kind)
    if agent not in model.NON_AGENT_IDS and agent not in slate.agents:
        slate.agents.append(agent)
    if kind in ("init", "find-run") or (kind == "angle-na" and event["phase"] == "find"):
        slate.find_open = any(row.missing for row in render.coverage(slate).values())
    if kind in ("no-refutation", "attack") or (kind == "angle-na" and "claim" in event):
        slate.refuter_agents.setdefault(_attack_role(slate, event), agent)
    claim_id = event["id"] if kind == "file" else event.get("claim")
    if claim_id is not None:
        _track_claim(slate, slate.claims[claim_id])
    elif kind == "review-check":
        for claim in slate.claims.values():
            _track_claim(slate, claim)


def _is_unverified(slate: Slate, claim: Claim) -> bool:
    return ("before" in _cut_steps(slate) and not claim.state.attacks
            and not gate1(slate, claim, claim.state.cuts["before"].latest())[0])


def _track_claim(slate: Slate, claim: Claim) -> None:
    from .protocol import batch_complete, batch_ids, batch_state

    if _is_unverified(slate, claim):
        slate.unverified.add(claim.id)
    else:
        slate.unverified.discard(claim.id)
    eligible = claim.live and claim.id not in slate.unverified
    batches = batch_ids(slate)
    if eligible and any(not batch_complete(slate, claim, batch) for batch in batches):
        slate.checks_open.add(claim.id)
    else:
        slate.checks_open.discard(claim.id)
    replies = [batch for batch in batches if eligible and batch_state(slate, claim, batch) == "awaiting-reply-1"]
    if replies:
        slate.pending_replies[claim.id] = replies
    else:
        slate.pending_replies.pop(claim.id, None)
    phase = next((p for p in CLAIM_PHASES if claim_open(slate, claim, p, slate.unverified)), None)
    previous = slate.claim_phases.get(claim.id)
    slate.claim_phases[claim.id] = phase
    if previous is not None:
        slate.phase_counts[previous] -= 1
    if phase is not None:
        slate.phase_counts[phase] = slate.phase_counts.get(phase, 0) + 1
