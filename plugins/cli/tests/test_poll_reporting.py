"""Poll evidence, read-only reporting, and cache acceptance."""

from __future__ import annotations

import fcntl
import json
import re
import sys
import time
from pathlib import Path

import pytest

from .gear_test_support import assignment_actions

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bootgear_cli import coordination as store_api
from bootgear_cli import (
    coordination_discovery,
    coordination_poll,
    coordination_report,
    native_activity,
    participant_evidence,
)

from .gear_test_support import REPO, assert_poll_text, batch_body
from .test_coordination import _coordination_event, coordination, include_pi

__all__ = ["coordination"]

CONVERGE = ("converge", "converge")


@include_pi
def test_recent_live_advisor_does_not_request_resume(coordination):
    # Preserve work while the advisor starts its next tool.
    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "reviewer", "r2")["invitation"]
    assigned = call.plan("reviewer", "Check the caller")
    call("advisor-a", "join", invitation)
    assert call("advisor-a", "poll")["assignment_id"] == assigned["assignment_id"]
    call("advisor-a", "heartbeat")
    main = store_api.observe(store_api.Caller(root, "main-a", host, None))
    assert main is not None
    entry = main.state["seats"]["reviewer"]

    def age_poll(value, now):
        value["poll_at"] = now - 2

    participant_evidence._update(main.path, entry["occupant"], entry["generation"], age_poll)
    state = root / "main-a" / "store.json"
    before = state.read_bytes()
    report = call("main-a", "poll")
    assert report["status"] == "idle", report
    assert report["participants"]["reviewer"]["activeness"] == "inactive"
    for event in ("UserPromptSubmit", "PostToolUse", "Stop"):
        with (state.parent / ".lock").open("a") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            hook = _coordination_event(root, host, event, stop_hook_active=False)
        context = json.dumps(hook)
        assert "status: blocked" not in context
        assert "resume the advisor" not in context
        if event == "Stop":
            assert hook["decision"] == "block"
    assert state.read_bytes() == before

    def expire_poll(value, now):
        value["poll_at"] = now - participant_evidence.HEARTBEAT_TTL - 1

    participant_evidence._update(main.path, entry["occupant"], entry["generation"], expire_poll)
    resumed = call("main-a", "poll")
    assert resumed["status"] == "blocked"
    assert resumed["blocked"][0]["seat"] == "reviewer"
    wake = resumed["blocked"][0]["wake"]
    assert str(REPO) not in wake and "--host " + entry["occupant"]["host"] in wake
    assert "cli coordination poll" in wake
    assert state.read_bytes() == before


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
    initial = call("main-a", "poll")
    assert initial["status"] == "ready"
    assert " init " in initial["next"]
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


@pytest.mark.parametrize("coordination", [("codex", "claude")], indirect=True)
def test_codex_idle_wait_ends_before_tool_limit_and_can_restart(coordination, monkeypatch):
    from types import SimpleNamespace

    from bootgear_cli import coordination_cli

    root, call, host = coordination
    call("main-a", "init")
    invite = call("main-a", "reserve", "reader", "advisor")["invitation"]
    call("advisor-a", "join", invite)
    call.plan("reader", "Review changes")
    call("advisor-a", "poll")
    call("advisor-a", "heartbeat")
    clock = SimpleNamespace(now=round(time.monotonic()), time=time.time)
    start = clock.now
    clock.monotonic = lambda: clock.now
    clock.sleep = lambda _: setattr(clock, "now", clock.now + 5)
    monkeypatch.setattr(coordination_cli, "time", clock)
    wait = call("main-a", "poll", "--wait", "1700", in_process_wait=True, prose=True)
    assert 1700 <= clock.now - start < 1800
    assert wait.strip() and "exec_command" not in wait
    state = root / "main-a" / "store.json"
    before = state.read_bytes()
    with (state.parent / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for event in ("PostToolUse", "Stop"):
            assert not _coordination_event(root, host, event, stop_hook_active=False)
    assert state.read_bytes() == before
    store = store_api.observe(store_api.Caller(root, "main-a", host, None))
    assert store and not participant_evidence.poll_valid(store)[0]
    assert not participant_evidence.poll_valid(store, reminder=True, now=time.time() + 60)[0]
    for duration in ("0", "1"):
        output = call("main-a", "poll", "--wait", duration, in_process_wait=True, prose=True)
        assert ("exec_command" in output) == (duration == "0")
        with (state.parent / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            assert _coordination_event(root, host, "Stop", stop_hook_active=False)["decision"] == "block"
    assert state.read_bytes() == before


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

    def read():
        store = store_api.observe(caller)
        assert store is not None and store.seat == "main"
        with monkeypatch.context() as probe:
            probe.setattr(store_api, "_planner", discover)
            return coordination_discovery.read(store, time.monotonic() + 5)

    assert {row["seat"] for row in read()["ready"]} == {"finder"}
    assert not calls
    actions = {row["input"]["action"]: row["input"] for row in assignment_actions(assignment)}
    claim = call("main-a", "act", "--input", "-", participant="native-finder", route=CONVERGE,
                 body=batch_body(assignment, [{**actions["file"], "loc": "src/example.py:1",
                                               "claim": "Caller loses a value", "trigger": "Call the public route",
                                               "evidence": "Read the caller", "tier": "traced"}], complete=False))
    read()
    assert len(calls) == 1
    assert cache.read_bytes() == published
    slate = root / "main-a" / "slates" / f"{opened['slate']}.jsonl"
    claim_bytes = slate.read_bytes()
    call("main-a", "act", "--input", "-", participant="native-finder", route=CONVERGE,
         body=batch_body(assignment, [{**actions["find-run"], "tell": "Caller loses a value",
                                       "searches": "Read caller", "positive_control": "Read the control",
                                       "result": [claim["claims"][0]["claim"]]}], complete=False))
    assert slate.read_bytes() == claim_bytes
    assert {row["seat"] for row in read()["ready"]} == {"r1"}
    assert len(calls) == 2
    assert cache.read_bytes() == published
    call("main-a", "poll")
    assert cache.read_bytes() != published
    read()
    assert len(calls) == 2


@pytest.mark.parametrize("published", [False, True])
@pytest.mark.real_gear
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
    assert "owes: file x1; find-run x1; angle-na x1;" in report["reason"]
    assert "sample" not in report["reason"]
    assert_poll_text(report["reason"], host)
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in before} == before
    if published:
        assert (cache.read_bytes(), cache.stat().st_mtime_ns) == cached
    else:
        assert not cache.exists()


LENS_NAMES = ("correctness", "security", "architecture")
ANGLE_NAMES = ("first-angle", "second-angle", "third-angle")


def _crowded_finder(call, root):
    """The finder seat owes find work on three lenses and three angles, one assignment, and
    one unread message."""
    call("main-a", "init")
    config = root.parent / "crowded-config.yaml"
    config.write_text("steps: {cut: none, escalate: false, gap_hunt: false}\n")
    angles = root.parent / "crowded-angles.yaml"
    angles.write_text("".join(f"- {{id: {name}, tag: find, tell: {name} tell, asks: {name} ask}}\n"
                              for name in ANGLE_NAMES))
    call("main-a", "init", "--refuters", "1", "--lenses", ",".join(LENS_NAMES), "--angles", str(angles),
         "--config", str(config), route=CONVERGE)
    assignment = call.plan("finder", "Check the normal caller")
    message = call("main-a", "send", "finder", "Context only")
    return assignment["assignment_id"], message["message_id"]


def test_blocked_poll_json_keeps_every_subject(coordination):
    root, call, _host = coordination
    assignment_id, _ = _crowded_finder(call, root)
    result = call("main-a", "poll")
    [owner] = [row for row in result["blocked"] if row["seat"] == "finder"]
    subjects = owner["subjects"]
    assert sum(" angle " in subject for subject in subjects) >= 18
    assert any(f"lens {lens} angle {angle}" in subject for lens in LENS_NAMES for angle in ANGLE_NAMES
               for subject in subjects)
    assert f"{assignment_id}: Check the normal caller" in subjects
    assert any(re.fullmatch(r"m\d+: unread \w+", subject) for subject in subjects)


def test_discovery_discards_cache_without_terminal_state_schema(coordination, monkeypatch):
    root, call, host = coordination
    _open(call, root)
    call("main-a", "poll")
    cache = root / "main-a" / "discovery.json"
    old = json.loads(cache.read_text())
    old.pop("schema_version")
    old.pop("state")
    cache.write_text(json.dumps(old))
    monkeypatch.setenv("GEAR_ROOT", str(REPO))
    monkeypatch.setenv("BOOTGEAR_HOST", host)
    original = store_api._planner
    calls = []

    def planner(request, timeout):
        calls.append(request)
        return original(request, timeout)

    monkeypatch.setattr(store_api, "_planner", planner)
    store = store_api.observe(store_api.Caller(root, "main-a", host, None))
    assert store is not None
    result = coordination_discovery.read(store, time.monotonic() + 5, publish=True)
    assert result["state"] == "working"
    assert len(calls) == 1
    assert json.loads(cache.read_text())["schema_version"] == coordination_discovery.CACHE_SCHEMA
