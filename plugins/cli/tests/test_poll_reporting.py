"""Poll evidence, read-only reporting, and cache acceptance (test-standard R001, R006)."""

from __future__ import annotations

import fcntl
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bootgear_cli import coordination as store_api
from bootgear_cli import (
    coordination_discovery,
    coordination_poll,
    coordination_report,
    native_activity,
    participant_evidence,
)

from .gear_test_support import REPO
from .test_coordination import _coordination_event, coordination

__all__ = ["coordination"]

CONVERGE = ("converge", "converge")


def _state(root):
    return json.loads((root / "main-a" / "store.json").read_text())


def _open(call, root):
    call("main-a", "init")
    config = root.parent / "report-config.yaml"
    config.write_text("steps: {cut: none, escalate: false, gap_hunt: false}\n")
    angles = root.parent / "report-angles.yaml"
    angles.write_text("- {id: sample, tag: find, tell: sample tell, asks: sample question}\n")
    return call("main-a", "init", "--refuters", "1", "--lenses", "example", "--angles", str(angles),
                "--config", str(config), route=CONVERGE)


@pytest.mark.parametrize("age", [599, 600, 601, None])
def test_blocked_poll_age_uses_exact_stale_boundary(coordination, monkeypatch, age):
    root, call, _host = coordination
    call("main-a", "init")
    call("main-a", "reserve", "finder", "finder")
    call.plan("finder", "Check the normal caller")
    now = time.time()
    poll_at = now - age if age is not None else None
    participants = {
        "main": {"liveness": "live", "activeness": "inactive", "poll_at": None},
        "finder": {"liveness": "not-live", "activeness": "inactive", "poll_at": poll_at},
    }
    monkeypatch.setattr(native_activity, "read_all", lambda *_, **__: {"participants": participants,
                                                                          "refreshes": []})
    monkeypatch.setattr(coordination_report.time, "time", lambda: now)
    store = store_api.observe(store_api.Caller(root, "main-a", _host, None))
    assert store is not None and store.seat == "main"
    result = coordination_report.compute(store, time.monotonic() + 5)
    assert result["status"] == "blocked", result
    [owner] = result["blocked"]
    assert owner["seat"] == "finder"
    assert owner["last_poll_age"] == age
    assert owner["stale"] is (age is not None and age > 600)
    text = "\n".join(coordination_report.lines(result))
    assert ("STALE" in text) is (age is not None and age > 600)
    assert ("never-polled" in text) is (age is None)


def test_heartbeat_command_and_poll_keep_separate_timestamps(coordination):
    root, call, host = coordination
    call("main-a", "init")
    index = root / "main-a" / "store.json"
    before = index.read_bytes()
    assert call("main-a", "poll")["status"] == "idle"
    caller = store_api.Caller(root, "main-a", host, None)
    store = store_api.observe(caller)
    assert store is not None
    polled = participant_evidence.read_all(store)["participants"]["main"]
    assert polled["poll_at"] > 0
    assert polled["heartbeat_at"] is None
    assert call("main-a", "heartbeat")["status"] == "live"
    heartbeat = participant_evidence.read_all(store)["participants"]["main"]
    assert heartbeat["poll_at"] == polled["poll_at"]
    assert heartbeat["heartbeat_at"] > 0
    assert index.read_bytes() == before


def test_duplicate_live_poll_refuses_and_retains_work(coordination):
    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "finder", "finder")["invitation"]
    assignment = call.plan("finder", "Check the caller")
    caller = store_api.Caller(root, "main-a", host, None)
    with coordination_poll.Pulse(caller, 300, 5):
        before = _state(root)
        detail = call("main-a", "poll", error="poll heartbeat is already fresh")
        assert "fresh" in detail
        assert _state(root) == before
    main_store = store_api.observe(caller)
    assert main_store is not None
    assert not participant_evidence.poll_valid(main_store)[0]
    call("main-a", "join", invitation, participant="native-finder")
    received = call("main-a", "poll", participant="native-finder")
    assert received["assignment_id"] == assignment["assignment_id"]
    assert received["message"] == "Check the caller"


def test_discovery_cache_reuses_and_invalidates_claim_and_workflow_inputs(coordination, monkeypatch):
    root, call, host = coordination
    opened = _open(call, root)
    finder = next(row for row in opened["participants"] if row["seat"] == "finder")
    call("main-a", "join", finder["invitation"], participant="native-finder")
    assignment = call("main-a", "poll", participant="native-finder")
    call("main-a", "poll")
    cache = root / "main-a" / "discovery.json"
    published = cache.read_bytes()
    caller = store_api.Caller(root, "main-a", host, None)
    monkeypatch.setenv("GEAR_ROOT", str(REPO))
    monkeypatch.setenv("BOOTGEAR_HOST", host)
    planner = store_api._planner
    calls = []

    def discover(request, timeout):
        assert request["discover"] is True
        calls.append(request)
        return planner(request, timeout)

    monkeypatch.setattr(store_api, "_planner", discover)

    def read():
        store = store_api.observe(caller)
        assert store is not None and store.seat == "main"
        return coordination_discovery.read(store, time.monotonic() + 5)

    assert {row["seat"] for row in read()["ready"]} == {"finder"}
    assert not calls
    actions = {row["input"]["action"]: row["input"] for row in assignment["work"]["actions"]}
    claim = call("main-a", "act", "--input", "-", participant="native-finder", route=CONVERGE,
                 body=json.dumps({**actions["file"], "assignment_id": assignment["assignment_id"],
                                  "loc": "src/example.py:1", "claim": "Caller loses a value",
                                  "trigger": "Call the public route", "evidence": "Read the caller",
                                  "tier": "traced"}))
    read()
    assert len(calls) == 1
    assert cache.read_bytes() == published
    slate = root / "main-a" / "slates" / f"{opened['slate']}.jsonl"
    claim_bytes = slate.read_bytes()
    call("main-a", "act", "--input", "-", participant="native-finder", route=CONVERGE,
         body=json.dumps({**actions["find-run"], "assignment_id": assignment["assignment_id"],
                          "tell": "Caller loses a value", "searches": "Read caller",
                          "positive_control": "Read the control", "result": [claim["id"]]}))
    assert slate.read_bytes() == claim_bytes
    assert {row["seat"] for row in read()["ready"]} == {"r1"}
    assert len(calls) == 2
    assert cache.read_bytes() == published
    call("main-a", "poll")
    assert cache.read_bytes() != published
    read()
    assert len(calls) == 2


@pytest.mark.parametrize("published", [False, True])
def test_hook_reports_active_slate_with_store_lock_held(coordination, published):
    root, call, host = coordination
    opened = _open(call, root)
    if published:
        assert call("main-a", "poll")["status"] == "blocked"
    directory = root / "main-a"
    state = directory / "store.json"
    slate = directory / "slates" / f"{opened['slate']}.jsonl"
    cache = directory / "discovery.json"
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (state, slate)}
    cached = (cache.read_bytes(), cache.stat().st_mtime_ns) if published else None
    with (directory / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        report = _coordination_event(root, host, "Stop", stop_hook_active=False)
    assert report["decision"] == "block"
    assert "finder" in report["reason"]
    assert "sample" in report["reason"]
    assert "poll --wait 300" in report["reason"]
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in before} == before
    if published:
        assert (cache.read_bytes(), cache.stat().st_mtime_ns) == cached
    else:
        assert not cache.exists()
