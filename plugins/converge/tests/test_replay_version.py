"""Replay versions preserve valid snapshots (test-standard R001, R004, R006)."""

from __future__ import annotations

import json

import pytest
from converge import config, ledger, model

from conftest import Converge


def test_previous_replay_contract_has_a_public_recovery_answer(cv: Converge, monkeypatch) -> None:
    with monkeypatch.context() as earlier:
        earlier.setattr(model, "SEAT_MODEL", 3)
        cv.init()
    before = cv.path().read_bytes()
    result = cv.ok("status", "s1", "--json", code=2)
    assert "older converge version" in result.stderr
    assert " abort " in result.stderr and " init" in result.stderr
    assert "corrupt" not in result.stderr
    assert cv.path().read_bytes() == before


def test_older_snapshot_skips_new_config_and_cap_checks(cv: Converge, monkeypatch):
    cv.init()
    before = cv.path().read_bytes()
    assert ledger.read(cv.path(), "s1").config["caps"]["agents"] == model.MAX_AGENTS
    monkeypatch.setattr(model, "SEAT_MODEL", model.SEAT_MODEL + 1)
    monkeypatch.setattr(model, "MAX_AGENTS", model.MAX_AGENTS - 1)
    monkeypatch.setitem(config.SCHEMA, "caps", (*config.SCHEMA["caps"], "new_limit"))
    with pytest.raises(ledger.OlderSlate):
        ledger.read(cv.path(), "s1")
    assert cv.path().read_bytes() == before


def test_later_snapshot_requires_a_matching_reader(cv: Converge, monkeypatch):
    cv.init()
    before = cv.path().read_bytes()
    monkeypatch.setattr(model, "SEAT_MODEL", model.SEAT_MODEL - 1)
    with pytest.raises(ledger.NewerSlate):
        ledger.read(cv.path(), "s1")
    assert cv.path().read_bytes() == before


@pytest.mark.parametrize("marker", [0, -1, True, float(model.SEAT_MODEL), str(model.SEAT_MODEL), None])
def test_malformed_version_is_damage(cv: Converge, marker):
    cv.init()
    event = json.loads(cv.path().read_text())
    event["seat_model"] = marker
    cv.path().write_text(json.dumps(event) + "\n")
    with pytest.raises(ledger.LedgerError) as refused:
        ledger.read(cv.path(), "s1")
    assert type(refused.value) is ledger.LedgerError


def test_bad_sequence_is_damage_even_with_an_older_marker(cv: Converge):
    cv.init()
    event = json.loads(cv.path().read_text())
    event.update(seq=2, seat_model=model.SEAT_MODEL - 1)
    cv.path().write_text(json.dumps(event) + "\n")
    with pytest.raises(ledger.LedgerError) as refused:
        ledger.read(cv.path(), "s1")
    assert type(refused.value) is ledger.LedgerError
