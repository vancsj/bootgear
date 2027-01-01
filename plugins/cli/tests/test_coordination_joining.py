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


@pytest.mark.parametrize("surface", ["hook", "report"])
@include_pi
def test_joining_report_preserves_launch_progress_on_active_roster(coordination, monkeypatch, surface):
    from bootgear_cli import (
        coordination_discovery,
        coordination_report,
        native_activity,
    )

    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    if surface == "hook":
        from .test_coordination import _coordination_event

        call.plan("worker", "Read the caller")
        call("main-a", "launched", invitation)
        text = str(_coordination_event(root, host, "Stop", stop_hook_active=False))
        assert "joining" in text
        assert "start the participant" not in text
        return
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


@include_pi
def test_overdue_vacant_seat_keeps_runnable_join_and_first_owner(coordination):
    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    call("main-a", "launched", invitation)
    caller = api.Caller(root, "main-a", host, None)
    with api.transaction(caller) as store:
        store.state["seats"]["worker"].update(mechanism="native_subagent", launched_at=time.time() - 301)
    report = call("main-a", "poll", "--wait", "1")
    assert report["status"] == "join-overdue"
    assert invitation in report["next"] and "join " in report["next"]
    call("main-a", "join", invitation, participant="first-worker")
    before = snapshot(caller).state
    call("main-a", "join", invitation, participant="late-worker", error=True)
    assert snapshot(caller).state == before


@include_pi
def test_main_without_work_returns_start_and_status_preserves_state(coordination):
    import time

    root, call, host = coordination
    call("main-a", "init")
    caller = api.Caller(root, "main-a", host, None)
    started = time.monotonic()
    result = call("main-a", "poll", "--wait", "2", in_process_wait=True)
    assert time.monotonic() - started < 1
    assert result["status"] == "ready"
    assert "converge" in result["next"] and "init" in result["next"]
    before = snapshot(caller).state
    report = call("main-a", "status")
    assert report["status"] == "ready"
    assert snapshot(caller).state == before


@include_pi
def test_native_capacity_ignores_obsolete_reservations_and_names_live_owners(coordination, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", "1")
    root, call, host = coordination
    call("main-a", "init")
    caller = api.Caller(root, "main-a", host, None)
    with api.transaction(caller) as store:
        old = api.activate(store, "earlier", "example", "plan")
        old.update(roster={"old": "finder"}, max_workers=1)
    call("main-a", "reserve", "old", "finder")
    with api.transaction(caller) as store:
        api.finish(store)
        active = api.activate(store, "current", "example", "plan")
        active.update(roster={"worker": "finder", "next-worker": "r1"}, max_workers=1)
    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    call("main-a", "join", invitation, participant="worker-agent")
    call("main-a", "reserve", "next-worker", "r1")
    next_token = snapshot(caller).state["seats"]["next-worker"]["invitation"]
    before = snapshot(caller).state
    refused = call("main-a", "join", "main-a/" + next_token, participant="next-agent", error=True)
    assert "worker-agent" in refused and "status" in refused
    assert snapshot(caller).state == before
    call("main-a", "release", "worker")
    call("main-a", "join", "main-a/" + next_token, participant="next-agent")


@include_pi
@pytest.mark.parametrize("role", ["impl", "debate"])
def test_main_retains_waits_for_outer_work_and_reads_its_message(coordination, role):
    _, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "outer-worker", role)["invitation"]
    call("main-a", "join", invitation, participant="outer-agent")
    started = time.monotonic()
    assert call("main-a", "poll", "--wait", "0.05", in_process_wait=True)["status"] == "idle"
    assert time.monotonic() - started >= 0.04
    call("main-a", "send", "main", "The result is ready.", participant="outer-agent")
    message = call("main-a", "poll", "--wait", "1", in_process_wait=True)
    assert message["message"] == "The result is ready."


@include_pi
def test_overdue_advisor_keeps_its_invitation_and_launch_recovery(coordination):
    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "advisor", "r2")["invitation"]
    call("main-a", "launched", invitation)
    caller = api.Caller(root, "main-a", host, None)
    with api.transaction(caller) as store:
        store.state["seats"]["advisor"].update(mechanism="advisor", launched_at=time.time() - 301)
    result = call("main-a", "poll")
    assert result["status"] == "join-overdue"
    assert invitation in result["next"]
    assert "join_command" not in result["joining"][0]


@include_pi
def test_finished_outer_worker_does_not_keep_main_waiting(coordination):
    from .test_coordination import _coordination_event

    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "impl", "impl")["invitation"]
    call("main-a", "join", invitation, participant="impl-agent")
    _coordination_event(root, host, "SubagentStop", agent_id="impl-agent")
    started = time.monotonic()
    result = call("main-a", "poll", "--wait", "1", in_process_wait=True)
    assert result["status"] == "ready"
    assert time.monotonic() - started < 0.8


@pytest.mark.parametrize("coordination", [("claude", "codex"), ("pi", "claude")], indirect=True)
def test_codex_controls_do_not_change_other_hosts(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    path = root / "main-a" / "store.json"
    before = path.read_bytes()
    for command in [("capacity", "--yield"), ("capacity", "--limit", "0"),
                    ("reserve", "impl", "impl", "--writer"), ("send", "impl", "build", "--task-key", "first")]:
        call("main-a", *command, error=True)
    assert path.read_bytes() == before
