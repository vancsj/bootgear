"""Two advisor seats: one launch command and one external coverage each (test-standard R004, R006)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from .gear_test_support import assignment_actions, batch_body
from .test_coordination import coordination, include_pi

__all__ = ["coordination"]
CONVERGE = ("converge", "converge")
CHECK = {"tell": "Read the caller", "searches": "Read caller and control",
         "positive_control": "The control returns a value"}
SHARED = "start-advisor {seat} {invitation}"
STRONG = "start-strong {seat} {invitation}"


class Review:
    """A coordinated review with one attack angle, its finder and r1 joined."""

    def __init__(self, fixture, seats: str, launchers: str, *extra: str, refuters=1):
        self.root, self.call, self.host = fixture
        config = self.root.parent / "seats-config.yaml"
        config.write_text("steps: {cut: none, escalate: false}\n"
                          f"parallelism: {{r2: {refuters}, max_workers: 5}}\n"
                          "angles: {disable: [downstream-consumer, inverse-reading, intended-or-decided, "
                          "guarded-or-provided-elsewhere, trigger-exists-today, already-settled-or-old, "
                          "convention-or-preference, existing-proof, evidence-sufficiency, "
                          "alternative-explanation, independent-derivation, source-authority, "
                          "point-in-time, provenance, reachability, absent-vs-default]}\n")
        settlement = self.root.parent / "seats-settlement.yaml"
        settlement.write_text(f"converge_seats: {seats}\n"
                              "advisor_roles:\n  roles: [refuter, gap-hunter]\n  brief: Act as this seat.\n"
                              f"  startup: deferred\n  launcher: {SHARED!r}\n"
                              + (f"  launchers: {launchers}\n" if launchers else ""))
        angles = self.root.parent / "seats-angles.yaml"
        angles.write_text("- {id: sample, tag: find, tell: sample, asks: sample}\n")
        self.call("main-a", "init")
        self.opened = self.call("main-a", "init", "--lenses", "example", "--angles", str(angles),
                                "--config", str(config), "--settlement", str(settlement), *extra,
                                route=CONVERGE)
        self.roster = {row["seat"]: row for row in self.opened["participants"]}
        for seat in ("finder", "r1"):
            self.call("main-a", "join", self.roster[seat]["invitation"], participant=seat)

    def act(self, seat, assignment, *actions, session="main-a"):
        participant = seat if session == "main-a" else None
        return self.call(session, "act", "--input", "-", participant=participant, route=CONVERGE,
                         body=batch_body(assignment, actions))

    def action(self, assignment, kind):
        return next(row["input"] for row in assignment_actions(assignment) if row["input"]["action"] == kind)

    def find(self, claim: bool, count=1):
        assignment = self.call("main-a", "poll", participant="finder")
        run = {**self.action(assignment, "find-run"), **CHECK}
        if not claim:
            self.act("finder", assignment, {**run, "result": "none"})
            return
        filed = {**self.action(assignment, "file"), "loc": "example.py:1", "claim": "The caller returns",
                 "trigger": "Call the route", "evidence": "Read the return", "tier": "traced"}
        claims = [{**filed, "loc": f"example.py:{index + 1}"} for index in range(count)]
        self.act("finder", assignment, *claims,
                 {**run, "result": [f"actions[{index}]" for index in range(count)]})

    def launch(self):
        """The next launch that main's poll gives, after it acknowledges earlier results."""
        result = self.call("main-a", "poll")
        while message := result.get("message_id"):
            result = self.call("main-a", "poll", "--ack", message)
        assert result.get("kind") == "launch", result
        return result

    def ready(self):
        return {row["seat"]: row for row in self.call("main-a", "status", route=CONVERGE)["ready"]}


def _command(launch):
    return launch["next"].split("; after success run ")[0].split()


@include_pi
def test_numbered_advisors_launch_with_role_templates_and_keep_separate_coverage(coordination):
    review = Review(coordination, "{r2: advisor}", "{r2: 'start-r2 {seat} {invitation}'}",
                    "--require-advisor", refuters=2)
    review.find(claim=True, count=2)
    gap_launch = review.launch()
    review.call("advisor-gap", "join", gap_launch["invitation"])
    review.act("gap-hunter", review.call("advisor-gap", "poll"), session="advisor-gap")
    fixed = review.call("main-a", "poll", participant="r1")
    review.act("r1", fixed, *[{**row["input"], "checks": [
        {"angle": "cited-but-unread", "evidence": "Read the caller", **CHECK}]}
        for row in assignment_actions(fixed) if row["input"]["action"] == "no-refutation"])
    invitations = []
    for seat in ("r2", "r2-2"):
        launch = review.launch()
        assert launch["seat"] == seat
        assert _command(launch) == ["start-r2", seat, launch["invitation"]]
        invitations.append(launch["invitation"])
        review.call("main-a", "launched", launch["invitation"])
        if seat == "r2-2":
            review.call("main-a", "fallback", seat, "launcher exited 1", route=CONVERGE,
                        error="requires an external advisor")
        review.call(f"advisor-{seat}", "join", launch["invitation"])
    assert len(set(invitations)) == 2
    for seat in ("r2", "r2-2"):
        fresh = review.call(f"advisor-{seat}", "poll")
        review.act(seat, fresh, {**review.action(fresh, "no-refutation"), "last": True, "checks": [
            {"angle": "second source", "evidence": "Read the control", **CHECK}]}, session=f"advisor-{seat}")
    review.call("main-a", "cutoff", route=CONVERGE)
    assert review.call("main-a", "gate", route=CONVERGE)["ok"]
    review.call("main-a", "finish", route=CONVERGE)
    for seat in ("r2", "r2-2"):
        assert review.call("main-a", "release", seat)["seat"] == seat


@pytest.mark.parametrize("inherited", [False, True], ids=["explicit-gap", "inherited-gap"])
@include_pi
def test_two_advisor_seats_have_two_launch_commands_and_each_needs_coverage(coordination, inherited):
    seats = "{r2: advisor}" if inherited else "{r2: advisor, gap-hunter: advisor}"
    launchers = "{r2: 'start-r2 {seat} {invitation}'}" if inherited else f"{{gap-hunter: {STRONG!r}}}"
    review = Review(coordination, seats, launchers, "--require-advisor")
    review.find(claim=not inherited)
    gap_launch = review.launch()
    invitation = review.ready()["gap-hunter"]["invitation"]
    assert _command(gap_launch) == ["start-r2" if inherited else "start-strong", "gap-hunter", invitation]
    review.call("advisor-gap", "join", invitation)
    gap = review.call("advisor-gap", "poll")
    assert gap["work"]["phase"] == "gap-hunt"
    review.act("gap-hunter", gap, session="advisor-gap")

    if inherited:
        assert "r2" not in review.ready()
        cutoff = review.call("main-a", "poll")
        assert cutoff["work"]["phase"] == "cutoff"
        review.call("main-a", "act", "--input", "-", route=CONVERGE,
                    body=batch_body(cutoff, [review.action(cutoff, "cutoff")]))
        assert review.call("main-a", "gate", route=CONVERGE)["ok"]
        review.call("main-a", "finish", route=CONVERGE)
        return

    attack = review.call("main-a", "poll", participant="r1")
    review.act("r1", attack, {**review.action(attack, "no-refutation"), "checks": [
        {"angle": "cited-but-unread", "evidence": "Read the caller", **CHECK}]})
    r2_launch = review.launch()
    invitation = review.ready()["r2"]["invitation"]
    assert _command(r2_launch) == ["start-advisor", "r2", invitation]
    # The gap hunter's coverage does not cover r2, which has work.
    review.call("main-a", "fallback", "r2", "launcher exited 1", route=CONVERGE,
                error="requires an external advisor")
    review.call("advisor-r2", "join", invitation)
    fresh = review.call("advisor-r2", "poll")
    review.act("r2", fresh, {**review.action(fresh, "no-refutation"), "last": True, "checks": [
        {"angle": "second source", "evidence": "Read the control", **CHECK}]}, session="advisor-r2")
    review.call("main-a", "cutoff", route=CONVERGE)
    assert review.call("main-a", "gate", route=CONVERGE)["ok"]
    review.call("main-a", "finish", route=CONVERGE)


@pytest.mark.parametrize("seat", ["r2", "gap-hunter"])
@include_pi
def test_optional_fallback_works_for_each_advisor_seat(coordination, seat):
    review = Review(coordination, "{r2: advisor, gap-hunter: advisor}", "")
    review.find(claim=True)
    assert _command(review.launch())[1] == "gap-hunter"
    if seat == "r2":
        invitation = review.ready()["gap-hunter"]["invitation"]
        review.call("advisor-gap", "join", invitation)
        review.act("gap-hunter", review.call("advisor-gap", "poll"), session="advisor-gap")
        attack = review.call("main-a", "poll", participant="r1")
        review.act("r1", attack, {**review.action(attack, "no-refutation"), "checks": [
            {"angle": "cited-but-unread", "evidence": "Read the caller", **CHECK}]})
        assert _command(review.launch())[1] == "r2"
    replacement = review.call("main-a", "fallback", seat, "launcher exited 1", route=CONVERGE)
    assert replacement["seat"] == seat and replacement["mechanism"] == "native_subagent"
    assert replacement["prompt"] and replacement["invitation"] not in replacement["prompt"]
    prose = review.call("main-a", "fallback", seat, "launcher exited 1", route=CONVERGE, prose=True)
    assert prose.startswith(replacement["prompt"])
    status = review.call("main-a", "status", route=CONVERGE)
    assert status["advisor_gaps"] == {seat: "launcher exited 1"}
    assert "launch" not in next(row for row in status["ready"] if row["seat"] == seat)
