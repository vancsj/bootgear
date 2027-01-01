"""Codex writer admission, recovery and termination through Gear."""

import json
from types import SimpleNamespace

import pytest

from .gear_test_support import assignment_actions, batch_body
from .test_coordination import _coordination_event, coordination
from .test_coordination_act import CONVERGE, Slate

__all__ = ["coordination"]
pytestmark = pytest.mark.parametrize("coordination", [("codex", "claude")], indirect=True)


def reserve(call, seat="impl"):
    return call("main-a", "reserve", seat, seat, "--writer")


def dispatch(call, seat="impl", message="Read inputs", key="first", **kwargs):
    return call("main-a", "send", seat, message, "--task-key", key, **kwargs)


def finish(call, invitation, *args, seat="impl", **kwargs):
    return call("main-a", "release", seat, "--finish-writer", invitation, *args, **kwargs)


@pytest.mark.parametrize("seat", ["impl", "spec-author"])
@pytest.mark.parametrize("ack", [False, True])
def test_writer_recovery_and_handback(coordination, seat, ack):
    root, call, host = coordination
    call("main-a", "init")
    invite = reserve(call, seat)["invitation"]
    task = dispatch(call, seat)
    assignment = task["assignment_id"]
    assert dispatch(call, seat) == task
    call("main-a", "launched", invite)
    call("main-a", "join", invite, participant="original")
    work = call("main-a", "poll", participant="original")
    assert work["assignment_id"] == assignment and work["message"] == "Read inputs"
    if ack:
        assert call("main-a", "poll", "--ack", work["message_id"], participant="original")["assignment_id"] == assignment
    call("main-a", "send", "main", "progress", participant="original")
    note = call("main-a", "poll")
    _coordination_event(root, host, "SubagentStop", agent_id="original")
    report = call("main-a", "poll", "--ack", note["message_id"])
    assert report["blocked"][0]["identity"]["participant"] == "original"
    assert call("main-a", "poll", participant="original") == work
    _coordination_event(root, host, "SubagentStop", agent_id="original")
    replacement = call("main-a", "replace", seat)
    assert "prompt" not in replacement
    call("main-a", "join", replacement["invitation"], participant="new")
    assert call("main-a", "poll", participant="original")["status"] == "stopped"
    call("main-a", "complete", assignment, "late", participant="original", error=True)
    assert call("main-a", "poll", participant="new") == work
    path = root / "main-a" / "store.json"
    before = path.read_bytes()
    finish(call, invite, "--cancel", assignment, seat=seat, error=True)
    dispatch(call, seat, "changed", error=True)
    dispatch(call, seat, key="next", error=True)
    call("main-a", "complete", assignment, participant="new", error=True)
    assert path.read_bytes() == before
    for _ in range(2):
        done = call("main-a", "complete", assignment, "ready", participant="new")
        assert "write_stdin" in done["next"]
    call("main-a", "complete", assignment, "different", participant="new", error=True)
    assert dispatch(call, seat)["status"] == "complete"
    result = call("main-a", "poll")
    assert result["assignment_id"] == assignment and result["message"] == "ready"
    assert call("main-a", "poll", "--ack", result["message_id"])["wait"] is False
    revision = dispatch(call, seat, "Fix", "next")
    assert dispatch(call, seat)["status"] == "complete"
    assert call("main-a", "poll", participant="new")["assignment_id"] == revision["assignment_id"]
    finish(call, replacement["invitation"], "--cancel", revision["assignment_id"], seat=seat)
    assert call("main-a", "poll", participant="new")["status"] == "stopped"


def test_writer_reservation_staging_and_cancellation(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    call("main-a", "capacity", "--limit", "0")
    staged = reserve(call)
    assert "invitation" not in staged and staged["status"] == "staged"
    dispatch(call, error=True)
    call("main-a", "release", "impl", "--staged-generation", str(staged["generation"]))
    call("main-a", "capacity", "--limit", "1")
    for launched in (False, True):
        invite = reserve(call)["invitation"]
        assert reserve(call, "spec-author")["status"] == "staged"
        task = dispatch(call, key=str(launched))
        if launched:
            call("main-a", "launched", invite)
        path = root / "main-a" / "store.json"
        before = path.read_bytes()
        call("main-a", "release", "impl", "--staged-generation", str(staged["generation"]), error=True)
        finish(call, invite, error=True)
        finish(call, invite, "--cancel", "a999", error=True)
        assert path.read_bytes() == before
        finish(call, invite, "--cancel", task["assignment_id"])
        call("main-a", "join", invite, participant="late", error=True)
        call("main-a", "launched", invite, error=True)
        assert dispatch(call, key=str(launched), error=True)
    assert "invitation" in reserve(call, "spec-author")


def test_blocked_writer_survives_review_until_explicit_resume(coordination):
    from bootgear_cli import participant_evidence

    root, call, host = coordination
    call("main-a", "init")
    invite = reserve(call)["invitation"]
    assignment = dispatch(call)["assignment_id"]
    call("main-a", "join", invite, participant="writer")
    call("main-a", "poll", participant="writer")
    call("main-a", "blocked", "Need a revision", participant="writer")
    _coordination_event(root, host, "SubagentStop", agent_id="writer")
    note = call("main-a", "poll")
    assert note["assignment_id"] == assignment
    assert call("main-a", "poll", "--ack", note["message_id"])["wait"] is False
    call("main-a", "send", "impl", "progress note")
    assert dispatch(call)["status"] == "paused"
    call("main-a", "send", "impl", "wrong task", "--resume-task", "a999", error=True)
    review = Slate(coordination, max_workers=5)
    cutoff = review.cutoff_work()
    call("main-a", "act", "--input", "-", route=CONVERGE,
         body=batch_body(cutoff, [assignment_actions(cutoff)[0]["input"]]))
    writer = review.state()["seats"]["impl"]
    participant_evidence._update(root / "main-a", writer["occupant"], writer["generation"],
                                 lambda value, now: value.update(native_check_at=now - 500))
    assert call("main-a", "poll")["status"] == "done"
    call("main-a", "finish", route=CONVERGE)
    assert call("main-a", "poll", participant="writer")["status"] == "paused"
    call("main-a", "complete", assignment, "too early", participant="writer", error=True)
    call("main-a", "send", "impl", "Approved revision", "--resume-task", assignment)
    notice = call("main-a", "poll", participant="writer")
    assert [row["message"] for row in notice["messages"]] == ["progress note", "Approved revision"]
    assert call("main-a", "poll", "--ack", notice["message_id"], participant="writer")["assignment_id"] == assignment


def test_writer_wait_receives_next_task_and_final_release(coordination, monkeypatch):
    from bootgear_cli import coordination_cli

    _, call, _ = coordination
    call("main-a", "init")
    invitation = reserve(call)["invitation"]
    call("main-a", "join", invitation, participant="worker")
    ticks = []

    def tick(seconds):
        ticks.append(seconds)
        if len(ticks) == 1:
            dispatch(call)
        else:
            finish(call, invitation)

    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: sum(ticks), sleep=tick))
    work = call("main-a", "poll", "--wait", "10", participant="worker", in_process_wait=True)
    call("main-a", "complete", work["assignment_id"], "done", participant="worker")
    assert call("main-a", "poll", "--wait", "10", participant="worker", in_process_wait=True)["status"] == "stopped"
    assert call("main-a", "poll")["message"] == "done"
    assert ticks == [0.25, 0.25]


def test_large_writer_inputs_and_result_are_readable(coordination):
    root, call, host = coordination
    call("main-a", "init")
    invite = reserve(call)["invitation"]
    text = "large input " * 2000
    task = dispatch(call, message=text)
    call("main-a", "join", invite, participant="writer")
    _coordination_event(root, host, "SubagentStop", agent_id="writer")
    assert len(call("main-a", "poll", prose=True).encode()) < 16384

    def read(participant):
        page = call("main-a", "poll", participant=participant)
        assert page["kind"] == "delivery"
        data = page["text"]
        while page["next_offset"] is not None:
            page = call("main-a", "lookup", "delivery", page["id"], "--offset", str(page["next_offset"]),
                        participant=participant)
            data += page["text"]
        assert json.loads(data)["message"] == text
        return page["next"]

    assert "complete " + task["assignment_id"] in read("writer")
    call("main-a", "complete", task["assignment_id"], text, participant="writer")
    assert "--ack" in read(None)


def test_finish_and_join_are_serialized(coordination):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from bootgear_cli import clikit
    from bootgear_cli import coordination as api

    root, call, host = coordination
    call("main-a", "init")
    main = api.Caller(root, "main-a", host, None)
    writer = api.Caller(root, "main-a", host, "worker")
    invite = reserve(call)["invitation"]
    task = dispatch(call)["assignment_id"]
    gate = Barrier(2)

    def join():
        gate.wait(timeout=5)
        try:
            return api.join(writer, invite, 5)["status"]
        except clikit.Refusal as error:
            assert "no longer valid" in error.message
            return "withdrawn"

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(join)
        gate.wait(timeout=5)
        api.release(main, "impl", 5, finish_writer=invite, cancel=task)
        result = future.result()
    if result == "joined":
        assert call("main-a", "poll", participant="worker")["status"] == "stopped"
    call("main-a", "join", invite, participant="late", error=True)
    state = api.observe(main)
    assert state is not None and state.state["assignments"][task]["status"] == "canceled"


def test_only_codex_main_assigns_matching_native_writers(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    invite = reserve(call)["invitation"]
    assert "--task-key" in reserve(call)["next"]
    call("advisor-a", "join", invite, error=True)
    call("main-a", "join", invite, participant="writer")
    path = root / "main-a" / "store.json"
    before = path.read_bytes()
    call("main-a", "reserve", "spec-author", "impl", "--writer", error=True)
    call("main-a", "reserve", "finder", "finder", "--writer", error=True)
    dispatch(call, key="", error=True)
    dispatch(call, participant="writer", error=True)
    dispatch(call, seat="finder", error=True)
    assert path.read_bytes() == before


@pytest.mark.parametrize("prose", [False, True])
@pytest.mark.parametrize("transition", ["paused", "completed"])
def test_saved_writer_page_only_directs_the_current_task(coordination, prose, transition):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_poll

    root, call, host = coordination
    call("main-a", "init")
    invite = reserve(call)["invitation"]
    task = dispatch(call, message="read " * 5000 + "last input")["assignment_id"]
    call("main-a", "join", invite, participant="writer")
    page = call("main-a", "poll", participant="writer")
    assert page["kind"] == "delivery"

    def last():
        offset = "0"
        for _ in range(10):
            result = call("main-a", "lookup", "delivery", page["id"], "--offset", offset,
                          participant="writer", prose=prose)
            if prose:
                body, step = result.rsplit("next: ", 1)
                if "--offset " not in step:
                    break
                offset = step.split("--offset ")[1].split()[0]
            else:
                body, step = result["text"], result["next"]
                if result["next_offset"] is None:
                    break
                offset = str(result["next_offset"])
        else:
            pytest.fail("writer delivery did not reach its final page")
        assert "last input" in body
        return step.strip()

    assert f"complete {task}" in last()
    if transition == "paused":
        call("main-a", "blocked", "Review", participant="writer")
    else:
        call("main-a", "complete", task, "ready", participant="writer")
        dispatch(call, key="second")
    step = last()
    assert "complete " not in step
    if transition == "completed":
        assert step.endswith(" poll")
        with coordination_poll.Pulse(api.Caller(root, "main-a", host, "writer"), 300, 5):
            step = last()
            assert "collect the existing poll" in step and "coordination poll" not in step


def test_cancelling_writer_retires_only_its_approval(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    invite = reserve(call)["invitation"]
    task = dispatch(call)["assignment_id"]
    call("main-a", "join", invite, participant="writer")
    call("main-a", "poll", participant="writer")
    call("main-a", "blocked", "Review", participant="writer")
    report = call("main-a", "poll")
    call("main-a", "send", "impl", "approved", "--resume-task", task)
    ordinary = call("main-a", "send", "impl", "retain")
    finish(call, invite, "--cancel", task)
    path = root / "main-a" / "store.json"
    before = path.read_bytes()
    call("main-a", "send", "impl", "late", error=True)
    assert path.read_bytes() == before
    assert call("main-a", "poll") == report
    assert call("main-a", "poll", "--ack", report["message_id"]).get("wait") is False
    invite = reserve(call)["invitation"]
    next_task = dispatch(call, key="second")
    call("main-a", "join", invite, participant="replacement")
    assert call("main-a", "poll", participant="replacement")["message_id"] == ordinary["message_id"]
    work = call("main-a", "poll", "--ack", ordinary["message_id"], participant="replacement")
    assert work["assignment_id"] == next_task["assignment_id"]
