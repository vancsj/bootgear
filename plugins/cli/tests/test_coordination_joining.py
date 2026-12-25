"""Launch confirmation and replacement through the public coordination route."""
from __future__ import annotations

import json
import time

import pytest
from bootgear_cli import coordination as api

from .test_coordination import coordination, include_pi

__all__ = ["coordination"]


def snapshot(caller):
    store = api.observe(caller)
    assert store is not None
    return store


@include_pi
def test_launch_confirmation_tracks_current_invitation(coordination):
    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    caller = api.Caller(root, "main-a", host, None)
    assert "launched_at" not in snapshot(caller).state["seats"]["worker"]
    assert call("main-a", "poll")["status"] not in {"joining", "join-overdue"}
    call("main-a", "launched", invitation)
    first = snapshot(caller).state["seats"]["worker"]["launched_at"]
    call("main-a", "launched", invitation)
    assert snapshot(caller).state["seats"]["worker"]["launched_at"] == first
    waiting = call("main-a", "poll")
    assert waiting["status"] == "joining"
    with api.transaction(caller) as store:
        store.state["seats"]["worker"]["launched_at"] = time.time() - 300
    overdue = call("main-a", "poll")
    assert overdue["status"] == "join-overdue"
    assert "original agent" in overdue["next"]
    assert snapshot(caller).state["seats"]["worker"]["invitation"] == invitation.split("/")[1]
    call("main-a", "join", invitation, participant="worker")
    assert "launched_at" not in snapshot(caller).state["seats"]["worker"]
    call("main-a", "launched", invitation)
    call("main-a", "release", "worker")
    assert "launched_at" not in snapshot(caller).state["seats"]["worker"]
    fresh = call("main-a", "replace", "worker")["invitation"]
    before = snapshot(caller).state
    call("main-a", "launched", invitation, error=True)
    assert snapshot(caller).state == before
    assert fresh != invitation


@include_pi
@pytest.mark.parametrize("intended", ["advisor", "native_subagent", "unrelated"])
def test_replacement_restores_roster_mechanism_and_keeps_work(coordination, intended):
    root, call, host = coordination
    call("main-a", "init")
    call("main-a", "reserve", "worker", "r2")
    caller = api.Caller(root, "main-a", host, None)
    with api.transaction(caller) as store:
        active = api.activate(store, "example", "converge", "plan")
        active.update(roster={} if intended == "unrelated" else {"worker": "r2"},
                      advisors=["worker"] if intended == "advisor" else [],
                      advisor_gaps={"worker": "launch failed"})
        store.state["seats"]["worker"]["mechanism"] = "native_subagent" if intended == "advisor" else "advisor"
    pending = call.plan("worker", "Read the saved work")
    replaced = call("main-a", "replace", "worker")
    state = snapshot(caller).state
    assert state["assignments"][pending["assignment_id"]]["status"] == "open"
    if intended != "unrelated":
        assert state["seats"]["worker"]["mechanism"] == intended
        assert "worker" not in state["slates"]["example"]["advisor_gaps"]
    assert ("join_command" in replaced) == (intended == "native_subagent")
    if intended == "advisor":
        call("main-a", "join", replaced["invitation"], participant="wrong", error="external advisor")
        call("advisor-a", "join", replaced["invitation"])
        assert call("advisor-a", "poll")["assignment_id"] == pending["assignment_id"]
    elif intended == "native_subagent":
        call("advisor-a", "join", replaced["invitation"], error="native participant")
        call("main-a", "join", replaced["invitation"], participant="worker")
        assert call("main-a", "poll", participant="worker")["assignment_id"] == pending["assignment_id"]


@include_pi
def test_launch_confirmation_rejects_wrong_owner_and_participant(coordination):
    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    caller = api.Caller(root, "main-a", host, None)
    before = snapshot(caller).state
    call("main-a", "launched", "wrong/" + invitation.split("/")[1], error=True)
    assert snapshot(caller).state == before
    call("main-a", "join", invitation, participant="worker")
    call("main-a", "launched", invitation, participant="worker", error="main")


@include_pi
def test_waiting_poll_wakes_when_join_is_overdue(coordination):
    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    call("main-a", "launched", invitation)
    caller = api.Caller(root, "main-a", host, None)
    with api.transaction(caller) as store:
        store.state["seats"]["worker"]["launched_at"] = time.time() - 299.9
    assert call("main-a", "poll", "--wait", "1")["status"] == "join-overdue"


@include_pi
def test_joining_report_preserves_launch_progress_on_active_roster(coordination, monkeypatch):
    from bootgear_cli import (
        coordination_discovery,
        coordination_report,
        native_activity,
    )

    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    caller = api.Caller(root, "main-a", host, None)
    with api.transaction(caller) as store:
        active = api.activate(store, "example", "converge", "plan")
        active.update(roster={"worker": "finder"})
    call("main-a", "launched", invitation)
    monkeypatch.setattr(coordination_discovery, "read", lambda *args, **kwargs: {
        "ready": [{"seat": "worker", "subjects": ["find-run"]}], "state": "working"})
    monkeypatch.setattr(native_activity, "read_all", lambda *args, **kwargs: {"participants": {}, "refreshes": []})
    report = coordination_report.compute(snapshot(caller), time.monotonic() + 1)
    assert report["status"] == "joining"
    text = "\n".join(coordination_report.lines(report))
    assert "joining" in text
    assert "start the participant" not in text


@include_pi
def test_hook_reports_joining_without_duplicate_start_advice(coordination):
    from .test_coordination import _coordination_event

    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    call.plan("worker", "Read the caller")
    call("main-a", "launched", invitation)
    result = _coordination_event(root, host, "Stop", stop_hook_active=False)
    text = str(result)
    assert "joining" in text
    assert "start the participant" not in text


@pytest.mark.parametrize("coordination", [("pi", "claude")], indirect=True)
def test_managed_pi_keeps_joining_recovery_guidance(coordination, monkeypatch):
    monkeypatch.setenv("BOOTGEAR_PI_MANAGED", "1")
    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    call("main-a", "launched", invitation)
    assert "original agent" in call("main-a", "poll")["next"]
    caller = api.Caller(root, "main-a", host, None)
    with api.transaction(caller) as store:
        store.state["seats"]["worker"]["launched_at"] = time.time() - 300
    assert "original agent" in call("main-a", "poll")["next"]


@include_pi
def test_release_preserves_a_vacant_seat_and_only_pending_launches_need_recovery(coordination):
    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    caller = api.Caller(root, "main-a", host, None)
    for launched in (False, True):
        if launched:
            call("main-a", "launched", invitation)
        before = snapshot(caller).state
        refused = json.loads(call("main-a", "release", "worker", error=True))["error"]
        assert snapshot(caller).state == before
        assert ("replace worker" in refused.get("next", "")) == launched
    assert call("main-a", "replace", "worker")["invitation"] != invitation
    assert call("main-a", "poll")["status"] != "joining"
