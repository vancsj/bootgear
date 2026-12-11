"""Describe claim targets and the effects of recorded decisions."""
from __future__ import annotations

from typing import Any

from . import protocol
from .model import Claim, Slate


def kind(claim: Claim) -> str:
    return "assertion" if claim.is_assertion else "finding"


def target(claim: Claim) -> str:
    return "quoted statement" if claim.is_assertion else "reported defect"


def describe(claim: Claim, value: dict[str, Any]) -> dict[str, Any]:
    effect = None
    action = value["action"]
    if action == "reply":
        if value["stance"] == "withdraw":
            effect = "withdraw the whole claim, including its other batches"
        else:
            effect = "rebut this batch's refutation with new evidence"
    elif action == "verdict":
        if value["verdict"] == "accept-reply":
            effect = "accept the finder's rebuttal and close this batch; an earlier disputed claim state remains disputed"
        else:
            effect = "reject the finder's rebuttal; the finder must reply again in this batch"
    if effect is None:
        return {}
    return {"target": {"claim": claim.id, "kind": kind(claim), "batch": value["batch"]},
            "truth_target": target(claim), "effect": effect}


def result(slate: Slate, event: dict[str, Any]) -> dict[str, Any]:
    claim_id = event.get("id") if event["event"] == "file" else event.get("claim")
    claim = slate.claims.get(claim_id) if isinstance(claim_id, str) else None
    if claim is None:
        return {}
    state = {"claim": claim.id, "kind": kind(claim), "status": claim.state.status}
    if (batch := event.get("batch")) is not None:
        state.update(batch=batch, batch_state=protocol.batch_state(slate, claim, batch))
    return {"claim_state": state}


def lines(data: dict[str, Any]) -> list[str]:
    if state := data.get("claim_state"):
        return ["CLAIM " + " ".join(f"{key}={value}" for key, value in state.items())]
    return []
