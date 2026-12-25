"""A slate from an older converge version: clear refusal and abort (test-standard R004, R006)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bootgear_cli import coordination as store_api

from .gear_test_support import batch_body
from .test_converge_decisions import CONVERGE, Review
from .test_coordination import coordination, include_pi

__all__ = ["coordination"]


def _make_older(review: Review) -> None:
    """The slate and its store record as the older version wrote them."""
    path = review.root / "main-a" / "slates" / f"{review.slate}.jsonl"
    lines = path.read_text().splitlines(keepends=True)
    init = json.loads(lines[0])
    del init["seat_model"]
    path.write_text(json.dumps(init) + "\n" + "".join(lines[1:]))
    caller = store_api.Caller(review.root, "main-a", review.host, None)
    with store_api.transaction(caller) as store:
        record = store_api.active_slate(store)
        assert record is not None
        del record["advisor_launches"]
        record["advisor_launch"] = None


@include_pi
def test_an_older_slate_is_refused_with_cause_and_next_action_and_can_be_aborted(coordination):
    review = Review(coordination)
    assignment = review.poll("finder")
    _make_older(review)
    cause = "was opened by an older converge version"
    detail = review.call("main-a", "status", route=CONVERGE, error=cause)
    assert "abort" in detail and "init" in detail
    review.call("main-a", "poll", error=cause)
    review.call("main-a", "finish", route=CONVERGE, error=cause)
    review.call("main-a", "act", "--input", "-", participant="finder", route=CONVERGE,
                body=batch_body(assignment, [review.action(assignment, "find-run")]), error=cause)
    aborted = review.call("main-a", "abort", review.slate, "--reason", "Older slate", route=CONVERGE)
    assert aborted["status"] == "aborted"
    assert "converge init" in aborted["next"]
    assert "--corrects" not in aborted["next"]
    assert review.call("main-a", "abort", review.slate, "--reason", "Retry", route=CONVERGE) == aborted
    review.call("main-a", "init", "--corrects", review.slate, "--correction-reason", "Older slate",
                "--lenses", "example", "--angles", str(review.angles), route=CONVERGE, error=cause)
    assert review.open()["slate"] != review.slate
