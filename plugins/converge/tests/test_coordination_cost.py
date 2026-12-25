"""Whole claim checks and a single dispute exchange."""

from __future__ import annotations

import pytest
from converge import ledger, protocol, work

from conftest import BATCH_1, DISABLED, R1, R2, Converge


@pytest.mark.parametrize("limit,expected", [(1, 1), (10, 2), (225, 4), (450, 4)])
def test_fixed_checks_keep_each_claim_whole(cv: Converge, limit, expected):
    cv.ready(claims=4, config={"caps": {"checks_per_batch": limit, "fresh_eye": 2}})
    slate = ledger.read(cv.path(), "s1")
    assert protocol.table_batches(slate) == [list(BATCH_1)]
    package = work.package(slate, R1, "claude")
    assert len(package["items"]) == expected
    assert all(item["angles"] == list(BATCH_1) for item in package["items"])


def test_no_fixed_angles_starts_with_fresh_eyes(cv: Converge):
    cv.ready(config={"angles": {"disable": [*BATCH_1, *DISABLED]}})
    slate = ledger.read(cv.path(), "s1")
    assert protocol.table_batches(slate) == []
    package = work.package(slate, R2, "claude")
    assert [item["batch"] for item in package["items"]] == ["fresh-eye"]
