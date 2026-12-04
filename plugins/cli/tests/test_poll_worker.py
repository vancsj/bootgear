"""Forward poll heartbeat worker failures to the waiting caller."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bootgear_cli import clikit, coordination, coordination_poll, participant_evidence


def test_worker_refusal_reaches_the_caller_with_its_message(tmp_path, monkeypatch):
    caller = coordination.Caller(tmp_path, "main-a", "codex", None)
    coordination.initialize(caller, coordination.DEFAULT_TIMEOUT)
    store = coordination.observe(caller)
    assert store is not None
    pulse = coordination_poll.Pulse(caller, 300, 1)
    pulse.store = store
    participant_evidence.start_poll(store, pulse.token)

    def refused(*_args, **_kwargs):
        clikit.refuse("participant evidence rejected the poll update")

    monkeypatch.setattr(participant_evidence, "refresh_poll", refused)
    monkeypatch.setattr(pulse.stop, "wait", lambda _timeout: False)
    pulse._run()

    with pytest.raises(clikit.Refusal) as error:
        pulse.check()
    assert "participant evidence rejected the poll update" in error.value.message
