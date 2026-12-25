"""Polled decisions use the explicit public names (test-standard R004, R006)."""
from __future__ import annotations

import pytest

from .gear_test_support import assignment_actions, saved
from .test_converge_decisions import Review
from .test_coordination import coordination

__all__ = ["coordination"]


@pytest.mark.parametrize("decision", ["withdraw", "accept-reply", "reject-reply"])
def test_polled_new_names_preserve_targets_effects_and_idempotent_results(coordination, decision):
    review = Review(coordination)
    claim = review.file()
    attack = review.poll("r1")
    actions = {row["input"]["action"] for row in assignment_actions(attack)}
    assert "no-refutation" in actions
    assert "clean" not in actions
    review.attack()
    finder = review.poll("finder")
    stances = {row["input"]["stance"] for row in assignment_actions(finder)}
    assert stances == {"rebut", "withdraw"}
    if decision == "withdraw":
        selected = next(row for row in assignment_actions(finder) if row["input"]["stance"] == "withdraw")
        assert selected["target"]["claim"] == claim and "whole claim" in selected["effect"]
        result = review.act("finder", finder, selected["input"])
        assert result["claims"][0]["status"] == "killed"
        assert review.act("finder", finder, selected["input"]) == saved(result)
    else:
        review.reply("rebut")
        refuter = review.poll("r1")
        values = {row["input"]["verdict"] for row in assignment_actions(refuter)}
        assert values == {"accept-reply", "reject-reply"}
        selected = next(row for row in assignment_actions(refuter) if row["input"]["verdict"] == decision)
        assert selected["target"]["claim"] == claim and "rebuttal" in selected["effect"]
        evidence = {"evidence": "The caller ignores the return value"} if decision == "reject-reply" else {}
        result = review.act("r1", refuter, {**selected["input"], **evidence})
        assert result["claims"][0]["batch_state"] == "done"
        assert review.act("r1", refuter, {**selected["input"], **evidence}) == saved(result)


def test_no_refutation_actions_keep_ids_evidence_and_successive_assignments(coordination):
    review = Review(coordination)
    review.file()
    fixed = review.poll("r1")
    fixed_action = review.action(fixed, "no-refutation")
    checks = [{**row, "tell": "The source supports the claim", "evidence": "Read the return statement",
               "searches": "Read caller and control", "positive_control": "The control returns a value"}
              for row in fixed_action["checks"]]
    result = review.act("r1", fixed, {**fixed_action, "checks": checks})
    assert result["events"][0]["event"] == "no-refutation"
    assert result["claims"][0]["batch_state"] == "done"
    path = review.root / "main-a/slates" / f"{review.slate}.jsonl"
    fixed_bytes = path.read_bytes()
    repeated = review.act("r1", fixed, {**fixed_action, "checks": checks})
    assert repeated["events"] == saved(result)["events"]
    assert repeated["assignment"] == result["assignment"]
    assert repeated["next_work"]["assignment_id"] == result["next_work"]["assignment_id"]
    assert "definitions" not in repeated["next_work"]["work"]
    assert "templates" not in repeated["next_work"]["work"]
    assert path.read_bytes() == fixed_bytes
    fresh = review.poll("r1")
    assert fresh["assignment_id"] != fixed["assignment_id"]
    fresh_action = review.action(fresh, "no-refutation")
    assert fresh_action["batch"] == "fresh-eye"
    checks = [{**checks[0], "angle": "return ownership"}]
    result = review.act("r1", fresh, {**fresh_action, "checks": checks, "last": True})
    assert result["claims"][0]["status"] == "survived"
    assert result["claims"][0]["batch_state"] == "done"
    fresh_bytes = path.read_bytes()
    assert review.act("r1", fresh, {**fresh_action, "checks": checks, "last": True}) == saved(result)
    assert path.read_bytes() == fresh_bytes
