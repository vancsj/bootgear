"""Decision targets and effects through public Gear (test-standard R004, R006)."""
from __future__ import annotations

import json

import pytest
import yaml

from .gear_test_support import REPO
from .test_coordination import coordination

__all__ = ["coordination"]
CONVERGE = ("converge", "converge")
CHECK = {"tell": "Read the caller", "evidence": "The caller returns the value",
         "searches": "Read caller and control", "positive_control": "The control returns a value"}


class Review:
    def __init__(self, fixture, mode="finding", refuters=1):
        self.root, self.call, self.host = fixture
        self.call("main-a", "init")
        builtin = yaml.safe_load((REPO / "plugins/converge/src/converge/angles/builtin.yaml").read_text())
        disabled = [row["id"] for row in builtin if row["tag"] == "attack" and row["id"] != "cited-but-unread"]
        self.config = self.root.parent / "decisions-config.yaml"
        self.config.write_text(yaml.safe_dump({"steps": {"cut": "none", "escalate": False, "gap_hunt": False},
                                              "angles": {"disable": disabled},
                                              "parallelism": {"finder": 1, "r1": 1, "r2": 1, "max_workers": 3}}))
        self.angles = self.root.parent / "decisions-angles.yaml"
        self.angles.write_text("- {id: sample, tag: find, tell: sample, asks: sample}\n")
        self.mode, self.refuters = mode, refuters
        self.opened = self.open()
        self.slate = self.opened["slate"]
        for row in self.opened["participants"]:
            if row.get("invitation"):
                self.call("main-a", "join", row["invitation"], participant=row["seat"])

    def open(self, *extra, **kwargs):
        lenses = [] if self.mode == "claim" else ["--lenses", "example"]
        return self.call("main-a", "init", "--mode", self.mode, "--refuters", str(self.refuters),
                         *lenses, "--config", str(self.config), "--angles", str(self.angles), *extra,
                         route=CONVERGE, **kwargs)

    def poll(self, seat):
        return self.call("main-a", "poll", participant=seat)

    def act(self, seat, assignment, action, **fields):
        return self.call("main-a", "act", "--input", "-", participant=seat, route=CONVERGE,
                         body=json.dumps({**action, **fields, "assignment_id": assignment["assignment_id"]}))

    def finish_assignment(self, seat, assignment):
        self.call("main-a", "complete", assignment["assignment_id"], participant=seat)

    def action(self, assignment, kind, **match):
        return next(row["input"] for row in assignment["work"]["actions"]
                    if row["input"]["action"] == kind
                    and all(row["input"].get(key) == value for key, value in match.items()))

    def file(self):
        assignment = self.poll("finder")
        action = self.action(assignment, "file")
        result = self.act("finder", assignment, action, loc="example.py:1", claim="The caller returns its value",
                          trigger="Call the public route", evidence="Read the return statement", tier="traced")
        for row in assignment["work"]["actions"]:
            value = row["input"]
            if value["action"] == "find-run":
                self.act("finder", assignment, value, **{key: val for key, val in CHECK.items() if key != "evidence"},
                         result=[result["id"]] if value["lens"] == action["lens"] else "none")
        self.finish_assignment("finder", assignment)
        return result["id"]

    def attack(self, seat="r1", fresh=False):
        assignment = self.poll(seat)
        action = self.action(assignment, "attack")
        self.act(seat, assignment, action, **CHECK,
                 angle="return ownership" if fresh else "cited-but-unread", **({"last": True} if fresh else {}))
        self.finish_assignment(seat, assignment)
        return assignment

    def reply(self, stance, evidence="A separate caller returns the value"):
        assignment = self.poll("finder")
        result = self.act("finder", assignment, self.action(assignment, "reply", stance=stance),
                          **({"evidence": evidence} if stance == "rebut" else {}))
        self.finish_assignment("finder", assignment)
        return result

    def verdict(self, verdict):
        assignment = self.poll("r1")
        result = self.act("r1", assignment, self.action(assignment, "verdict", verdict=verdict),
                          **({"evidence": "The caller ignores the value"} if verdict == "reject-reply" else {}))
        self.finish_assignment("r1", assignment)
        return result


@pytest.mark.parametrize("mode,kind", [("finding", "finding"), ("claim", "assertion")])
def test_decision_work_names_truth_target_effect_and_result(coordination, mode, kind):
    review = Review(coordination, mode)
    claim = review.file()
    assignment = review.attack()
    item = assignment["work"]["items"][0]
    assert item["kind"] == kind
    assert item["truth_target"] == ("quoted statement" if kind == "assertion" else "reported defect")
    assert item["reviewers"] == {"fixed": "r1", "fresh_eye": "r1"}
    reply = review.poll("finder")
    withdrawal = next(row for row in reply["work"]["actions"] if row["input"].get("stance") == "withdraw")
    assert withdrawal["target"] == {"claim": claim, "kind": kind, "batch": 1}
    assert "whole claim" in withdrawal["effect"]
    assert "other batches" in withdrawal["effect"]
    result = review.act("finder", reply, withdrawal["input"])
    assert result["claim_state"] == {"claim": claim, "kind": kind, "status": "killed",
                                      "batch": 1, "batch_state": "killed"}
    assert review.act("finder", reply, withdrawal["input"]) == result


def test_verdict_effects_keep_prior_dispute_and_supply_saved_reviewers(coordination):
    review = Review(coordination, refuters=1)
    claim = review.file()
    review.attack()
    review.reply("rebut")
    assignment = review.poll("r1")
    rows = {row["input"]["verdict"]: row for row in assignment["work"]["actions"]}
    assert "accept" in rows["accept-reply"]["effect"] and "rebuttal" in rows["accept-reply"]["effect"]
    assert "reject" in rows["reject-reply"]["effect"] and "rebuttal" in rows["reject-reply"]["effect"]
    rejected = review.verdict("reject-reply")
    assert rejected["claim_state"]["batch_state"] == "awaiting-reply-2"
    review.reply("rebut", evidence="Another return statement proves the result")
    fresh = review.poll("r1")
    assert fresh["work"]["items"][0]["reviewers"] == {"fixed": "r1", "fresh_eye": "r1"}
    assert "Ask main which reviewers" not in fresh["message"]
    review.attack(fresh=True)
    review.reply("rebut", evidence="The fresh caller returns the result")
    accepted = review.verdict("accept-reply")
    assert accepted["claim_state"] == {"claim": claim, "kind": "finding", "status": "disputed",
                                       "batch": "fresh-eye", "batch_state": "done"}


def test_default_two_refuter_roster_supplies_each_saved_reviewer(coordination):
    review = Review(coordination, refuters=2)
    review.file()
    assignment = review.poll("r1")
    assert assignment["work"]["items"][0]["reviewers"] == {"fixed": "r1", "fresh_eye": "r2"}
