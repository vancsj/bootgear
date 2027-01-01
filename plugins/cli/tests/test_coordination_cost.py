"""Exercise compact coordination through the public host commands."""

from __future__ import annotations

import fcntl
import io
import json
import os
import shlex
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from .test_coordination import (
    _coordination_event,
    _finish_native_refresh,
    coordination,
    include_pi,
)

__all__ = ["coordination"]


@include_pi
def test_idle_waits_leave_history_and_lock_alone(coordination, monkeypatch):
    # Interleave two waiting seats and a third command without racing a timer.
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli, coordination_store, coordination_workflow

    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "reader", "advisor")["invitation"]
    call("advisor-a", "join", invitation)
    main = api.Caller(root, "main-a", host, None)
    with api.transaction(main) as store:
        for _ in range(40):
            summary = api._assign_from_plan(store, "main", "main", "past work")
            item = store.state["assignments"][summary["assignment_id"]]
            item.update(status="complete", reply=None)
            store.state["deliveries"][-1]["ack"] = True
        pending = api.reserve(store, "worker", "finder")
        api.launched(store, pending["invitation"])

    transactions = []
    reads = []
    read = coordination_store.read_json
    clock = SimpleNamespace(now=0)

    def counted(path):
        if "records" in path.parts:
            reads.append(path)
        return read(path)

    def transaction(*args, **kwargs):
        transactions.append(clock.now)
        return api.transaction(*args, **kwargs)

    def tick(seconds):
        clock.now += seconds
        if clock.now == 0.25:
            call("advisor-a", "poll", "--wait", "1", in_process_wait=True)
        elif clock.now == 0.5:
            with api.transaction(main, timeout=0) as store:
                api.heartbeat(store)

    monkeypatch.setattr(coordination_store, "read_json", counted)
    monkeypatch.setattr(coordination_workflow, "transaction", transaction)
    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=tick))
    assert call("main-a", "poll", "--wait", "2", in_process_wait=True)["status"] == "joining"
    assert not [t for t in transactions if 0.25 < t < 1.25 or 1.25 < t < 2]
    assert not reads

    from bootgear_cli import clikit, coordination_delivery, pi_context

    with pytest.raises(clikit.Refusal):
        coordination_delivery.lookup(main, "delivery", "m1")
    assert not reads
    if host == "pi":
        import sys

        monkeypatch.setattr(api.Caller, "from_host_event", lambda _: main)
        monkeypatch.setattr(sys, "argv", ["pi-context", "obligations"])
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"{}")))
        assert pi_context.main() == 0
        assert not reads


@include_pi
@pytest.mark.parametrize("advisor", [False, True])
def test_wait_wakes_for_a_planner_dependency(coordination, monkeypatch, advisor):
    # Planner dependencies can change without an index or slate write.
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli, coordination_discovery

    root, call, host = coordination
    call("main-a", "init")
    caller = api.Caller(root, "main-a", host, None)
    with api.transaction(caller) as store:
        api.activate(store, "review", "example", "plan")
    signal = caller.path / "ready"
    if advisor:
        invitation = call("main-a", "reserve", "reader", "advisor")["invitation"]
        call("advisor-a", "join", invitation)
        with api.transaction(caller) as store:
            store.state["slates"]["review"]["roster"] = {"reader": "advisor"}
    signal.write_text("no")
    elapsed = 0.0

    def planner(request, timeout):
        if request.get("discover"):
            return {"state": "working", "ready": [], "dependencies": [
                {"path": signal.name, "fingerprint": coordination_discovery._fingerprint(signal)}]}
        if signal.read_text() == "yes":
            return {"batch": "ready", "receiver": "main", "message": "Check", "work": {
                "phase": "find", "actions": [{"input": {"action": "find-run"}}]}}
        return None

    def tick(seconds):
        nonlocal elapsed
        elapsed += seconds
        if elapsed == 0.5:
            signal.write_text("yes")

    monkeypatch.setattr(api, "_planner", planner)
    monkeypatch.setattr(coordination_discovery, "_provider", lambda _: {})
    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: elapsed, sleep=tick))
    session = "advisor-a" if advisor else "main-a"
    assert call(session, "poll", "--wait", "10", in_process_wait=True)["kind"] == "assignment"
    assert elapsed <= 1


@include_pi
def test_wait_picks_up_new_delivery_before_timed_refresh(coordination, monkeypatch):
    # The store changes independently between two wait ticks.
    from bootgear_cli import coordination_cli

    _, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "reader", "advisor")["invitation"]
    call("advisor-a", "join", invitation)
    elapsed = 0.0

    def tick(seconds):
        nonlocal elapsed
        elapsed += seconds
        if elapsed == 0.5:
            call("main-a", "send", "reader", "Check the new work")

    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: elapsed, sleep=tick))
    result = call("advisor-a", "poll", "--wait", "10", in_process_wait=True)
    assert result["message"] == "Check the new work"
    assert elapsed <= 1


@include_pi
def test_unread_batch_ack_preserves_late_messages_and_rejects_foreign_ids(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    invite = call("main-a", "reserve", "reader", "advisor")["invitation"]
    call("advisor-a", "join", invite)
    work = call.plan("main", "Make the decision")
    sent = call("advisor-a", "send", "main", "First question")
    blocked = call("advisor-a", "blocked", "Missing input")
    batch = call("main-a", "poll")
    assert [row["message_id"] for row in batch["messages"]] == [sent["message_id"], blocked["message_id"]]
    assert call("main-a", "poll") == batch
    prose = call("main-a", "poll", prose=True)
    assert f"--ack {batch['message_id']}" in prose.split("next: ")[-1]
    assert all(row["message"] in prose for row in batch["messages"])
    late = call("advisor-a", "send", "main", "Late question")
    foreign = call("main-a", "send", "reader", "Private input")
    index = root / "main-a" / "store.json"
    before = index.read_bytes()
    call("main-a", "poll", "--ack", batch["message_id"] + "," + foreign["message_id"], error="does not belong")
    assert index.read_bytes() == before
    assert call("main-a", "poll", "--ack", batch["message_id"])["message_id"] == late["message_id"]
    assert call("main-a", "poll", "--ack", batch["message_id"])["message_id"] == late["message_id"]
    assert call("main-a", "poll", "--ack", late["message_id"])["assignment_id"] == work["assignment_id"]


@include_pi
def test_live_wait_owns_next_poll_after_send(coordination):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli, coordination_poll

    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "reader", "advisor")["invitation"]
    call("advisor-a", "join", invitation)
    main = api.Caller(root, "main-a", host, None)
    with coordination_poll.Pulse(main, 300, 5):
        result = call("main-a", "send", "reader", "Read the current work")
        assert "poll --wait" not in result["next"]
        call("main-a", "poll", error="poll heartbeat is already fresh")
    assert "poll --wait" in call("main-a", "send", "reader", "Read the next work")["next"]

    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    call("main-a", "join", invitation, participant="worker")
    worker = api.Caller(root, "main-a", host, "worker")
    with coordination_poll.Pulse(worker, 0, 5):
        retry = coordination_cli._next("poll", {"status": "retry"}, worker)
        assert retry and "collect the existing poll" in retry
        for prose in (False, True):
            sent = call("main-a", "send", "main", "Progress", participant="worker", prose=prose)
            step = sent if prose else sent["next"]
            assert "collect the existing poll" in step and "coordination poll" not in step


@include_pi
@pytest.mark.real_gear
def test_all_due_wakes_route_to_joined_seats(coordination):
    root, call, host = coordination
    call("main-a", "init")
    for seat in ("reader", "finder"):
        invite = call("main-a", "reserve", seat, "finder")["invitation"]
        call("main-a", "join", invite, participant=seat)
        call.plan(seat, "Read the change")
    call("main-a", "poll")
    _finish_native_refresh(root, host, {"reader": "ended", "finder": "ended"})
    report = call("main-a", "poll")
    assert {row["seat"] for row in report["blocked"]} == {"reader", "finder"}
    for row in report["blocked"]:
        argv = shlex.split(row["wake"])
        assert argv[1:3] == ["--host", host]
        assert argv[-3:] == ["cli", "coordination", "poll"]
        assert Path(argv[0]).is_file()
        assert os.access(argv[0], os.X_OK)
        work = call("main-a", *argv[-1:], participant=row["identity"]["participant"])
        assert work["executor_seat"] == row["seat"]


@include_pi
def test_live_wait_owns_converge_status_next(coordination):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_poll

    from .test_coordination_act import CONVERGE, Slate

    review = Slate(coordination)
    main = api.Caller(review.root, "main-a", review.host, None)
    with coordination_poll.Pulse(main, 300, 5):
        for prose in (False, True):
            result = review.call("main-a", "status", review.slate, route=CONVERGE, prose=prose)
            step = result.split("next: ")[-1] if prose else result["next"]
            assert "cli coordination poll" not in step



@include_pi
def test_wait_reports_native_status_changes_once(coordination, monkeypatch):
    # Repeated waits must allow the child to finish.
    from bootgear_cli import coordination_cli

    root, call, host = coordination
    call("main-a", "init")
    invite = call("main-a", "reserve", "finder", "finder")["invitation"]
    call("main-a", "join", invite, participant="child")
    call.plan("finder", "Review the change")
    elapsed = 0.0

    def tick(seconds):
        nonlocal elapsed
        elapsed += seconds

    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: elapsed, sleep=tick))

    def poll():
        return call("main-a", "poll", "--wait", "1", in_process_wait=True)

    tool = {"claude": "ListAgents", "codex": "collaboration.list_agents", "pi": "bootgear_worker_status"}[host]
    first = poll()
    assert first["status"] == "native-status-refresh"
    assert tool in first["next"] and tool in first["unknown"][0]["recovery"]
    assert elapsed == 0
    poll()
    assert elapsed == 1
    assert call("main-a", "poll")["status"] == "native-status-refresh"
    _finish_native_refresh(root, host, {}, "status unavailable")
    unknown = poll()
    assert unknown["status"] == "unknown" and tool in unknown["unknown"][0]["recovery"]
    assert elapsed == 1
    assert call("main-a", "poll")["status"] == "unknown"
    poll()
    assert elapsed == 2
    _finish_native_refresh(root, host, {"child": "running"})
    assert poll()["status"] == "idle"
    assert elapsed == 3
    _finish_native_refresh(root, host, {"child": "ended"})
    recovery = poll()["blocked"][0]["recovery"]
    assert "child" in recovery and "resume" in recovery
    assert elapsed == 3
    other = call("main-a", "reserve", "other", "finder")["invitation"]
    call("main-a", "join", other, participant="second")
    call.plan("other", "Read the contract")
    for status in ("native-status-refresh", "unknown"):
        if status == "unknown":
            _finish_native_refresh(root, host, {}, "status unavailable")
        for _ in range(2):
            mixed = poll()
            assert mixed["blocked"][0]["seat"] == "finder"
            assert mixed["unknown"][0]["seat"] == "other"
            assert elapsed == 3


@include_pi
@pytest.mark.real_gear
def test_reminders_change_once_and_stop_still_blocks_with_the_lock_held(coordination):
    root, call, host = coordination
    call("main-a", "init")
    call("main-a", "reserve", "finder", "finder")
    call.plan("finder", "Read the caller")
    first = _coordination_event(root, host, "PostToolUse", tool_name="Read")
    assert first
    assert _coordination_event(root, host, "PostToolUse", tool_name="Read") == {}
    with (root / "main-a" / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stopped = _coordination_event(root, host, "Stop", stop_hook_active=False)
    assert stopped["decision"] == "block"
    call.plan("finder", "Read the second caller")
    assert _coordination_event(root, host, "PostToolUse", tool_name="Read")


@pytest.mark.parametrize("entrypoint,timeout,seconds", [
    ("cli", "3100000", 3000), ("cli", "3050000", 3000), ("cli", "650000", 600), ("cli", "649999", None),
    ("sdk-cli", "3100000", None), ("unknown", "3100000", None), (None, "3100000", None),
])
def test_claude_wait_uses_current_cache_evidence_and_timeout(tmp_path, monkeypatch, entrypoint, timeout, seconds):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli, participant_evidence

    monkeypatch.setenv("BASH_MAX_TIMEOUT_MS", timeout)
    monkeypatch.setenv("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", "8")
    main = api.Caller(tmp_path, "main", "claude", None)
    api.initialize(main, 1)
    with api.transaction(main) as store:
        api.reserve(store, "finder", "finder")
        store.state["seats"]["finder"]["mechanism"] = "native_subagent"
        api.activate(store, "review", "example", "plan")["max_workers"] = 8
    store = api.observe(main)
    assert store is not None
    transcript = tmp_path / "transcript.jsonl"
    row: dict[str, object] = {"type": "assistant", "entrypoint": "cli", "message": {"usage": {"cache_creation": {
        "ephemeral_1h_input_tokens": 7, "ephemeral_5m_input_tokens": 0}}}}
    latest = {**row, "entrypoint": entrypoint}
    if entrypoint is None:
        del latest["entrypoint"]
    transcript.write_text(json.dumps(row) + "\n" + json.dumps(latest) + "\n")
    participant_evidence.record_hook_event(store, "claude", {
        "session_id": "main", "hook_event_name": "PostToolUse", "tool_name": "Read",
        "transcript_path": str(transcript)})
    _, _, step = coordination_cli.render("poll", {"status": "idle"}, main, "gear cli coordination")
    assert step is not None
    if seconds:
        assert f"poll --wait {seconds}." in step and "foreground" in step
        assert f"timeout {seconds * 1000 + 50000}" in step
    else:
        assert "background" in step and "foreground" not in step
    if timeout != "3100000" or entrypoint != "cli":
        return
    from bootgear_cli import coordination_hook

    monkeypatch.setenv("BOOTGEAR_SESSION_ID", "main")
    monkeypatch.setenv("BOOTGEAR_HOST", "claude")
    monkeypatch.setenv("BOOTGEAR_COORDINATION_DIR", str(tmp_path))
    with monkeypatch.context() as event:
        event.setattr("sys.stdin", io.StringIO(json.dumps({
            "session_id": "main", "hook_event_name": "PostToolUse", "tool_name": "Bash",
            "transcript_path": str(transcript), "tool_input": {"command": "gear cli coordination poll --wait 3000"}})))
        output = io.StringIO()
        event.setattr("sys.stdout", output)
        event.setattr("bootgear_cli.coordination_report.compute", lambda *_args: {"status": "idle"})
        coordination_hook.main()
        assert "Required main poll is missing" not in output.getvalue()
    with monkeypatch.context() as wait:
        unknown = {"status": "unknown", "unknown": [{"diagnostic": "participant activity expired"}]}
        events = iter([unknown, unknown, {"kind": "message", "message": "ready"}])
        wait.setattr(api, "poll", lambda *_args: next(events))
        assert coordination_cli.poll(main, None, 1, 1)["status"] == "unknown"
        assert coordination_cli.poll(main, None, 1, 1).get("message") == "ready"
    transcript.write_text(json.dumps({"type": "assistant", "entrypoint": "cli", "message": {"usage": {"cache_creation": {
        "ephemeral_1h_input_tokens": 1, "ephemeral_5m_input_tokens": 1}}}}) + "\n")
    participant_evidence.record_hook_event(store, "claude", {
        "session_id": "main", "hook_event_name": "PostToolUse", "tool_name": "Read",
        "transcript_path": str(transcript)})
    _, _, step = coordination_cli.render("poll", {"status": "idle"}, main, "gear cli coordination")
    assert step is not None
    assert "background" in step


@pytest.mark.parametrize("timeout,duration", [(None, None), ("bad", None), ("649999", None),
                                             ("650000", 600), ("3049999", 600), ("3050000", 3000)])
def test_native_wait_timeout_boundaries_and_new_generation(tmp_path, monkeypatch, timeout, duration):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_wait, participant_evidence

    monkeypatch.setenv("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", "8")
    if timeout is None:
        monkeypatch.delenv("BASH_MAX_TIMEOUT_MS", raising=False)
    else:
        monkeypatch.setenv("BASH_MAX_TIMEOUT_MS", timeout)
    main = api.Caller(tmp_path, "main", "claude", None)
    api.initialize(main, 1)
    with api.transaction(main) as store:
        active = api.activate(store, "review", "example", "plan")
        active.update(max_workers=8, roster={"finder": "finder"})
        invitation = api.reserve(store, "finder", "finder")["invitation"]
    worker = api.Caller(tmp_path, "main", "claude", "first")
    api.join(worker, invitation, 1)
    store = api.observe(worker)
    assert store is not None
    identity, generation = participant_evidence._binding(store)
    participant_evidence._update(store.path, identity, generation, lambda value, now: value.update(cache_duration=3600))
    assert coordination_wait.seconds(store, "claude", native=True) == duration
    api.release(main, "finder", 1)
    replacement = api.replace(main, "finder")
    second = api.Caller(tmp_path, "main", "claude", "second")
    api.join(second, replacement["invitation"], 1)
    assert coordination_wait.seconds(api.observe(second), "claude", native=True) is None


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
def test_finish_releases_only_slate_native_workers(tmp_path, host):
    from bootgear_cli import coordination as api

    main = api.Caller(tmp_path, "main", host, None)
    api.initialize(main, 1)
    with api.transaction(main) as store:
        invitations = {name: api.reserve(store, name, "finder")["invitation"] for name in ("finder", "unrelated")}
    worker = api.Caller(tmp_path, "main", host, "one")
    unrelated = api.Caller(tmp_path, "main", host, "two")
    api.join(worker, invitations["finder"], 1)
    api.join(unrelated, invitations["unrelated"], 1)
    with api.transaction(main) as store:
        active = api.activate(store, "review", "example", "plan")
        active["roster"] = {"finder": "finder"}
        api.finish(store)
    assert api.observe(worker) is None
    assert api.observe(unrelated) is not None


@include_pi
def test_compact_delivery_lookup_and_coordinate_actions(coordination):
    from .test_coordination_act import FILE, RUN, Slate, pick

    review = Slate(coordination)
    assignment = review.poll("finder")
    assert "templates" in assignment["work"]
    assert "at" in pick(assignment, "file")
    repeated = review.poll("finder")
    assert not repeated["work"].get("definitions")
    angle = review.call("main-a", "lookup", "angle", "first", participant="finder")
    assert "first" in angle["text"]
    before = review.snapshot()
    review.call("main-a", "lookup", "claim", "F999", participant="finder", error="not delivered")
    assert review.snapshot() == before
    done = review.act("finder", assignment,
                      {"at": pick(assignment, "file")["at"], **FILE},
                      {"at": pick(assignment, "find-run")["at"], **RUN, "result": ["actions[0]"]})
    assert done["assignment"]["status"] == "complete"


@include_pi
def test_main_status_inspects_current_claim_without_worker_exposure(coordination):
    from .test_coordination_act import CONVERGE, FILE, RUN, Slate, pick

    review = Slate(coordination)
    work = review.poll("finder")
    review.act("finder", work, {**pick(work, "file"), **FILE},
               {**pick(work, "find-run"), **RUN, "result": ["actions[0]"]})
    report = review.call("main-a", "status", route=CONVERGE)
    assert "claim" not in report["claims"][0]
    detail = review.call("main-a", "status", "--claim", report["claims"][0]["id"], route=CONVERGE)
    assert detail["claims"][0]["claim"] == FILE["claim"]
    review.call("main-a", "join", review.seats["r1"]["invitation"], participant="r1")
    before = review.snapshot()
    review.call("main-a", "lookup", "claim", "F001", participant="r1", error="not delivered")
    review.call("main-a", "status", route=CONVERGE, participant="r1", error=True)
    assert review.snapshot() == before


def test_interactive_main_wakes_on_new_input_only(tmp_path, monkeypatch):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli, participant_evidence

    monkeypatch.setenv("BASH_MAX_TIMEOUT_MS", "3100000")
    caller = api.Caller(tmp_path, "main", "claude", None)
    api.initialize(caller, 1)
    with api.transaction(caller) as current:
        invitation = api.reserve(current, "impl", "impl")["invitation"]
    api.join(api.Caller(tmp_path, "main", "claude", "impl-agent"), invitation, 1)
    store = api.observe(caller)
    assert store is not None
    transcript = tmp_path / "conversation.jsonl"
    event = {"type": "queue-operation", "operation": "enqueue", "sessionId": "main", "content": "private"}
    row = {"type": "assistant", "entrypoint": "cli", "message": {"usage": {"cache_creation": {
        "ephemeral_1h_input_tokens": 8, "ephemeral_5m_input_tokens": 0}}}}
    transcript.write_text(json.dumps(event) + "\n" + json.dumps(row) + "\n")
    participant_evidence.record_hook_event(store, "claude", {
        "session_id": "main", "hook_event_name": "PreToolUse", "tool_name": "Bash",
        "transcript_path": str(transcript), "tool_input": {"command": "gear cli coordination poll --wait 3000"}})
    with transcript.open("a") as stream:
        stream.write(json.dumps({**event, "content": "<task-notification>done</task-notification>"}) + "\n")
        stream.write(json.dumps({**event, "sessionId": "another"}) + "\n")
    assert coordination_cli.poll(caller, None, 0.05, 1)["status"] == "idle"
    with transcript.open("a") as stream:
        stream.write(json.dumps({**event, "content": '<agent-message from="worker">done</agent-message>'}) + "\n")
    assert coordination_cli.poll(caller, None, 0.5, 1)["status"] == "agent-message"
    with transcript.open("a") as stream:
        stream.write(json.dumps(row) + "\n")
    participant_evidence.record_hook_event(store, "claude", {
        "session_id": "main", "hook_event_name": "PreToolUse", "tool_name": "Bash",
        "transcript_path": str(transcript), "tool_input": {"command": "gear cli coordination poll --wait 3000"}})
    with transcript.open("a") as stream:
        stream.write(json.dumps(event) + "\n")
    result = coordination_cli.poll(caller, None, 0.5, 1)
    assert result == {"status": "user-input"}
    assert "private" not in str(coordination_cli.render("poll", result, caller, "gear cli coordination"))


def test_native_wait_counts_two_timed_empty_polls_and_resets_on_work(tmp_path, monkeypatch):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli, coordination_wait, participant_evidence

    main = api.Caller(tmp_path, "main", "claude", None)
    api.initialize(main, 1)
    with api.transaction(main) as store:
        invitation = api.reserve(store, "finder", "finder")["invitation"]
    worker = api.Caller(tmp_path, "main", "claude", "worker")
    api.join(worker, invitation, 1)
    monkeypatch.setattr(coordination_wait, "seconds", lambda *_args, **_kwargs: 0.02)
    for _ in range(2):
        assert coordination_cli.poll(worker, None, 0.02, 1)["status"] == "idle"
    store = api.observe(worker)
    assert store is not None
    entry = store.state["seats"]["finder"]
    _, evidence = participant_evidence._load_status(store.path, entry["occupant"], entry["generation"], 0)
    assert evidence is not None
    assert evidence["empty_waits"] == 2
    with monkeypatch.context() as retry:
        retry.setattr(api, "poll", lambda *_args: {"status": "retry"})
        assert coordination_cli.poll(worker, None, 0.02, 1)["status"] == "retry"
    _, evidence = participant_evidence._load_status(store.path, entry["occupant"], entry["generation"], 0)
    assert evidence is not None and evidence["empty_waits"] == 2
    with api.transaction(main) as state:
        api.send(state, "finder", "Read the new caller")
    assert coordination_cli.poll(worker, None, 0, 1)["kind"] == "message"
    _, evidence = participant_evidence._load_status(store.path, entry["occupant"], entry["generation"], 0)
    assert evidence is not None
    assert evidence["empty_waits"] == 0


@pytest.mark.parametrize("limit", ["1", None, "invalid"])
def test_wait_capacity_counts_all_roles_and_waiting_owners(tmp_path, monkeypatch, limit):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_wait, participant_evidence

    monkeypatch.setenv("BASH_MAX_TIMEOUT_MS", "3100000")
    if limit is None:
        monkeypatch.delenv("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", raising=False)
    else:
        monkeypatch.setenv("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", limit)
    main = api.Caller(tmp_path, "main", "claude", None)
    api.initialize(main, 1)
    with api.transaction(main) as store:
        active = api.activate(store, "review", "example", "plan")
        active.update(max_workers=8 if limit == "1" else 1, roster={"finder": "finder", "cutter": "cutter"})
        one = api.reserve(store, "finder", "finder")["invitation"]
        two = api.reserve(store, "cutter", "cutter")
        assert two["status"] == "staged" and "invitation" not in two
    worker = api.Caller(tmp_path, "main", "claude", "worker")
    api.join(worker, one, 1)
    store = api.observe(worker)
    assert store is not None
    identity, generation = participant_evidence._binding(store)
    participant_evidence._update(store.path, identity, generation,
                                 lambda value, now: value.update(cache_duration=3600))
    assert coordination_wait.capacity(store, "claude") == (1 if limit == "1" else None)
    assert coordination_wait.seconds(store, "claude", native=True) is None
    with api.transaction(main) as state:
        assert not coordination_wait.available(state, "claude", "cutter")


@include_pi
def test_large_work_pages_remain_bounded_and_recover_every_character(coordination):
    from .test_coordination_act import Slate

    review = Slate(coordination, angles=tuple(f"angle-{n}" for n in range(140)))
    first = review.poll("finder")
    assert len(json.dumps(first, ensure_ascii=False).encode()) <= 16384
    page = first["work_page"]
    chunks = [page["text"]]
    offset = page["next_offset"]
    response = first
    while offset is not None:
        response = review.call("main-a", "lookup", "work", first["assignment_id"],
                               "--offset", str(offset), "--presentation", str(first["presentation"]), participant="finder")
        assert len(json.dumps(response, ensure_ascii=False).encode()) <= 16384
        chunks.append(response["text"])
        offset = response["next_offset"]
    full = json.loads("".join(chunks))
    assert '"at"' in response["next"]
    assert "items" not in full["work"]
    assert len(full["work"]["coordinates"]) == 140
    assert all(set(row["actions"]) == {"file", "find-run", "angle-na"} for row in full["work"]["coordinates"])
    assert len(full["work"]["definitions"]) == 140


@include_pi
def test_staged_owner_gets_a_launch_after_capacity_returns(coordination, monkeypatch):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_poll

    from .test_coordination_act import FILE, RUN, Slate, pick

    monkeypatch.setenv("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", "1")
    review = Slate(coordination, max_workers=1)
    assert review.seats["r1"]["status"] == "staged"
    assert "invitation" not in review.seats["r1"]
    staged = review.call("main-a", "reserve", "r1", "r1")
    assert staged["status"] == "staged" and "invitation" not in staged
    assert "poll --wait" in staged["next"]
    main = api.Caller(review.root, "main-a", review.host, None)
    with coordination_poll.Pulse(main, 300, 5):
        staged = review.call("main-a", "reserve", "r1", "r1")
        assert staged["recovery"] in staged["next"]
        assert "poll --wait" not in staged["next"]
    assignment = review.poll("finder")
    review.act("finder", assignment, {**pick(assignment, "file"), **FILE},
               {**pick(assignment, "find-run"), **RUN, "result": ["actions[0]"]})
    _coordination_event(review.root, review.host, "SubagentStop", agent_id="finder")
    launch = review.main_work()
    assert launch["kind"] == "launch" and launch["seat"] == "r1"
    assert ("write_stdin" in launch["prompt"]) == (review.host == "codex")
    assert launch["invitation"] in launch["join_command"]
    assert launch["prompt"] and launch["invitation"] not in launch["prompt"]
    joined = review.call("main-a", "join", launch["invitation"], participant="r1")
    assert joined["status"] == "joined"
    assert launch["prompt"].splitlines()[0] not in joined["prompt"]


@include_pi
def test_replacement_stages_atomically_and_later_persists_its_invitation(coordination, monkeypatch):
    from bootgear_cli import coordination as api

    from .test_coordination_act import Slate

    monkeypatch.setenv("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", "1")
    review = Slate(coordination, max_workers=1)
    staged = review.call("main-a", "replace", "r1")
    assert staged["status"] == "staged"
    assert "invitation" not in staged and "join_command" not in staged
    caller = api.Caller(review.root, "main-a", review.host, None)
    store = api.observe(caller)
    assert store is not None
    entry = store.state["seats"]["r1"]
    assert entry["staged"] is True and not entry.get("invited")
    _coordination_event(review.root, review.host, "SubagentStop", agent_id="finder")
    ready = review.call("main-a", "replace", "r1")
    assert ready["status"] == "replaced"
    assert ready["invitation"] in ready["join_command"]
    store = api.observe(caller)
    assert store is not None
    entry = store.state["seats"]["r1"]
    assert entry["invited"] is True and not entry.get("staged")
    review.call("main-a", "join", ready["invitation"], participant="replacement")


@include_pi
def test_overdue_join_reminder_survives_an_unchanged_outer_status(coordination, monkeypatch, capsys):
    from bootgear_cli import coordination_hook

    root, call, host = coordination
    monkeypatch.setenv("BOOTGEAR_HOST", host)
    monkeypatch.setenv("BOOTGEAR_SESSION_ID", "main-a")
    monkeypatch.setenv("BOOTGEAR_COORDINATION_DIR", str(root))
    monkeypatch.delenv("BOOTGEAR_PI_MANAGED", raising=False)
    call("main-a", "init")
    invite = call("main-a", "reserve", "late", "finder")["invitation"]
    call("main-a", "launched", invite)
    call.plan("main", "Read the other caller")
    now = time.time()
    payload = {"session_id": "main-a", "hook_event_name": "PostToolUse", "tool_name": "Read"}

    def event(elapsed):
        monkeypatch.setattr(time, "time", lambda: now + elapsed)
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        coordination_hook.main()
        return json.loads(capsys.readouterr().out or "{}")

    assert "main-work" in str(event(1))
    assert event(2) == {}
    assert "join overdue" in str(event(302))
    assert event(303) == {}


@include_pi
def test_replacement_gets_definitions_again_and_old_owner_loses_lookup(coordination):
    from .test_coordination_act import Slate

    review = Slate(coordination)
    initial = review.poll("finder")
    review.call("main-a", "release", "finder")
    replacement = review.call("main-a", "replace", "finder")
    assert replacement["prompt"]
    joined = review.call("main-a", "join", replacement["invitation"], participant="replacement")
    assert joined["prompt"]
    assert replacement["prompt"].splitlines()[0] not in joined["prompt"]
    work = review.poll("replacement")
    assert work["assignment_id"] == initial["assignment_id"]
    assert work["work"]["definitions"] == initial["work"]["definitions"]
    before = review.snapshot()
    review.call("main-a", "lookup", "angle", "first", participant="finder", error="participant has no seat")
    assert review.snapshot() == before


@pytest.mark.parametrize("kind,reader", [
    ("large", "finder"), ("batch", "finder"), ("assignment", "finder"), ("history", None), ("history", "finder"),
])
@include_pi
def test_large_standalone_delivery_stays_bounded_and_lookup_is_read_only(coordination, kind, reader):
    if kind == "assignment":
        from .test_coordination_act import Slate

        review = Slate(coordination)
        assignment = review.poll("finder")
        before = review.snapshot()
        review.call("main-a", "lookup", "delivery", assignment["message_id"], participant="finder", error="not delivered")
        assert review.snapshot() == before
        return
    root, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "finder", "finder")["invitation"]
    call("main-a", "join", invitation, participant="finder")
    if kind == "history":
        message = call("main-a", "send", "finder", "Read this caller")
        call("main-a", "poll", participant="finder")
        call("main-a", "poll", "--ack", message["message_id"], participant="finder")
        path = root / "main-a" / "store.json"
        before = path.read_bytes()
        call("main-a", "lookup", "delivery", message["message_id"], participant=reader, error="not delivered")
        assert path.read_bytes() == before
        return
    message = "é\t" * 12000
    call("main-a", "send", "finder", message)
    if kind == "batch":
        call("main-a", "send", "finder", "Another question")
    result = call("main-a", "poll", participant="finder")
    assert len(json.dumps(result, ensure_ascii=False).encode()) <= 16384
    assert result["kind"] == "delivery"
    page = result
    text = page["text"]
    before = (root / "main-a" / "store.json").read_bytes()
    while page["next_offset"] is not None:
        page = call("main-a", "lookup", "delivery", result["id"], "--offset", str(page["next_offset"]), participant="finder")
        text += page["text"]
    recovered = json.loads(text)
    assert (recovered["messages"][0] if kind == "batch" else recovered)["message"] == message
    if kind == "batch":
        assert recovered["messages"][1]["message"] == "Another question"
        assert recovered["message_id"] == result["id"]
    assert (root / "main-a" / "store.json").read_bytes() == before


@include_pi
@pytest.mark.parametrize("batched", [False, True])
def test_standalone_pages_require_exposure_by_this_occupant_generation(coordination, batched):
    root, call, _ = coordination
    call("main-a", "init")
    for seat in ("reader", "other"):
        invite = call("main-a", "reserve", seat, "finder")["invitation"]
        call("main-a", "join", invite, participant=seat)
    message = "é\tVisible only to this reader.\n" * 1500
    identifier = call("main-a", "send", "reader", message)["message_id"]
    if batched:
        identifier += "," + call("main-a", "send", "reader", "Second question")["message_id"]
    index = root / "main-a" / "store.json"
    before = index.read_bytes()
    for seat in ("reader", "other"):
        call("main-a", "lookup", "delivery", identifier, participant=seat, error="not delivered")
    assert index.read_bytes() == before
    first = call("main-a", "poll", participant="reader")
    assert first["kind"] == "delivery"
    assert call("main-a", "poll", participant="reader")["text"] == first["text"]
    call("main-a", "release", "reader")
    replacement = call("main-a", "replace", "reader")
    call("main-a", "join", replacement["invitation"], participant="new-reader")
    before = index.read_bytes()
    call("main-a", "lookup", "delivery", identifier, participant="reader", error="participant has no seat")
    for seat in ("new-reader", "other"):
        call("main-a", "lookup", "delivery", identifier, participant=seat, error="not delivered")
    assert index.read_bytes() == before
    first = call("main-a", "poll", participant="new-reader")
    page = first
    text = page["text"]
    before = index.read_bytes()
    while page["next_offset"] is not None:
        offset = page["next_offset"]
        assert len(text.encode()) == offset
        page = call("main-a", "lookup", "delivery", identifier, "--offset", str(offset), participant="new-reader")
        assert page["offset"] == offset
        assert len(json.dumps(page, ensure_ascii=False).encode()) <= 16384
        text += page["text"]
    recovered = json.loads(text)
    assert (recovered["messages"][0] if batched else recovered)["message"] == message
    assert index.read_bytes() == before


@include_pi
def test_finish_expires_unjoined_invitations_before_a_smaller_slate(coordination):
    from .test_coordination_act import CONVERGE, RUN, Slate, pick

    review = Slate(coordination)
    old = review.seats["r1"]["invitation"]
    assignment = review.poll("finder")
    review.act("finder", assignment, {**pick(assignment, "find-run"), **RUN, "result": "none"})
    review.call("main-a", "cutoff", route=CONVERGE)
    review.call("main-a", "finish", route=CONVERGE)
    review.call("main-a", "join", old, participant="late-worker", error="invitation is no longer valid")
    second = Slate(coordination, max_workers=1)
    assert second.seats["finder"]["status"] == "reserved"
    assert second.poll("finder")["kind"] == "assignment"


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
def test_work_arriving_during_discovery_uses_the_same_delivery_boundary(tmp_path, monkeypatch, host):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli, coordination_report

    caller = api.Caller(tmp_path, "main", host, None)
    api.initialize(caller, 1)
    with api.transaction(caller) as store:
        api.activate(store, "review", "example", "plan")
    monkeypatch.setattr(api, "_planner", lambda *_args: None)

    def report(_snapshot, _deadline, **_kwargs):
        with api.transaction(caller) as store:
            api._assign_from_plan(store, "main", "main", "Read the caller", slate="review", work={
                "phase": "find", "items": [{"lens": "example", "angle": "first"}], "definitions": [],
                "actions": [{"input": {"action": "find-run", "lens": "example", "angle": "first"},
                             "required": ["tell"], "conditions": []}]})
        return {"status": "idle"}

    monkeypatch.setattr(coordination_report, "compute", report)
    result = coordination_cli.poll(caller, None, 0, 1)
    assert result["work"]["coordinates"] == [{"lens": "example", "angle": "first", "actions": {"find-run": 0}}]
    assert "actions" not in result["work"]
