"""Role rules: the finder never attacks or cuts its claim, refuters and cutters are disjoint
per claim, the orchestrator writes neither."""
from __future__ import annotations

from conftest import BATCH_1, FINDER, MAIN, Converge


def test_finder_cannot_cut_own_claim(cv: Converge) -> None:
    cv.ready(cut="before")
    err = cv.cut("F001", 1, FINDER, when="before", code=2).stderr
    assert "cut: finder filed F001 and may not cut it" in err

    before = cv.path().read_bytes()
    assert "the orchestrator never writes cut" in cv.cut("F001", 1, MAIN, when="before", code=2).stderr
    assert any("orchestrator never writes attack" in p for p in cv.check("F001", BATCH_1[0], agent=MAIN))
    assert cv.path().read_bytes() == before
