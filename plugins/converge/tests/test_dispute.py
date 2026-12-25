"""Collect all checks before one finder exchange and one refuter verdict."""
from __future__ import annotations

import pytest
from converge import ledger, protocol, work

from conftest import BATCH_1, FINDER, R1, R2, Converge


def _slate(cv):
    return ledger.read(cv.path(), "s1")


def _reply(cv, batch: int | str = 1, stance="rebut", text=None):
    evidence = f"The independent caller confirms batch {batch}."
    fields = {"evidence": evidence, "evidence_sha256": ledger.evidence_hash(evidence)} if stance == "rebut" else {}
    if text:
        fields["text"] = text
    return cv.append("reply", FINDER, claim="F001", batch=batch, stance=stance, **fields)


@pytest.mark.parametrize("verdict,status", [("accept-reply", "survived"), ("reject-reply", "disputed")])
def test_one_reply_and_verdict_finish_each_dispute(cv: Converge, verdict, status):
    cv.ready()
    cv.batch_1(refuted=BATCH_1[:2])
    cv.fresh_eye()
    assert _reply(cv) == []
    assert cv.append("verdict", R1, claim="F001", batch=1, verdict=verdict, evidence="Read the caller") == []
    slate = _slate(cv)
    claim = slate.claims["F001"]
    assert protocol.next_batch(slate, claim) is None
    assert claim.state.status == status
    assert len([row for row in claim.state.attacks[1] if row["outcome"] == "refuted"]) == 2
    assert _reply(cv)
    assert _reply(cv, stance="withdraw")
    assert _slate(cv).claims["F001"].state.status == status


def test_finder_receives_fixed_and_fresh_disputes_in_one_assignment(cv: Converge):
    cv.ready()
    cv.batch_1(refuted=BATCH_1[:2])
    assert any(all(part in item for part in ('fixed', 'fresh-eye')) for item in _reply(cv))
    assert cv.check("F001", "independent caller", agent=R2, batch="fresh-eye", outcome="refuted", last=True) == []
    package = work.package(_slate(cv), FINDER, "claude")
    assert [item["batch"] for item in package["items"]] == [1, "fresh-eye"]
    assert len(package["items"][0]["attacks"]) == len(BATCH_1)
    assert _reply(cv) == []
    assert any(all(part in item for part in ('finder', 'replies')) for item in cv.append(
        "verdict", R1, claim="F001", batch=1, verdict="accept-reply"))
    assert _reply(cv, "fresh-eye") == []
    assert cv.append("verdict", R1, claim="F001", batch=1, verdict="reject-reply", evidence="Read caller") == []
    assert cv.append("verdict", R2, claim="F001", batch="fresh-eye", verdict="accept-reply") == []
    assert _slate(cv).claims["F001"].state.status == "disputed"


def test_withdrawal_kills_the_whole_claim(cv: Converge):
    cv.ready()
    cv.batch_1(refuted=(BATCH_1[0],))
    cv.fresh_eye()
    assert _reply(cv, stance="withdraw") == []
    assert not _slate(cv).claims["F001"].live
    assert cv.check("F001", "new path", agent=R2, batch="fresh-eye")


def test_accepted_reply_preserves_the_revised_text(cv: Converge):
    cv.ready()
    cv.batch_1(refuted=(BATCH_1[0],))
    cv.fresh_eye()
    text = "The caller loses the value when None reaches it."
    assert _reply(cv, text=text) == []
    assert cv.append("verdict", R1, claim="F001", batch=1, verdict="accept-reply") == []
    assert _slate(cv).claims["F001"].text == text
