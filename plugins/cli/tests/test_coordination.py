from __future__ import annotations

import fcntl
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from pathlib import Path
from threading import Event

import pytest

from quality.cli_test_support import run_cli

from .gear_test_support import assignment_actions

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from .gear_test_support import (
    GEAR,
    REPO,
    assert_poll_text,
    batch_body,
    recover_output,
    saved,
)

HOST_PAIRS = [("claude", "codex"), ("codex", "claude")]
include_pi = pytest.mark.parametrize("coordination", [*HOST_PAIRS, ("pi", "claude")],
                                    ids=["claude", "codex", "pi"], indirect=True)


def assert_reader_can_act(root, host, session, participant, step):
    """Each reader can carry out the next step from its own seat."""
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli, participant_evidence

    if not isinstance(step, str) or not (root / session / "store.json").is_file():
        return
    caller = api.Caller(root, session, host, participant)
    store = api.observe(caller)
    if store is None:
        return
    reader = f"{host} {store.seat} got: {step}"
    live = participant_evidence.poll_valid(store, store.seat)[0]
    if "collect the existing poll" in step:
        assert live, f"no poll runs for {reader}"
    for clause in re.split(r"[;\n]|\. ", step):
        if re.search(r"\b(ask main|main checks|main runs)\b", clause, re.IGNORECASE):
            continue
        for target, verb in re.findall(r"--host (\w+) cli coordination (\w+)", clause):
            assert target == host, f"command for another host: {reader}"
            if verb == "poll" and live:
                assert coordination_cli._managed_main(caller) and "--ack" in clause, f"duplicate poll for {reader}"
            writer_control = verb == "send" and re.search(r"\s--(?:task-key|resume-task)(?=[=\s]|$)", clause)
            assert store.seat == "main" or not (writer_control or verb in api.MAIN_COORDINATION_COMMANDS), (
                f"main-only command: {reader}")


@pytest.fixture(params=HOST_PAIRS)
def coordination(request, tmp_path, monkeypatch):
    from bootgear_cli import clikit, coordination_cli

    main_host, advisor_host = request.param
    real = request.node.get_closest_marker("real_gear") is not None or os.getenv("BOOTGEAR_TEST_REAL_GEAR") == "1"
    root = tmp_path / "coordination"
    if main_host == "pi":
        monkeypatch.setenv("BOOTGEAR_PI_INSTANCE", "fixture")

    def call(session, *argv, participant=None, error=None, route=("cli", "coordination"), body="", bound=True,
             prose=False, in_process_wait=False):
        host = advisor_host if session.startswith("advisor") else main_host
        env = dict(os.environ, BOOTGEAR_COORDINATION_DIR=str(root))
        for name in ("BOOTGEAR_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID",
                     "BOOTGEAR_COORDINATION_PARTICIPANT", "BOOTGEAR_COORDINATION_ROOT_SESSION_ID", "PI_SESSION_ID"):
            env.pop(name, None)
        if host == "pi":
            env["PI_SESSION_ID"] = participant or session
            env["BOOTGEAR_COORDINATION_ROOT_SESSION_ID"] = session
            if env.get("BOOTGEAR_PI_MANAGED") == "1":
                from bootgear_cli import hook_loader, pi_context
                identity = env["PI_SESSION_ID"]
                if not hook_loader.store_path("pi", identity).exists():
                    plugins = [{"name": path.name, "root": str(path), "enabled": True}
                               for path in (REPO / "plugins").iterdir() if (path / "gear.toml").is_file()]
                    pi_context.write_inventory({"session_id": identity, "cwd": str(REPO), "inventory": {"plugins": plugins}})
        else:
            env["CODEX_SESSION_ID" if host == "codex" else "CLAUDE_CODE_SESSION_ID"] = session
        if bound:
            env["BOOTGEAR_COORDINATION_PARTICIPANT"] = participant or ":host"
        mode = "--prose" if prose else "--json"
        if (route == ("cli", "coordination") and not real and not error and bound
                and ("--wait" not in argv or in_process_wait) and threading.current_thread() is threading.main_thread()):
            program = clikit.gear_command(*route, host=host)
            env.update(BOOTGEAR_HOST=host, BOOTGEAR_PROG=program, GEAR_ROOT=str(REPO), GEAR_CALLER_CWD=str(REPO))
            result = run_cli(coordination_cli.main, [program, *argv, mode], env=env, cwd=REPO, stdin=body)
        else:
            result = subprocess.run([str(GEAR), "--root", str(REPO), "--host", host, *route, *argv, mode],
                                    env=env, input=body, text=True, capture_output=True, timeout=15, check=False)
        if error:
            assert result.returncode != 0, result.stdout
            detail = result.stderr or result.stdout
            if error is True:
                assert json.loads(detail)["error"]["command"] == argv[0]
            else:
                assert error in detail
            return detail
        assert result.returncode == 0, result.stderr
        if prose:
            return result.stdout
        value = json.loads(result.stdout)
        if isinstance(value, dict):
            assert_reader_can_act(root, host, session, participant, value.get("next"))
        return value

    def plan_assignment(seat, message, request_key=None):
        from bootgear_cli import coordination as store_api

        caller = store_api.Caller(root, "main-a", main_host, None)
        with store_api.transaction(caller) as store:
            key = request_key or store_api._key(store.seat, store_api._key(seat, message))
            return store_api._assign_from_plan(store, seat, store.seat, message, request_key=key)

    call.plan = plan_assignment  # pyright: ignore[reportFunctionMemberAccess]

    return root, call, main_host


def _workflow_state(path):
    return json.loads(path.read_text())


def _record_activity(root, host, session, participant=None):
    from bootgear_cli import coordination, participant_evidence

    caller = coordination.Caller(root, session, host, participant)
    store = coordination.observe(caller)
    assert store is not None
    event = {"session_id": session, "hook_event_name": "PostToolUse", "tool_name": "Read",
             "tool_use_id": f"read-{session}-{participant or 'root'}"}
    if participant:
        event["agent_id"] = participant
    participant_evidence.record_hook_event(store, host, event)


def _finish_native_refresh(root, host, statuses, diagnostic=""):
    from bootgear_cli import coordination, participant_evidence

    caller = coordination.Caller(root, "main-a", host, None)
    store = coordination.observe(caller)
    assert store is not None
    tool_use_id = "native-status-test"
    participant_evidence.begin_status_refresh(store, tool_use_id)
    participant_evidence.finish_status_refresh(store, tool_use_id, statuses, diagnostic)


@pytest.mark.real_gear
def test_requester_first_delivers_through_default_store(coordination):
    root, call, _ = coordination
    call("advisor-a", "poll", error="no coordination store")
    assert not root.exists()
    call("main-a", "init")
    invitation = call("main-a", "reserve", "r2", "refuter")["invitation"]
    request = call.plan("r2", "Refute this claim")
    call("advisor-a", "join", invitation)
    assert (root / "advisor-a").is_symlink()
    assert (root / "advisor-a").resolve() == root / "main-a"
    item = call("advisor-a", "poll")
    assert item["kind"] == "assignment"
    assert item["assignment_id"] == request["assignment_id"]
    assert item["message"] == "Refute this claim"
    assert call("advisor-a", "poll") == item
    call("advisor-a", "poll", "--ack", item["message_id"])
    done = call("advisor-a", "complete", item["assignment_id"], "No refutation")
    assert done["status"] == "complete"
    assert call("advisor-a", "complete", item["assignment_id"], "No refutation") == done
    for _ in range(25):
        assert call("advisor-a", "poll")["status"] == "idle"
    result = call("main-a", "poll")
    assert result["kind"] == "result"
    assert result["message"] == "No refutation"
    assert result["assignment_id"] == item["assignment_id"]
    assert call.plan("r2", "Refute this claim")["assignment_id"] == item["assignment_id"]


def test_waiting_poll_next_step_follows_the_caller_host(coordination):
    _, call, main_host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "impl", "impl")["invitation"]
    call("main-a", "join", invitation, participant="impl-agent")
    for command in ("poll", "poll --wait 0"):
        assert_poll_text(call("main-a", *command.split(), prose=True), main_host)
    assert "next" in call("main-a", "poll")
    assert_poll_text(call("main-a", "poll")["next"], main_host)


def test_codex_wait_keeps_ack_ids_and_quoted_program(tmp_path):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli

    caller = api.Caller(tmp_path, "main-a", "codex", None)
    program = r"""'/path with "quotes" and \slash/gear' --host codex cli coordination"""
    _, _, step = coordination_cli.render("poll", {"kind": "message", "message_id": "m1,m2"}, caller, program)
    assert step and json.dumps(program + " poll --wait 1700 --ack m1,m2") in step


def test_managed_pi_next_step_leaves_the_main_poll_to_the_extension(tmp_path, monkeypatch):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import coordination_cli

    monkeypatch.setenv("BOOTGEAR_PI_MANAGED", "1")
    caller = store_api.Caller(tmp_path, "main-a", "pi", None)
    _, _, step = coordination_cli.render("poll", {"status": "idle"}, caller, "gear cli coordination")
    assert step is not None and "Pi maintains the main poll" in step
    assert "poll --wait" not in step and "write_stdin" not in step


def test_native_participant_and_blocked_report(coordination):
    _, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "finder-1", "finder")["invitation"]
    call("main-a", "join", invitation, participant="native-agent-a")
    request = call.plan("finder-1", "Find relevant claims")
    args = {"participant": "native-agent-a"}
    item = call("main-a", "poll", **args)
    assert item["executor_seat"] == "finder-1"
    assert item["receiver_seat"] == "main"
    call("main-a", "blocked", "Evidence is unavailable", **args)
    report = call("main-a", "poll")
    assert report["kind"] == "blocked"
    assert report["seat"] == "finder-1"
    assert report["assignment_id"] == request["assignment_id"]
    assert call("main-a", "poll", **args) == item
    call("main-a", "complete", item["assignment_id"], **args)
    result = call("main-a", "poll", "--ack", report["message_id"])
    assert result["status"] == "complete"
    assert result["message"] is None


def test_requester_can_queue_more_than_two_assignments(coordination):
    _, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    call("advisor-a", "join", invitation)
    requests = [call.plan("advisor", f"Request {index}") for index in range(3)]
    assert call.plan("advisor", "Request 2") == requests[2]
    for request in requests:
        assignment = call("advisor-a", "poll")
        assert assignment["assignment_id"] == request["assignment_id"]
        call("advisor-a", "complete", assignment["assignment_id"], "Checked")


def test_live_replacement_and_wrong_seat_are_refused(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "r2", "refuter")["invitation"]
    call("advisor-a", "join", invitation)
    call("advisor-a", "heartbeat")
    request = call.plan("r2", "Check the scope")
    record = root / "main-a" / "store.json"
    before = record.read_bytes()
    call("main-a", "replace", "r2", error="seat is live")
    call("main-a", "complete", request["assignment_id"], error="executor seat")
    call("main-a", "poll", participant="unbound-agent", error="participant has no seat")
    assert record.read_bytes() == before


@include_pi
def test_replacement_pauses_on_unknown_and_respects_restart_grace(coordination, monkeypatch):
    from bootgear_cli import clikit, participant_evidence
    from bootgear_cli import coordination as store_api

    root, call, main_host = coordination
    other_host = "codex" if main_host == "claude" else "claude"
    main = store_api.Caller(root, "main-a", main_host, None)
    advisor = store_api.Caller(root, "advisor-a", other_host, None)
    call("main-a", "init")
    invitation = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    store_api.join(advisor, invitation, store_api.DEFAULT_TIMEOUT)
    index = root / "main-a" / "store.json"
    before = index.read_bytes()

    with pytest.raises(clikit.Refusal) as unknown:
        store_api.replace(main, "advisor")
    assert "seat status is unknown" in unknown.value.message
    if main_host == "pi":
        assert "extension maintains the poll" in unknown.value.message
        assert "poll --wait" not in unknown.value.message
    else:
        assert_poll_text(unknown.value.message, main_host)
    assert index.read_bytes() == before

    store = store_api.observe(advisor)
    assert store is not None
    restart_at = time.time()
    with monkeypatch.context() as clock:
        clock.setattr(store_api.time, "time", lambda: restart_at)
        participant_evidence.write_heartbeat(store, restarting=True)
    with monkeypatch.context() as clock:
        clock.setattr(store_api.time, "time", lambda: restart_at + 11)
        with pytest.raises(clikit.Refusal) as in_grace:
            store_api.replace(main, "advisor")
    assert "seat is in restart grace" in in_grace.value.message
    assert index.read_bytes() == before

    with monkeypatch.context() as clock:
        clock.setattr(store_api.time, "time", lambda: restart_at + store_api.RESTART_GRACE + 1)
        replaced = store_api.replace(main, "advisor")
    assert replaced["status"] == "replaced"


def test_missing_tool_binding_cannot_use_the_main_seat(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    record = root / "main-a" / "store.json"
    before = record.read_bytes()
    call("main-a", "reserve", "unexpected", "advisor", bound=False,
         error="no coordination caller binding")
    assert record.read_bytes() == before


def test_index_is_minimal_and_scoped_to_the_shared_host(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    index = json.loads((root / "main-a" / "store.json").read_text())

    assert index["schema_version"] == 1
    assert index["shared_host_id"] == "main-a"
    assert set(index["records"]) == {"assignments", "deliveries", "slates"}
    assert index["records"] == {"assignments": {}, "deliveries": [], "slates": {}}
    assert not {"assignments", "deliveries", "slates", "activity", "heartbeat_at"} & index.keys()
    assert set(index["seats"]["main"]) == {"role", "invitation", "occupant", "generation"}


def test_manual_assignment_command_is_removed(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    call("main-a", "reserve", "r2", "refuter")
    index = root / "main-a" / "store.json"
    before = index.read_bytes()

    call("main-a", "assign", "r2", "Review this claim", error="invalid choice")

    assert index.read_bytes() == before


def test_communication_delivery_precedes_an_older_assignment(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    call("advisor-a", "join", invitation)
    assignment = call.plan("advisor", "Earlier tracked work")
    call("main-a", "send", "advisor", "New context")

    message = call("advisor-a", "poll")
    assert (message["kind"], message["message"]) == ("message", "New context")
    work = call("advisor-a", "poll", "--ack", message["message_id"])
    assert work["assignment_id"] == assignment["assignment_id"]
    repeated = call("advisor-a", "poll", "--ack", work["message_id"])
    assert repeated["assignment_id"] == assignment["assignment_id"]
    index = root / "main-a" / "store.json"
    before = index.read_bytes()
    call("main-a", "poll", "--ack", work["message_id"], error="does not belong")
    assert index.read_bytes() == before
    assert call("advisor-a", "complete", assignment["assignment_id"], "Done")["status"] == "complete"


def test_all_communication_kinds_keep_order_before_assignments(coordination):
    _, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    call("advisor-a", "join", invitation)
    older = call.plan("main", "Earlier main work")
    advisor_work = call.plan("advisor", "Check the draft")
    message = call("advisor-a", "send", "main", "Please clarify this point")
    blocker = call("advisor-a", "blocked", "The draft lacks a source")
    delivered = call("advisor-a", "poll")
    assert delivered["assignment_id"] == advisor_work["assignment_id"]
    call("advisor-a", "complete", advisor_work["assignment_id"], "Checked")

    first = call("main-a", "poll")
    second = call("main-a", "poll", "--ack", first["message_id"])

    assert [(row["kind"], row["message_id"]) for row in first["messages"]] == [
        ("message", message["message_id"]), ("blocked", blocker["message_id"]),
        ("result", f"m{int(blocker['message_id'][1:]) + 1}")]
    assert second["kind"] == "assignment"
    assert second["assignment_id"] == older["assignment_id"]
    assert second["status"] == "open"


def test_owner_can_repeat_delivery_ack_without_completing_assignment(coordination):
    _, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    call("advisor-a", "join", invitation)
    assignment = call.plan("advisor", "Review the draft")
    delivered = call("advisor-a", "poll")

    first = call("advisor-a", "poll", "--ack", delivered["message_id"])
    second = call("advisor-a", "poll", "--ack", delivered["message_id"])

    assert first["assignment_id"] == assignment["assignment_id"]
    assert second["assignment_id"] == assignment["assignment_id"]
    assert second["status"] == "open"


def test_replacement_keeps_unread_assignment(coordination):
    _, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "r2", "refuter")["invitation"]
    request = call.plan("r2", "Check the scope")
    result = call("main-a", "replace", "r2")
    assert result["status"] == "replaced"
    assert result["seat"] == "r2"
    assert result["invitation"] != invitation
    call("advisor-a", "join", invitation, error="invitation is no longer valid")
    call("advisor-b", "join", result["invitation"])
    first = call("advisor-b", "poll")
    second = call("advisor-b", "poll")
    assert first == second
    assert first["assignment_id"] == request["assignment_id"]


@include_pi
def test_replaced_occupant_cannot_read_its_old_result(coordination, monkeypatch):
    from bootgear_cli import coordination as store_api

    root, call, main_host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "r2", "refuter")["invitation"]
    advisor_host = "codex" if main_host == "claude" else "claude"
    original = store_api.Caller(root, "advisor-a", advisor_host, None)
    now = time.time()
    with monkeypatch.context() as stale:
        stale.setattr(store_api.time, "time", lambda: now - store_api.HEARTBEAT_TTL - 1)
        store_api.join(original, invitation, store_api.DEFAULT_TIMEOUT)
        joined = store_api.observe(original)
        assert joined is not None
        store_api.heartbeat(joined)
        with store_api.transaction(original) as store:
            request = store_api._assign_from_plan(
                store, "main", "r2", "Supply the reference", request_key="supply-reference")
    call("main-a", "complete", request["assignment_id"], "Reference attached")
    replacement = call("main-a", "replace", "r2")
    path = root / "main-a" / "store.json"
    before = path.read_bytes()
    assert call("advisor-a", "poll") == {"status": "stopped", "seat": "r2"}
    assert path.read_bytes() == before
    assert call("advisor-a", "init")["status"] == "ready"
    call("advisor-b", "join", replacement["invitation"])
    unread = call("advisor-b", "poll")
    assert unread["kind"] == "result"
    assert unread["message"] == "Reference attached"


def test_planner_failure_does_not_ack_or_write(coordination):
    from bootgear_cli import coordination as store_api

    root, call, main_host = coordination
    call("main-a", "init")
    with store_api.transaction(store_api.Caller(root, "main-a", main_host, None)) as store:
        store_api.activate(store, "claims", "absent-planner", "plan")
    path = root / "main-a" / "store.json"
    before = _workflow_state(path)
    call("main-a", "poll", error="coordination planner failed")
    assert _workflow_state(path) == before


@pytest.mark.parametrize("operation", ["poll", "complete"])
@pytest.mark.real_gear
def test_slow_planner_does_not_block_heartbeat_or_delivery(coordination, monkeypatch, operation):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import coordination_cli

    root, call, main_host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "r2", "refuter")["invitation"]
    call("advisor-a", "join", invitation)
    converge = ("converge", "converge")
    call("main-a", "init", "--refuters", "1", "--no-gap-hunt", "--lenses", "example", route=converge)
    caller = store_api.Caller(root, "main-a", main_host, None)
    argv = [operation]
    if operation == "complete":
        assignment = call("main-a", "poll")
        action = assignment_actions(assignment)[0]["input"]
        call("main-a", "act", "--input", "-", body=batch_body(assignment, [action], complete=False), route=converge)
        argv.append(assignment["assignment_id"])
    args = coordination_cli._parser().parse_args(argv)
    real_run = subprocess.run
    planner_running, finish_plan = Event(), Event()

    def pause_planner(argv, *args, **kwargs):
        if tuple(argv[-2:]) == ("converge", "plan"):
            planner_running.set()
            assert finish_plan.wait(10)
            output = '{"workflow": []}' if operation == "complete" else "null"
            return subprocess.CompletedProcess(argv, 0, stdout=output, stderr="")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", pause_planner)
    with ThreadPoolExecutor(max_workers=1) as pool:
        if operation == "complete":
            pending = pool.submit(coordination_cli._transaction, caller, args)
        else:
            pending = pool.submit(coordination_cli.poll, caller, args.ack, args.wait, args.timeout)
        try:
            assert planner_running.wait(5)
            assert call("advisor-a", "heartbeat", "--timeout", "0")["status"] == "live"
            sent = call("advisor-a", "send", "main", "Information during planning", "--timeout", "0")
        finally:
            finish_plan.set()
        result = pending.result()
    if operation == "complete":
        assert result == {"assignment_id": argv[1], "status": "complete"}
        result = call("main-a", "poll")
    assert result["message_id"] == sent["message_id"]


@pytest.mark.real_gear
def test_poll_retries_if_slate_changes_while_planner_runs(coordination, monkeypatch):
    from bootgear_cli import coordination as store_api

    root, call, main_host = coordination
    config = root.parent / "planner-config.yaml"
    config.write_text("parallelism: {finder: 1, r1: 1, r2: 1, max_workers: 3}\n")
    angles = root.parent / "planner-angles.yaml"
    angles.write_text("- {id: first, tag: find, tell: first, asks: first}\n"
                      "- {id: second, tag: find, tell: second, asks: second}\n")
    converge = ("converge", "converge")
    call("main-a", "init")
    slate = call("main-a", "init", "--refuters", "1", "--lenses", "example", "--angles", str(angles),
                 "--config", str(config), route=converge)
    finder = next(row for row in slate["participants"] if row["seat"] == "finder")
    call("main-a", "join", finder["invitation"], participant="finder")
    assignment = call("main-a", "poll", participant="finder")

    def act(action, angle, **fields):
        value = next(row["input"] for row in assignment_actions(assignment)
                     if row["input"]["action"] == action and row["input"]["angle"] == angle)
        call("main-a", "act", "--input", "-", participant="finder", route=converge,
             body=batch_body(assignment, [{**value, **fields}], complete=False))

    real_run = subprocess.run
    planner_running, finish_plan = Event(), Event()

    def pause_first_plan(argv, *args, **kwargs):
        if tuple(argv[-2:]) == ("converge", "plan") and not planner_running.is_set():
            planner_running.set()
            assert finish_plan.wait(10)
        return real_run(argv, *args, **kwargs)

    caller = store_api.Caller(root, "main-a", main_host, None)
    monkeypatch.setenv("BOOTGEAR_HOST", main_host)
    monkeypatch.setenv("GEAR_ROOT", str(REPO))
    monkeypatch.setattr(subprocess, "run", pause_first_plan)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(store_api.poll, caller, None)
        try:
            assert planner_running.wait(5)
            act("find-run", "first", tell="Read the first path", searches="Inspect the first path",
                positive_control="Read a known line", result="none")
            act("file", "second", loc="example.py:1", claim="The second caller loses its result.",
                trigger="Run the second caller", evidence="No result comes back.", tier="traced")
        finally:
            finish_plan.set()
        result = pending.result()
    assert result["status"] == "retry", result
    current = store_api.poll(caller, None)
    assert current["status"] == "blocked", current
    [owner] = current["blocked"]
    assert owner["seat"] == "finder"
    assert owner["identity"]["participant"] == "finder"
    assert any(assignment["assignment_id"] in subject for subject in owner["subjects"])
    assert owner["activeness"] == "inactive"


def test_finder_completing_early_gets_the_domain_refusal_without_main_only_verbs(coordination):
    root, call, _ = coordination
    config = root.parent / "planner-config.yaml"
    config.write_text("parallelism: {finder: 1, r1: 1, r2: 1, max_workers: 3}\n")
    angles = root.parent / "planner-angles.yaml"
    angles.write_text("- {id: first, tag: find, tell: first, asks: first}\n")
    converge = ("converge", "converge")
    call("main-a", "init")
    slate = call("main-a", "init", "--refuters", "1", "--lenses", "example", "--angles", str(angles),
                 "--config", str(config), route=converge)
    finder = next(row for row in slate["participants"] if row["seat"] == "finder")
    call("main-a", "join", finder["invitation"], participant="finder")
    assignment = call("main-a", "poll", participant="finder")
    path = root / "main-a" / "store.json"
    before = path.read_bytes()
    main_only = ("init", "reserve", "replace", "release")
    prose = call("main-a", "complete", assignment["assignment_id"], participant="finder", prose=True,
                 error="finish the assignment's evidence before completing it")
    assert "coordination planner failed" not in prose
    assert "find-run or angle-na lens example angle first" in prose
    assert "claim " not in prose
    commands = next(line for line in prose.splitlines() if line.startswith("commands: "))
    assert not set(commands.removeprefix("commands: ").split(", ")) & set(main_only)
    detail = json.loads(call("main-a", "complete", assignment["assignment_id"], participant="finder",
                             error="finish the assignment's evidence before completing it"))["error"]
    assert not set(detail["commands"]) & set(main_only)
    assert path.read_bytes() == before


def test_store_plans_one_main_assignment_for_each_slate(coordination):
    root, call, _ = coordination
    converge = ("converge", "converge")
    call("main-a", "init")
    init = ("init", "--refuters", "1", "--no-gap-hunt", "--lenses", "example")
    one = call("main-a", *init, route=converge)
    call("main-a", "init", "--refuters", "1", route=converge, error="finish the active slate")
    first = call("main-a", "poll")
    duplicate = call("main-a", "poll")
    assert first["assignment_id"] == duplicate["assignment_id"]
    assert "templates" not in duplicate["work"]
    assert first["slate"] == one["slate"]
    assert first["work"]["phase"] == "cutoff"
    template = assignment_actions(first)[0]["input"]
    assert "assignment_id" not in template and "batch" not in first
    refusal = call("main-a", "act", "--input", "-", route=converge, body=json.dumps(template),
                   error="actions")
    assert json.loads(refusal)["error"]["examples"] == {}
    action = batch_body(first, [template])
    call("main-a", "act", one["slate"], "--input", "-", route=converge, body=action,
         error="omit the slate, --dir, and --as")
    written = call("main-a", "act", "--input", "-", route=converge, body=action)
    [event] = written["events"]
    assert event["event"] == "cutoff"
    assert "action_id" not in event
    assert written["assignment"]["status"] == "complete"
    assert "next_work" not in written
    assert_poll_text(written["next"], coordination[2])
    repeated = call("main-a", "act", "--input", "-", route=converge, body=action)
    assert repeated == saved(written)
    assert call("main-a", "gate", route=converge)["ok"]
    call("main-a", "finish", route=converge)
    assert (root / "main-a" / "slates" / f"{one['slate']}.jsonl").is_file()
    two = call("main-a", *init, route=converge)
    assert two["slate"] != one["slate"]
    next_work = call("main-a", "poll")
    assert next_work["slate"] == two["slate"]
    assert next_work["assignment_id"] != first["assignment_id"]


@include_pi
@pytest.mark.real_gear
def test_parallel_finders_can_use_their_poll_action_files(coordination):
    root, call, _ = coordination
    converge = ("converge", "converge")
    config = root.parent / "parallel-config.yaml"
    config.write_text("parallelism: {finder: 2, r1: 1, r2: 1, max_workers: 3}\n")
    angles = root.parent / "parallel-angles.yaml"
    angles.write_text("- {id: first, tag: find, tell: first check, asks: first question}\n"
                      "- {id: second, tag: find, tell: second check, asks: second question}\n")
    call("main-a", "init")
    slate = call("main-a", "init", "--refuters", "1", "--lenses", "example", "--config", str(config),
                 "--angles", str(angles), route=converge)
    roster = {seat["seat"]: seat for seat in slate["participants"]}
    seats = ("finder", "finder-2")
    for seat in seats:
        call("main-a", "join", roster[seat]["invitation"], participant=seat)

    def poll(seat):
        return call("main-a", "poll", participant=seat)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assignments = list(pool.map(poll, seats))
    files = []
    for seat, assignment in zip(seats, assignments, strict=True):
        guidance = assignment["next"]
        assert poll(seat)["next"] == guidance
        filename = shlex.split(guidance.split(" act --input ", 1)[1])[0]
        assert f"Save this JSON to {filename}" in guidance.splitlines()
        assert Path(filename).parent == (root / "main-a").resolve()
        path = Path(filename)
        action = next(row["input"] for row in assignment_actions(assignment)
                      if row["input"]["action"] == "find-run")
        action.update(tell="Read the assigned path", searches="Read the samples",
                      positive_control="Read the control", result="none")
        path.write_text(batch_body(assignment, [action]))
        files.append(path)

    for seat, assignment, path in zip(seats, assignments, files, strict=True):
        done = call("main-a", "act", "--input", str(path), route=converge, participant=seat)
        assert done["assignment"]["status"] == "complete"
        assert path.name == f"action-{slate['slate']}-{assignment['assignment_id']}.json"


@pytest.mark.real_gear
def test_review_coverage_and_empty_gap_hunt_share_store_with_advice(coordination, monkeypatch):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import participant_evidence

    root, call, main_host = coordination
    converge = ("converge", "converge")
    call("main-a", "init")
    angles = root.parent / "find.yaml"
    angles.write_text("- {id: example, tag: find, tell: sample tell, asks: sample question}\n")
    opened = call("main-a", "init", "--lenses", "example", "--angles", str(angles), route=converge)
    roster = {seat["seat"]: seat for seat in opened["participants"]}
    call("main-a", "join", roster["finder"]["invitation"], participant="native-finder")
    call("advisor-gap", "join", roster["gap-hunter"]["invitation"])
    advisor_invite = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    call("advisor-a", "join", advisor_invite)
    request = call.plan("advisor", "Check an unrelated design")
    assert call("advisor-a", "poll")["assignment_id"] == request["assignment_id"]
    call("advisor-a", "complete", request["assignment_id"], "Checked")
    finder_work = call("main-a", "poll", participant="native-finder")
    assert finder_work["work"]["phase"] == "find"
    call("main-a", "complete", finder_work["assignment_id"], participant="native-finder",
         error="finish the assignment")
    action = next(row["input"] for row in assignment_actions(finder_work)
                  if row["input"]["action"] == "find-run")
    action.update(tell="No issue", searches="Read the sample", positive_control="Read the control", result="none")
    call("main-a", "act", "--input", "-", body=batch_body(finder_work, [action]), route=converge,
         participant="native-finder")
    gap = call("advisor-gap", "poll")
    assert gap["work"]["phase"] == "gap-hunt"
    assert gap["work"]["items"][0]["lenses"] == ["example"]
    assert "filed" not in gap["work"]["items"][0]
    advisor_host = "codex" if main_host == "claude" else "claude"
    _record_activity(root, advisor_host, "advisor-gap")
    result = call("main-a", "poll")
    while delivery := result.get("message_id"):
        result = call("main-a", "poll", "--ack", delivery)
    assert result["status"] == "idle", result
    main = store_api.Caller(root, "main-a", main_host, None)
    future = time.time() + participant_evidence.ACTIVITY_TTL + 1
    with monkeypatch.context() as clock:
        clock.setattr(store_api.time, "time", lambda: future)
        stalled = store_api.poll(main, None)
    assert stalled["status"] == "blocked"
    [owner] = stalled["blocked"]
    assert owner["seat"] == "gap-hunter"
    assert any(gap["assignment_id"] in subject for subject in owner["subjects"])
    assert call("advisor-gap", "poll")["assignment_id"] == gap["assignment_id"]
    result = call("advisor-gap", "act", "--input", "-", route=converge, body=batch_body(gap, []))
    assert result["assignment"]["assignment_id"] == gap["assignment_id"]
    assert result["assignment"]["status"] == "complete"
    assert call("advisor-gap", "act", "--input", "-", route=converge, body=batch_body(gap, [])) == saved(result)
    assert "gap-hunt-done" not in (root / "main-a" / "slates" / f"{opened['slate']}.jsonl").read_text()
    assert call("main-a", "status", route=converge)["phase"] == "cutoff"
    store = store_api.observe(store_api.Caller(root, "main-a", main_host, None))
    assert store is not None
    workflow = store.state["slates"][opened["slate"]]["workflow"]
    assert [event["event"] for event in workflow] == ["find-run", "gap-hunt-done"]

    delivered = call("main-a", "poll")
    assert delivered["work"]["phase"] == "cutoff"
    call.plan("advisor", "Check another unrelated design")
    next_work = call("main-a", "poll")
    assert next_work["assignment_id"] == delivered["assignment_id"]
    assert next_work.get("work", {}).get("phase") == "cutoff", next_work


@include_pi
def test_three_claims_can_complete_successive_attack_batches(coordination):
    root, call, _ = coordination
    converge = ("converge", "converge")
    config = root.parent / "converge.yaml"
    config.write_text("steps: {cut: none, escalate: false, gap_hunt: false}\n"
                      "parallelism: {finder: 1, r1: 1, r2: 1, max_workers: 3}\n")
    angles = root.parent / "angles.yaml"
    angles.write_text("- {id: sample, tag: find, tell: sample tell, asks: sample question}\n")
    call("main-a", "init")
    review = call("main-a", "init", "--refuters", "1", "--lenses", "example", "--angles", str(angles),
                  "--config", str(config), route=converge)
    seats = {member["seat"]: member for member in review["participants"]}
    for seat in ("finder", "r1"):
        call("main-a", "join", seats[seat]["invitation"], participant=seat)

    def act(seat, assignment, actions):
        result = call("main-a", "act", "--input", "-", body=batch_body(assignment, actions),
                      route=converge, participant=seat)
        return recover_output(result, lambda kind, identifier, offset, presentation: call(
            "main-a", "lookup", kind, identifier, "--offset", str(offset), "--presentation", str(presentation), participant=seat))

    finding = call("main-a", "poll", participant="finder")
    actions = {row["input"]["action"]: row["input"] for row in assignment_actions(finding)}
    files = [{**actions["file"], "loc": f"src/example.py:{number + 1}", "claim": f"Caller {number + 1} loses a value.",
              "trigger": f"Call route {number + 1}.", "evidence": f"Check caller {number + 1}.", "tier": "traced"}
             for number in range(3)]
    find_run = {**actions["find-run"], "tell": "Three callers lose values.", "searches": "Read callers.",
                "positive_control": "Read the repair.", "result": [f"actions[{number}]" for number in range(3)]}
    done = act("finder", finding, [*files, find_run])
    assert done["assignment"]["status"] == "complete"
    assert len(done["claims"]) == 3
    first = call("main-a", "poll", participant="r1")
    assert first["work"]["caps"]["fresh_eye"] == 5
    first_checks = [row["input"] for row in assignment_actions(first) if row["input"]["action"] == "no-refutation"]
    assert len(first_checks) == 3
    call("main-a", "complete", first["assignment_id"], participant="r1", error="fixed angles left")

    def checked(action, **fields):
        checks = [{**check, "tell": "No contrary evidence.", "evidence": "Read the caller.",
                   "searches": "Read paths.", "positive_control": "Read the control"}
                  for check in action["checks"]]
        if action["batch"] == "fresh-eye":
            checks[0]["angle"] = "Validate subsequent read"
        return {**action, "checks": checks, **fields}

    result = act("r1", first, [checked(action) for action in first_checks])
    work = result["next_work"]
    assert {row["input"]["batch"] for row in assignment_actions(work)
            if row["input"]["action"] == "no-refutation"} == {"fresh-eye"}
    for _ in range(8):
        if work.get("status") == "idle":
            break
        batch = [checked(row["input"], **({"last": True} if row["input"]["batch"] == "fresh-eye" else {}))
                 for row in assignment_actions(work) if row["input"]["action"] == "no-refutation"]
        result = act("r1", work, batch)
        work = result["next_work"]
    assert work["status"] == "idle"
    assert "end this idle turn" in result["next"]
    assert work["status"] == "idle"
    call("main-a", "cutoff", route=converge)
    assert call("main-a", "gate", route=converge)["ok"]
    call("main-a", "finish", route=converge)


@pytest.mark.parametrize("event", ["Stop", "SessionStart"])
@pytest.mark.real_gear
def test_paired_hook_preserves_guard_and_store(coordination, event):
    root, call, main_host = coordination
    other_host = "claude" if main_host == "codex" else "codex"
    call("main-a", "init")
    entry = call("main-a", "reserve", "advisor", "advisor")
    call("advisor-a", "join", entry["invitation"])
    assert _advisor_event(root, other_host, "advisor-a", "Stop")["decision"] == "block"
    call.plan("advisor", "Read the draft")
    state = root / "main-a" / "store.json"
    before = (state.read_bytes(), state.stat().st_mtime_ns)
    with (state.parent / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        output = _advisor_event(root, other_host, "advisor-a", event)
    if event == "Stop":
        assert output.get("decision") == "block"
    else:
        assert "poll" in output.get("hookSpecificOutput", {}).get("additionalContext", "")
        from bootgear_cli import coordination as api
        from bootgear_cli import coordination_poll
        caller = api.Caller(root, "main-a", main_host, None)
        with coordination_poll.Pulse(caller, 300, 5):
            assert _advisor_event(root, main_host, "main-a", event) == {}
    assert (state.read_bytes(), state.stat().st_mtime_ns) == before
    call("main-a", "release", "advisor")
    with (state.parent / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        assert _advisor_event(root, other_host, "advisor-a", "Stop") == {}


def _advisor_event(root, host, session, event, **fields):
    env = dict(os.environ, BOOTGEAR_COORDINATION_DIR=str(root))
    for name in ("BOOTGEAR_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID"):
        env.pop(name, None)
    env["CODEX_SESSION_ID" if host == "codex" else "CLAUDE_CODE_SESSION_ID"] = session
    payload = {"session_id": session, "hook_event_name": event, "source": "compact", **fields}
    result = subprocess.run([str(GEAR), "--root", str(REPO), "--host", host, "advisor", "hook"],
                            env=env, input=json.dumps(payload), text=True, capture_output=True,
                            timeout=5, check=True)
    return json.loads(result.stdout or "{}")


def test_activity_does_not_hide_a_missing_background_heartbeat(coordination, monkeypatch):
    from bootgear_cli import coordination as store_api

    root, call, main_host = coordination
    other_host = "claude" if main_host == "codex" else "codex"
    advisor = store_api.Caller(root, "advisor-a", other_host, None)
    call("main-a", "init")
    invitation = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    stale = time.time() - store_api.HEARTBEAT_TTL - 1
    with monkeypatch.context() as clock:
        clock.setattr(store_api.time, "time", lambda: stale)
        store_api.join(advisor, invitation, store_api.DEFAULT_TIMEOUT)
    assert call("advisor-a", "poll")["status"] == "idle"
    state = root / "main-a" / "store.json"
    before = state.read_bytes()
    output = _advisor_event(root, other_host, "advisor-a", "UserPromptSubmit")
    assert "heartbeat --wait 6180" in output["hookSpecificOutput"]["additionalContext"]
    assert state.read_bytes() == before
    with store_api.transaction(advisor) as store:
        store_api.heartbeat(store, background=True)
    assert _advisor_event(root, other_host, "advisor-a", "PostToolUse") == {}


@pytest.mark.real_gear
def test_requester_release_keeps_work_for_replacement(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    call("advisor-a", "join", invitation)
    request = call.plan("advisor", "Read this")
    original = call("advisor-a", "poll")
    assert original["assignment_id"] == request["assignment_id"]
    call("advisor-a", "poll", "--ack", original["message_id"])
    call("advisor-a", "release", "advisor", error="requires the main seat")
    assert call("main-a", "release", "advisor")["status"] == "released"
    state = root / "main-a" / "store.json"
    committed = state.read_bytes()
    with (state.parent / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        assert call("advisor-a", "poll", "--timeout", "0") == {"status": "stopped", "seat": "advisor"}
    assert state.read_bytes() == committed
    refused = call("advisor-a", "complete", request["assignment_id"], error=True)
    assert json.loads(refused)["error"]["next"]
    assert state.read_bytes() == committed
    replacement = call("main-a", "replace", "advisor")
    call("advisor-b", "join", replacement["invitation"])
    resumed = call("advisor-b", "poll")
    assert resumed["assignment_id"] == request["assignment_id"]
    call("advisor-b", "complete", resumed["assignment_id"], "Read")
    assert call("main-a", "poll")["message"] == "Read"
    call("main-b", "init")
    next_invitation = call("main-b", "reserve", "advisor", "advisor")["invitation"]
    call("advisor-a", "join", next_invitation)
    assert call("advisor-a", "poll")["status"] == "idle"


@pytest.mark.parametrize("joined", [False, True])
def test_standalone_advisor_work_blocks_without_a_listener(coordination, joined):
    _, call, _ = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    request = call.plan("advisor", "Check the draft")
    if joined:
        call("advisor-a", "join", invitation)
        call("advisor-a", "heartbeat")
    assignment_id = request["assignment_id"]
    if joined:
        initial = call("main-a", "poll")
        assert initial["status"] == "blocked", initial
        assert initial["blocked"][0]["liveness"] == "live"
        assert initial["blocked"][0]["activeness"] == "inactive"
        call("main-a", "release", "advisor")
    stalled = call("main-a", "poll")
    assert stalled["status"] == "blocked"
    [owner] = stalled["blocked"]
    assert owner["seat"] == "advisor"
    assert owner["identity"] is None
    assert any(assignment_id in subject for subject in owner["subjects"])

    if joined:
        invitation = call("main-a", "replace", "advisor")["invitation"]
    call("advisor-b", "join", invitation)
    assert call("advisor-b", "poll")["assignment_id"] == assignment_id


@pytest.mark.parametrize("assigned", [False, True])
def test_only_idle_advisor_leaves_after_requester_grace(coordination, monkeypatch, assigned):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import participant_evidence

    root, call, main_host = coordination
    main = store_api.Caller(root, "main-a", main_host, None)
    before_grace = time.time() - store_api.RESTART_GRACE - 5
    request = None
    with monkeypatch.context() as offline:
        offline.setattr(store_api.time, "time", lambda: before_grace)
        store_api.initialize(main, store_api.DEFAULT_TIMEOUT)
        with store_api.transaction(main) as store:
            entry = store_api.reserve(store, "advisor", "advisor")
            if assigned:
                request = store_api._assign_from_plan(
                    store, "advisor", "main", "Read the draft", request_key="advisor-read")
        store = store_api.observe(main)
        assert store is not None
        participant_evidence.record_hook_event(store, main_host, {
            "session_id": "main-a", "hook_event_name": "PostToolUse", "tool_name": "Read",
            "tool_use_id": "main-read",
        })
    call("advisor-a", "join", entry["invitation"])
    first = call("advisor-a", "poll")
    if request is not None:
        assert first["assignment_id"] == request["assignment_id"]
        second = call("advisor-a", "poll", "--ack", first["message_id"])
        assert second["assignment_id"] == request["assignment_id"]
        call("advisor-a", "complete", request["assignment_id"], "Read")
        first = call("advisor-a", "poll")
    assert first == {"status": "stopped", "seat": "advisor"}


def test_linked_advisor_stays_while_main_tool_is_in_flight(coordination, monkeypatch):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import participant_evidence

    root, call, main_host = coordination
    main = store_api.Caller(root, "main-a", main_host, None)
    old = time.time() - store_api.RESTART_GRACE - 5
    with monkeypatch.context() as clock:
        clock.setattr(store_api.time, "time", lambda: old)
        store_api.initialize(main, store_api.DEFAULT_TIMEOUT)
        with store_api.transaction(main) as store:
            invite = store_api.reserve(store, "advisor", "advisor")["invitation"]
        participant_evidence.record_hook_event(store, main_host, {
            "session_id": "main-a", "hook_event_name": "PreToolUse", "tool_name": "Bash",
            "tool_use_id": "long-running-main-tool",
        })

    call("advisor-a", "join", invite)
    assert call("advisor-a", "poll")["status"] == "idle"


@pytest.mark.parametrize("required", [False, True])
def test_advisor_launch_is_ready_only_and_optional_gap_keeps_review(coordination, required):
    root, call, main_host = coordination
    converge = ("converge", "converge")
    config = root.parent / "converge.yaml"
    config.write_text("parallelism: {finder: 1, r1: 1, r2: 1, max_workers: 4}\n")
    settlement = root.parent / "settlement.yaml"
    settlement.write_text("converge_seats: {r2: advisor}\n"
                          "advisor_roles:\n  roles: [refuter, gap-hunter]\n  brief: Act as r2.\n"
                          "  startup: deferred\n  launcher: start-advisor {seat} {invitation}\n")
    angles = root.parent / "angles.yaml"
    angles.write_text("- {id: sample, tag: find, tell: sample tell, asks: sample question}\n")
    call("main-a", "init")
    extra = ("--require-advisor",) if required else ()
    opened = call("main-a", "init", "--lenses", "example", "--angles", str(angles),
                  "--config", str(config), "--settlement", str(settlement), *extra, route=converge)
    roster = {row["seat"]: row for row in opened["participants"]}
    assert "launch" not in roster["gap-hunter"]
    assert "invitation" not in roster["gap-hunter"]
    assert "gap-hunter" not in {row["seat"] for row in call("main-a", "status", route=converge)["ready"]}
    call("main-a", "join", roster["finder"]["invitation"], participant="finder")
    finding = call("main-a", "poll", participant="finder")
    coverage = next(row["input"] for row in assignment_actions(finding)
                    if row["input"]["action"] == "find-run")
    coverage.update(tell="Read sample", searches="Read sources", positive_control="Read control", result="none")
    call("main-a", "act", "--input", "-", body=batch_body(finding, [coverage]), participant="finder", route=converge)
    launch = call("main-a", "poll")
    ready = next(row for row in call("main-a", "status", route=converge)["ready"] if row["seat"] == "gap-hunter")
    assert launch == {"kind": "launch", "status": "ready", "seat": "gap-hunter", "invitation": ready["invitation"],
                      "next": f"start-advisor gap-hunter {ready['invitation']}; after success run "
                              f"{GEAR} --host {main_host} cli coordination launched {ready['invitation']}"}
    call("main-a", "launched", ready["invitation"])
    waiting = call("main-a", "poll", "--wait", "0.01")
    assert waiting["status"] == "joining"
    assert "launch" not in waiting and "start-advisor" not in waiting["next"]
    listed = next(row for row in call("main-a", "status", route=converge)["ready"] if row["seat"] == "gap-hunter")
    assert "launch" not in listed
    hook = _coordination_event(root, main_host, "Stop", stop_hook_active=False)
    assert "joining" in str(hook) and "start the participant reserved for seat gap-hunter" not in str(hook)
    if required:
        call("main-a", "fallback", "gap-hunter", "launcher exited 1", route=converge,
             error="requires an external advisor")
        call("main-a", "join", ready["invitation"], participant="native-gap", error="requires an external advisor")
        return
    if main_host == "codex":
        call("main-a", "capacity", "--limit", "1")
        staged = call("main-a", "fallback", "gap-hunter", "launcher exited 1", route=converge)
        assert staged["status"] == "staged" and "invitation" not in staged
        call("main-a", "capacity", "--limit", "unknown")
    replacement = call("main-a", "fallback", "gap-hunter", "launcher exited 1", route=converge)
    call("advisor-a", "join", ready["invitation"], error="invitation is no longer valid")
    join_command = shlex.split(replacement["join_command"])
    assert join_command[1:] == ["--host", main_host, "cli", "coordination", "join", replacement["invitation"]]
    call("main-a", *join_command[-2:], participant="native-gap")
    gap = call("main-a", "poll", participant="native-gap")
    assert gap["work"]["phase"] == "gap-hunt"
    call("main-a", "cutoff", route=converge, error="is in phase gap-hunt")
    call("main-a", "act", "--input", "-", body=batch_body(gap, []), participant="native-gap", route=converge)
    status = call("main-a", "status", route=converge)
    assert status["gap_hunt_done"]
    assert status["advisor_gaps"] == {"gap-hunter": "launcher exited 1"}
    call("main-a", "cutoff", route=converge)
    assert call("main-a", "gate", route=converge)["ok"]
    call("main-a", "finish", route=converge)
    assert call("main-a", "gate", opened["slate"], "--dir", str(Path(opened["path"]).parent),
                route=converge)["ok"]
    reopened = call("main-a", "init", "--lenses", "example", "--angles", str(angles),
                    "--config", str(config), "--settlement", str(settlement), "--require-advisor", route=converge)
    assert reopened["task_config"] == str(config)
    reused = next(row for row in reopened["participants"] if row["seat"] == "gap-hunter")
    assert reused["status"] == "reserved"
    assert reused["mechanism"] == "advisor"
    assert reused["occupant"] is None


def test_init_refuses_unknown_advisor_launcher_placeholders(coordination):
    root, call, _ = coordination
    converge = ("converge", "converge")
    settlement = root.parent / "settlement.yaml"
    settlement.write_text(
        "converge_seats: {r2: advisor}\n"
        "advisor_roles:\n"
        "  roles: [refuter, gap-hunter]\n"
        "  brief: Review the assigned work.\n"
        "  startup: deferred\n"
        "  launcher: /bin/echo --group {group} --worker {worker} --invitation {invitation}\n"
    )
    call("main-a", "init")
    state_path = root / "main-a" / "store.json"
    before = state_path.read_bytes()
    error = call("main-a", "init", "--lenses", "correctness", "--settlement", str(settlement),
                 route=converge, error="unsupported placeholders")
    assert "{group}" in error and "{worker}" in error
    assert state_path.read_bytes() == before
    assert not (state_path.parent / "slates").exists()


@include_pi
def test_both_gate_forms_require_external_coverage(coordination):
    root, call, _ = coordination
    converge = ("converge", "converge")
    config = root.parent / "converge.yaml"
    config.write_text("steps: {gap_hunt: false}\nparallelism: {finder: 1, r1: 1, r2: 1, max_workers: 3}\n")
    settlement = root.parent / "settlement.yaml"
    settlement.write_text("converge_seats: {r2: advisor}\n")
    angles = root.parent / "angles.yaml"
    angles.write_text("- {id: sample, tag: find, tell: sample tell, asks: sample question}\n")
    call("main-a", "init")
    opened = call("main-a", "init", "--lenses", "example", "--angles", str(angles),
                  "--config", str(config), "--settlement", str(settlement), "--require-advisor", route=converge)
    finder = next(row for row in opened["participants"] if row["seat"] == "finder")
    call("main-a", "join", finder["invitation"], participant="finder")
    finding = call("main-a", "poll", participant="finder")
    action = next(row["input"] for row in assignment_actions(finding) if row["input"]["action"] == "find-run")
    action.update(tell="Read sample", searches="Read sources", positive_control="Read control", result="none")
    call("main-a", "act", "--input", "-", body=batch_body(finding, [action]), participant="finder", route=converge)
    call("main-a", "cutoff", route=converge)
    call("main-a", "gate", route=converge, error="requires an external advisor")
    call("main-a", "gate", opened["slate"], "--dir", str(Path(opened["path"]).parent),
         route=converge, error="requires an external advisor")


@include_pi
def test_coordinated_dispute_stops_after_one_reply(coordination):
    root, call, _ = coordination
    converge = ("converge", "converge")
    config = root.parent / "reply-config.yaml"
    config.write_text("steps: {cut: none, escalate: false, gap_hunt: false}\n"
                      "parallelism: {finder: 1, r1: 1, r2: 1, max_workers: 3}\n")
    angles = root.parent / "reply-angles.yaml"
    angles.write_text("- {id: sample, tag: find, tell: sample tell, asks: sample question}\n")
    call("main-a", "init")
    opened = call("main-a", "init", "--refuters", "1", "--lenses", "example",
                  "--angles", str(angles), "--config", str(config), route=converge)
    roster = {row["seat"]: row["invitation"] for row in opened["participants"] if "invitation" in row}
    for seat in ("finder", "r1"):
        call("main-a", "join", roster[seat], participant=seat)

    def work(seat):
        return call("main-a", "poll", participant=seat)

    def act(seat, assignment, *items):
        actions = []
        for action, fields in items:
            value = next(row["input"] for row in assignment_actions(assignment)
                         if row["input"]["action"] == action)
            actions.append({**value, **fields})
        return call("main-a", "act", "--input", "-", body=batch_body(assignment, actions),
                    participant=seat, route=converge)

    finding = work("finder")
    act("finder", finding,
        ("file", {"loc": "example.py:1", "claim": "The sample loses its value.", "trigger": "Read the sample",
                  "evidence": "The caller gets no result.", "tier": "traced"}),
        ("find-run", {"tell": "Read the sample", "searches": "Read the path",
                      "positive_control": "Read the control", "result": ["actions[0]"]}))

    attack = work("r1")
    checks = next(row["input"]["checks"] for row in assignment_actions(attack)
                  if row["input"]["action"] == "no-refutation")
    first, *remaining = checks
    evidence = {"tell": "Read the other path", "searches": "Read callers",
                "evidence": "The caller keeps its result.", "positive_control": "Read the control"}
    items = [("attack", {**first, **evidence})]
    if remaining:
        items.append(("no-refutation", {"checks": [{**check, **evidence} for check in remaining]}))
    act("r1", attack, *items)

    fresh = work("r1")
    act("r1", fresh, ("no-refutation", {"last": True, "checks": [{"angle": "independent caller", **evidence}]}))
    first_reply = work("finder")
    act("finder", first_reply, ("reply", {"evidence": "A separate caller loses the result."}))
    verdict = work("r1")
    act("r1", verdict, ("verdict", {"verdict": "reject-reply", "evidence": "The caller rejects this route."}))

    assert work("finder")["status"] == "idle"


def test_send_cannot_be_completed_and_complete_can_carry_a_reply(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    reservation = call("main-a", "reserve", "advisor", "advisor")
    assert len(reservation["invitation"].split("/")[-1]) == 8
    call("advisor-a", "join", reservation["invitation"])
    sent = call("main-a", "send", "advisor", "Context only")
    assert sent["message_id"] == "m1"
    state = root / "main-a" / "store.json"
    first = call("advisor-a", "poll")
    assert first["kind"] == "message"
    assert "assignment_id" not in first
    before = state.read_bytes()
    call("advisor-a", "complete", "m1", error="complete takes an assignment ID")
    assert state.read_bytes() == before
    assert call("advisor-a", "poll", "--ack", "m1")["status"] == "idle"

    requested = call.plan("advisor", "Review the draft")
    assert requested["assignment_id"] == "a1"
    work = call("advisor-a", "poll")
    assert work["message_id"] == "m2"
    call("advisor-a", "poll", "--ack", "a1", error="takes a message ID")
    assert call("advisor-a", "poll", "--ack", "m2")["assignment_id"] == "a1"
    call("advisor-a", "complete", "a1", "Review completed")
    result = call("main-a", "poll")
    assert (result["message_id"], result["assignment_id"], result["message"]) == ("m3", "a1", "Review completed")
    assert call("main-a", "poll", "--ack", "m3")["status"] == "idle"


@pytest.mark.real_gear
def test_advisor_stop_uses_poll_heartbeat_on_both_hosts(coordination, monkeypatch):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import coordination_poll, participant_evidence

    root, call, main_host = coordination
    other_host = "claude" if main_host == "codex" else "codex"
    call("main-a", "init")
    invitation = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    call("advisor-a", "join", invitation)
    advisor = store_api.Caller(root, "advisor-a", other_host, None)
    store = store_api.observe(advisor)
    state = root / "main-a" / "store.json"
    before = state.read_bytes(), state.stat().st_mtime_ns
    with (state.parent / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        assert _advisor_event(root, other_host, "advisor-a", "Stop")["decision"] == "block"
        # A single pulse can expire while the hook process starts.
        expired = time.time() - participant_evidence.POLL_TTL - 1
        with monkeypatch.context() as clock:
            clock.setattr(time, "time", lambda: expired)
            participant_evidence.start_poll(store, "expired")
        assert _advisor_event(root, other_host, "advisor-a", "Stop")["decision"] == "block"
        participant_evidence.end_poll(store, "expired")
        with coordination_poll.Pulse(advisor, 30, 5):
            assert _advisor_event(root, other_host, "advisor-a", "Stop") == {}
    assert (state.read_bytes(), state.stat().st_mtime_ns) == before


@pytest.mark.real_gear
@include_pi
def test_reused_advisor_gets_scope_from_each_slate(coordination):
    root, call, _ = coordination
    converge = ("converge", "converge")
    config = root.parent / "scope-config.yaml"
    config.write_text("steps: {cut: none, escalate: false, gap_hunt: true}\n"
                      "parallelism: {finder: 1, r1: 1, r2: 1, max_workers: 3}\n")
    settlement = root.parent / "scope-settlement.yaml"
    settlement.write_text("converge_seats: {r2: advisor}\n"
                          "advisor_roles:\n  roles: [gap-hunter]\n  brief: Act as r2.\n"
                          "  startup: deferred\n  launcher: start-advisor {invitation}\n")
    angles = root.parent / "scope-angles.yaml"
    angles.write_text("- {id: sample, tag: find, tell: sample tell, asks: sample question}\n")
    call("main-a", "init")

    for visit in (1, 2):
        artifact = root.parent / f"artifact-{visit}.md"
        brief = root.parent / f"brief-{visit}.md"
        artifact.write_text(f"Review sample {visit}.")
        brief.write_text(f"stage: code\nlimits: [Check only sample {visit}.]\n")
        before = (root / "main-a" / "store.json").read_bytes()
        call("main-a", "init", "--lenses", "example", "--artifact", str(root.parent),
             "--advisor-brief", str(brief), route=converge, error="artifact file does not exist")
        assert (root / "main-a" / "store.json").read_bytes() == before
        opened = call("main-a", "init", "--lenses", "example", "--angles", str(angles),
                      "--config", str(config), "--settlement", str(settlement), "--require-advisor",
                      "--artifact", str(artifact), "--advisor-brief", str(brief), route=converge)
        assert len(opened["slate"].removeprefix("review-")) == 8
        roster = {row["seat"]: row for row in opened["participants"]}
        call("main-a", "join", roster["finder"]["invitation"], participant="finder")
        if visit != 1:
            assert roster["gap-hunter"]["status"] == "joined"

        finding = call("main-a", "poll", participant="finder")
        action = next(row["input"] for row in assignment_actions(finding)
                      if row["input"]["action"] == "find-run")
        action.update(tell="Read sample", searches="Read sources", positive_control="Read control", result="none")
        call("main-a", "act", "--input", "-", body=batch_body(finding, [action]), participant="finder",
             route=converge)
        next_step = call("main-a", "poll")
        if visit == 1:
            assert next_step["kind"] == "launch"
            joined = call("advisor-a", "join", next_step["next"].split()[-1])
            assert str(artifact.resolve()) in joined["prompt"]
            assert str(brief.resolve()) not in joined["prompt"]
        else:
            assert next_step["status"] == "blocked", next_step
            assert any(row["seat"] == "gap-hunter" and row["activeness"] == "inactive"
                       for row in next_step["blocked"])

        gap = call("advisor-a", "poll")
        assert gap["work"]["phase"] == "gap-hunt"
        if visit != 1:
            assert str(artifact.resolve()) in gap["work"]["role_brief"]
        assert str(brief.resolve()) not in json.dumps(gap)
        call("advisor-a", "act", "--input", "-", body=batch_body(gap, []), route=converge)
        result = call("main-a", "poll")
        assert result["work"]["phase"] == "cutoff"
        call("main-a", "act", "--input", "-", body=batch_body(result, [assignment_actions(result)[0]["input"]]),
             route=converge)
        assert call("main-a", "gate", route=converge)["ok"]
        call("main-a", "finish", route=converge)
        started = time.monotonic()
        finished = call("main-a", "poll", "--wait", "30", in_process_wait=True)
        assert time.monotonic() - started < 15
        assert finished["status"] == "idle", finished
        assert " init " not in finished["next"] and "poll --wait" not in finished["next"]
        assert "unknown" not in finished and "blocked" not in finished
        question = call("main-a", "send", "gap-hunter", "Check the last result")
        assert call("advisor-a", "poll")["message_id"] == question["message_id"]
        call("advisor-a", "poll", "--ack", question["message_id"])
        started = time.monotonic()
        pending = call("main-a", "poll", "--wait", "0.1", in_process_wait=True)
        assert pending["status"] == "idle" and time.monotonic() - started >= 0.09
        reply = call("advisor-a", "send", "main", "Checked")
        assert call("main-a", "poll")["message_id"] == reply["message_id"]
        assert call("main-a", "poll", "--ack", reply["message_id"])["status"] == "idle"


@include_pi
@pytest.mark.parametrize("tool_state", ["completed", "outstanding"])
def test_main_waits_during_a_quiet_native_turn(coordination, monkeypatch, tool_state):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import participant_evidence

    root, call, host = coordination
    now = time.time()
    elapsed = 0.0
    monkeypatch.setattr(time, "time", lambda: now)
    call("main-a", "init")
    invitation = call("main-a", "reserve", "finder", "native_subagent")["invitation"]
    call("main-a", "join", invitation, participant="native-finder")
    call.plan("finder", "Review the draft")
    store = store_api.observe(store_api.Caller(root, "main-a", host, None))
    assert store is not None
    participant_evidence.record_hook_event(store, host, {
        "session_id": "main-a", "agent_id": "native-finder", "hook_event_name": "SubagentStart"})
    participant_evidence.record_hook_event(store, host, {
        "session_id": "main-a", "agent_id": "native-finder", "tool_name": "Read", "tool_use_id": "read",
        "hook_event_name": "PostToolUse" if tool_state == "completed" else "PreToolUse"})
    now += 600
    monkeypatch.setattr(time, "monotonic", lambda: elapsed)

    def advance(seconds):
        nonlocal now, elapsed
        now += seconds
        elapsed += seconds

    monkeypatch.setattr(time, "sleep", advance)
    report = call("main-a", "poll", "--wait", "1", in_process_wait=True)
    assert report["status"] == "idle", report
    assert report["participants"]["finder"]["activeness"] == "active"
    assert elapsed == 1.0
    now += 300
    report = call("main-a", "poll")
    assert report["status"] == "native-status-refresh", report
    assert report["tool"] == participant_evidence.STATUS_TOOL[host]
    assert report["unknown"][0]["identity"]["participant"] == "native-finder"
    assert call("main-a", "poll", participant="native-finder")["kind"] == "assignment"
    assert call("main-a", "poll")["status"] == "idle"


@include_pi
@pytest.mark.parametrize("outcome", ["running", "killed", "omitted", "failed"])
def test_native_refresh_preserves_safe_recovery_through_cli(coordination, monkeypatch, outcome):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import native_activity, participant_evidence

    root, call, host = coordination
    now = time.time() - 901
    monkeypatch.setattr(time, "time", lambda: now)
    call("main-a", "init")
    invitation = call("main-a", "reserve", "finder", "native_subagent")["invitation"]
    if host == "codex":
        parent = store_api.observe(store_api.Caller(root, "main-a", host, None))
        native_activity.collect(parent, host, {
            "session_id": "main-a", "hook_event_name": "PostToolUse", "tool_name": "collaboration.spawn_agent",
            "tool_input": {"message": f"Run gear --host codex cli coordination join {invitation}"},
            "tool_response": {"task_name": "/root/search"}}, time.monotonic() + 3)
    call("main-a", "join", invitation, participant="native-finder")
    assignment = call.plan("finder", "Review the draft")
    store = store_api.observe(store_api.Caller(root, "main-a", host, None))
    assert store is not None
    participant_evidence.record_hook_event(store, host, {
        "session_id": "main-a", "agent_id": "native-finder", "hook_event_name": "PreToolUse",
        "tool_use_id": "long-tool", "tool_name": "Read"})
    now += 900
    report = call("main-a", "poll")
    assert report["status"] == "native-status-refresh"
    event = {"session_id": "main-a", "tool_name": report["tool"], "tool_use_id": "refresh",
             "hook_event_name": "PreToolUse"}
    native_activity.collect(store, host, event, time.monotonic() + 3)
    now += 1
    row = {"id": "other" if outcome == "omitted" else "native-finder", "status": outcome}
    if outcome == "omitted":
        row["status"] = "running"
    response = ({"sections": [{"kind": "subagents", "rows": [row]}]} if host == "claude" else
                {"workers": [row]} if host == "pi" else
                {"agents": [{"agent_name": "/root/other" if outcome == "omitted" else "/root/search",
                             "agent_status": "not_found" if outcome == "killed" else row["status"]}]})
    event.update(hook_event_name="PostToolUseFailure" if outcome == "failed" else "PostToolUse",
                 tool_response=response, error="status unavailable" if outcome == "failed" else "")
    native_activity.collect(store, host, event, time.monotonic() + 3)
    now += 600 if outcome == "running" else 0
    report = call("main-a", "poll")
    assert report["status"] == {"running": "idle", "killed": "blocked"}.get(outcome, "unknown"), report
    index = root / "main-a" / "store.json"
    before = index.read_bytes()
    if outcome != "killed":
        refusal = call("main-a", "replace", "finder", error="seat is live" if outcome == "running" else "seat status is unknown")
        if outcome == "omitted":
            assert "release finder" in refusal and "reserve finder" in refusal
        assert index.read_bytes() == before
        return
    assert "native-finder" in report["blocked"][0]["recovery"]
    if host == "codex":
        text = call("main-a", "poll", prose=True)
        assert "native-finder" in text and "coordination replace finder" in text
        assert report["blocked"][0]["wake"] in text
        assert_poll_text(text, host)
    now += 1
    participant_evidence.record_hook_event(store, host, {
        "session_id": "main-a", "agent_id": "native-finder", "hook_event_name": "PostToolUse",
        "tool_use_id": "long-tool", "tool_name": "Read"})
    participant_evidence.begin_status_refresh(store, "unmatched")
    participant_evidence.finish_status_refresh(store, "unmatched", {}, "status unavailable")
    assert call("main-a", "poll")["status"] == "blocked"
    replacement = call("main-a", "replace", "finder")
    assert call("main-a", "poll", participant="native-finder")["status"] == "stopped"
    call("main-a", "join", replacement["invitation"], participant="replacement-finder")
    retained = call("main-a", "poll", participant="replacement-finder")
    assert retained["assignment_id"] == assignment["assignment_id"]


@pytest.mark.parametrize("owners", [1, 2], ids=["one-owner", "two-owners"])
def test_main_poll_reports_unknown_native_owner_with_open_work(coordination, owners):
    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "finder-1", "finder")["invitation"]
    call("main-a", "join", invitation, participant="native-agent-a")
    assert call("main-a", "poll")["status"] == "idle"
    assignment = call.plan("finder-1", "Find relevant claims")
    if owners == 2:
        second = call("main-a", "reserve", "finder-2", "finder")["invitation"]
        call("main-a", "join", second, participant="native-agent-b")
        call.plan("finder-2", "Work for finder-2")
    result = call("main-a", "poll")
    assert result["status"] == "native-status-refresh", result
    assert result["root_id"] == "main-a"
    assert result["tool"] == {"claude": "ListAgents", "codex": "collaboration.list_agents"}[host]
    by_seat = {row["seat"]: row for row in result["unknown"]}
    assert len(by_seat) == owners
    owner = by_seat["finder-1"]
    assert owner["seat"] == "finder-1"
    assert owner["identity"] == {"host": host, "shared_host_id": "main-a", "participant": "native-agent-a"}
    assert any(assignment["assignment_id"] in subject for subject in owner["subjects"])
    if owners == 2:
        assert any("Work for finder-2" in subject for subject in by_seat["finder-2"]["subjects"])
        _finish_native_refresh(root, host, {"native-agent-a": "running", "native-agent-b": "running"})
        refreshed = call("main-a", "poll")
        assert refreshed["status"] == "idle", refreshed
        assert "unknown" not in refreshed and "blocked" not in refreshed
        return
    _finish_native_refresh(root, host, {}, "native status result did not identify participants")
    result = call("main-a", "poll")
    assert result["status"] == "unknown", result
    [owner] = result["unknown"]
    assert owner["diagnostic"]
    assert "blocked" not in result
    lines = call("main-a", "poll", prose=True).splitlines()
    assert any(line.startswith("unknown: finder-1 pending:") for line in lines)
    assert_poll_text("\n".join(lines), host)
    item = call("main-a", "poll", participant="native-agent-a")
    call("main-a", "complete", item["assignment_id"], participant="native-agent-a")
    done = call("main-a", "poll")
    refreshed = call("main-a", "poll", "--ack", done["message_id"])
    assert refreshed["status"] == "idle", refreshed
    assert "unknown" not in refreshed and "blocked" not in refreshed


@pytest.mark.parametrize("fresh", [True, False])
def test_main_poll_blocks_live_but_inactive_advisor_work(coordination, monkeypatch, fresh):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import participant_evidence

    root, call, main_host = coordination
    other_host = "claude" if main_host == "codex" else "codex"
    advisor = store_api.Caller(root, "advisor-a", other_host, None)
    call("main-a", "init")
    invitation = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    joined_at = time.time() if fresh else time.time() - store_api.HEARTBEAT_TTL - 1
    with monkeypatch.context() as clock:
        clock.setattr(store_api.time, "time", lambda: joined_at)
        store_api.join(advisor, invitation, store_api.DEFAULT_TIMEOUT)
        joined = store_api.observe(advisor)
        participant_evidence.write_heartbeat(joined)
    assignment = call.plan("advisor", "Review the draft")
    path = root / "main-a" / "store.json"
    before = _workflow_state(path)
    result = call("main-a", "poll")
    assert result["status"] == "blocked", result
    [owner] = result["blocked"]
    assert owner["seat"] == "advisor"
    assert owner["identity"] == advisor.identity()
    assert owner["liveness"] == ("live" if fresh else "not-live")
    assert owner["activeness"] == "inactive"
    assert any(assignment["assignment_id"] in subject for subject in owner["subjects"])
    assert _workflow_state(path) == before
    main = store_api.Caller(root, "main-a", main_host, None)
    main_store = store_api.observe(main)
    assert main_store is not None
    participant_evidence.start_poll(main_store, "main-stop-inactive-owner")
    stopped = _coordination_event(root, main_host, "Stop", stop_hook_active=False)
    assert stopped["decision"] == "block"
    assert "advisor" in stopped["reason"]
    participant_evidence.end_poll(main_store, "main-stop-inactive-owner")


def test_init_with_a_slate_id_refuses_flags_that_need_a_coordination_store(coordination, tmp_path):
    root, call, _ = coordination
    converge = ("converge", "converge")
    call("main-a", "init")
    record = root / "main-a" / "store.json"
    before = record.read_bytes()
    notes = tmp_path / "notes.md"
    notes.write_text("notes\n")
    slates = tmp_path / "slates"
    base = ("init", "standalone-1", "--as", "main", "--dir", str(slates))
    for flags in (("--require-advisor",), ("--artifact", str(notes)),
                  ("--advisor-brief", str(notes)), ("--artifact", str(notes), "--advisor-brief", str(notes))):
        detail = call("main-a", *base, *flags, route=converge,
                      error="a slate ID opens a standalone slate, which has no coordination store")
        assert "omit the slate ID, --dir and --as, after " in detail
        assert "cli coordination init" in detail
        assert record.read_bytes() == before
        assert not slates.exists()


@pytest.mark.real_gear
def test_poll_heartbeat_continues_during_provider_work(coordination, monkeypatch):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import coordination_cli, participant_evidence

    root, call, main_host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "r2", "advisor")["invitation"]
    call("advisor-a", "join", invitation)
    caller = store_api.Caller(root, "main-a", main_host, None)
    with store_api.transaction(caller) as store:
        store_api.activate(store, "claims", "example", "plan")
    started, release = Event(), Event()
    real_run = subprocess.run

    def pause_provider(argv, *args, **kwargs):
        if tuple(argv[-2:]) == ("example", "plan"):
            started.set()
            assert release.wait(10)
            request = json.loads(kwargs["input"])
            output = '{"ready": [], "dependencies": []}' if request.get("discover") else "null"
            return subprocess.CompletedProcess(argv, 0, stdout=output, stderr="")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", pause_provider)
    args = coordination_cli._parser().parse_args(["poll", "--wait", "300"])
    samples = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(coordination_cli.poll, caller, args.ack, args.wait, args.timeout)
        try:
            assert started.wait(5)
            until = time.monotonic() + 8
            while time.monotonic() < until:
                store = store_api.observe(caller)
                assert store is not None
                timestamp = participant_evidence.read_all(store)["participants"]["main"]["poll_at"]
                if timestamp and (not samples or samples[-1] != timestamp):
                    samples.append(timestamp)
                release.wait(0.05)
            sent = call("advisor-a", "send", "main", "Provider finished", "--timeout", "0")
        finally:
            release.set()
        result = pending.result(timeout=10)
    assert result["message_id"] == sent["message_id"]
    assert len(samples) >= 3, f"poll-only refreshes during provider work: {samples}"
    assert max(later - earlier for earlier, later in pairwise(samples)) < 1.5


@pytest.mark.real_gear
def test_root_heartbeat_runs_without_poll_and_reports_restart(coordination):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import participant_evidence

    root, call, main_host = coordination
    initialized = call("main-a", "init")
    assert "heartbeat --wait 6180" in initialized["next"]
    invite = call("main-a", "reserve", "advisor", "advisor")["invitation"]
    joined = call("advisor-a", "join", invite)
    assert "heartbeat --wait 6180" in joined["next"]
    main = store_api.Caller(root, "main-a", main_host, None)
    store = store_api.observe(main)
    assert store is not None
    index = (root / "main-a" / "store.json").read_bytes()
    samples = []

    with ThreadPoolExecutor(max_workers=1) as pool:
        heartbeat = pool.submit(call, "main-a", "heartbeat", "--wait", "6.1")
        deadline = time.monotonic() + 10
        while not heartbeat.done() and time.monotonic() < deadline:
            status = participant_evidence.read_all(store)["participants"]["main"]
            value = status["heartbeat_at"]
            if value is not None and (not samples or value != samples[-1]):
                samples.append(value)
            time.sleep(0.05)
        result = heartbeat.result(timeout=8)

    assert result["status"] == "restarting"
    assert "heartbeat --wait 6180" in result["next"]
    assert len(samples) >= 2
    assert (root / "main-a" / "store.json").read_bytes() == index
    status = participant_evidence.read_all(store)["participants"]["main"]
    assert status["liveness"] == "live"
    assert status["activeness"] == "inactive"
    restart = call("main-a", "heartbeat", "--restart")
    assert restart["status"] == "restarting"
    status = participant_evidence.read_all(store)["participants"]["main"]
    assert status["restart_at"] is not None
    assert status["liveness"] == "live"


@include_pi
def test_native_participant_waits_only_between_tasks(coordination):
    _, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "finder", "finder")["invitation"]
    joined = call("main-a", "join", invitation, participant="native-finder")
    assert "poll --wait" not in joined["next"]
    idle = call("main-a", "poll", participant="native-finder")
    assert ("poll --wait" in idle["next"] and "write_stdin" in idle["next"]) == (host == "codex")
    call("main-a", "send", "finder", "Context for the review")

    message = call("main-a", "poll", participant="native-finder")

    assert message["kind"] == "message"
    assert "poll --ack" in message["next"]
    assert "--wait" not in message["next"]


def test_coordinated_snapshot_init_publishes_its_workflow(coordination, tmp_path):
    root, call, _host = coordination
    project = tmp_path / "snapshot-project"
    subprocess.run(["git", "init", "--quiet", str(project)], check=True, capture_output=True)
    (project / "README.md").write_text("Snapshot project\n")
    call("main-a", "init")
    initialized = call("main-a", "init", "--lenses", "correctness", "--snapshot", "--pass", "1",
                       "--project-root", str(project), route=("converge", "converge"))
    state = json.loads((root / "main-a" / "store.json").read_text())
    assert state["active_slate"] == initialized["slate"]
    pinned = subprocess.run(["git", "-C", str(project), "rev-parse",
                             f"refs/converge/{initialized['slate']}"],
                            check=True, capture_output=True, text=True).stdout.strip()
    assert pinned == initialized["snapshot"]


def test_active_owner_does_not_block_main_with_open_work(coordination):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import coordination_poll, participant_evidence

    root, call, main_host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "r2", "advisor")["invitation"]
    call.plan("r2", "Review the normal path")
    call("advisor-a", "join", invitation)
    advisor = store_api.Caller(root, "advisor-a", "codex" if main_host == "claude" else "claude", None)
    store = store_api.observe(advisor)
    participant_evidence.write_heartbeat(store)
    main = store_api.Caller(root, "main-a", main_host, None)
    with coordination_poll.Pulse(advisor, 300, 5):
        result = call("main-a", "poll")
        assert result["status"] == "idle", result
        assert not result.get("blocked"), result
        with coordination_poll.Pulse(main, 300, 5):
            assert _coordination_event(root, main_host, "Stop", stop_hook_active=False) == {}


def test_main_reports_every_unassigned_ready_owner(coordination, tmp_path):
    root, call, _ = coordination
    call("main-a", "init")
    config = tmp_path / "seats.yaml"
    config.write_text("parallelism: {finder: 2, r1: 1, r2: 1, max_workers: 4}\n")
    angles = tmp_path / "find.yaml"
    angles.write_text("- {id: first, tag: find, tell: first, asks: first}\n"
                      "- {id: second, tag: find, tell: second, asks: second}\n")
    call("main-a", "init", "--refuters", "1", "--lenses", "correctness", "--config", str(config),
         "--angles", str(angles),
         route=("converge", "converge"))
    result = call("main-a", "poll")
    assert result["status"] == "blocked", result
    assert {row["seat"] for row in result["blocked"]} == {"finder", "finder-2"}
    assert all(row["subjects"] for row in result["blocked"])
    assert all("wake" not in row for row in result["blocked"])
    state = json.loads((root / "main-a" / "store.json").read_text())
    assert state["records"]["assignments"] == {}


def _coordination_event(root, host, event, **fields):
    env = dict(os.environ, BOOTGEAR_COORDINATION_DIR=str(root))
    for name in ("BOOTGEAR_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID", "PI_SESSION_ID",
                 "BOOTGEAR_COORDINATION_PARTICIPANT", "BOOTGEAR_COORDINATION_ROOT_SESSION_ID"):
        env.pop(name, None)
    env[{"codex": "CODEX_SESSION_ID", "pi": "PI_SESSION_ID", "claude": "CLAUDE_CODE_SESSION_ID"}[host]] = "main-a"
    payload = {"session_id": "main-a", "hook_event_name": event, **fields}
    result = subprocess.run([str(GEAR), "--root", str(REPO), "--host", host, "cli", "coordination-hook"],
                            env=env, input=json.dumps(payload), text=True, capture_output=True,
                            timeout=8, check=True)
    return json.loads(result.stdout or "{}")


@pytest.mark.real_gear
def test_main_stop_reports_missing_poll_and_blocked_owner_without_store_lock(coordination):
    root, call, host = coordination
    call("main-a", "init")
    call("main-a", "reserve", "finder", "finder")
    call.plan("finder", "Check the caller")
    state = root / "main-a" / "store.json"
    before = state.read_bytes(), state.stat().st_mtime_ns
    with (state.parent / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        result = _coordination_event(root, host, "Stop", stop_hook_active=False)
    assert result["decision"] == "block"
    assert_poll_text(result["reason"], host)
    assert "finder" in result["reason"]
    assert (state.read_bytes(), state.stat().st_mtime_ns) == before


def test_acknowledged_main_assignment_blocks_stop_until_completion(coordination):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import participant_evidence

    root, call, host = coordination
    call("main-a", "init")
    assignment = call.plan("main", "Finish the main review step")
    delivered = call("main-a", "poll")
    assert delivered["assignment_id"] == assignment["assignment_id"]
    repeated = call("main-a", "poll", "--ack", delivered["message_id"])
    assert repeated["assignment_id"] == assignment["assignment_id"]

    main = store_api.Caller(root, "main-a", host, None)
    store = store_api.observe(main)
    assert store is not None
    participant_evidence.start_poll(store, "main-stop-guard")
    blocked = _coordination_event(root, host, "Stop", stop_hook_active=False)
    assert blocked["decision"] == "block"
    assert assignment["assignment_id"] in blocked["reason"]
    participant_evidence.end_poll(store, "main-stop-guard")

    call("main-a", "complete", assignment["assignment_id"], "Done")
    result = call("main-a", "poll")
    assert result["kind"] == "result"
    assert call("main-a", "poll", "--ack", result["message_id"])["status"] == "idle"
    assert _coordination_event(root, host, "Stop", stop_hook_active=False) == {}


def test_main_stop_stays_blocked_when_owner_status_stays_unknown(coordination):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import participant_evidence

    root, call, host = coordination
    call("main-a", "init")
    native_invite = call("main-a", "reserve", "finder", "finder")["invitation"]
    call("main-a", "join", native_invite, participant="native-finder")
    call.plan("finder", "Review the caller")
    refresh = call("main-a", "poll")
    assert refresh["status"] == "native-status-refresh"
    _finish_native_refresh(root, host, {}, "native status did not identify the participant")

    main = store_api.Caller(root, "main-a", host, None)
    store = store_api.observe(main)
    assert store is not None
    participant_evidence.start_poll(store, "main-stop-unknown")
    blocked = _coordination_event(root, host, "Stop", stop_hook_active=False)
    assert blocked["decision"] == "block"
    assert "unknown: finder" in blocked["reason"]


def test_inactive_main_and_idle_native_stop_are_permitted(coordination):
    root, call, host = coordination
    call("main-a", "init")
    assert _coordination_event(root, host, "Stop", stop_hook_active=False) == {}
    invitation = call("main-a", "reserve", "finder", "finder")["invitation"]
    call("main-a", "join", invitation, participant="native-a")
    assert _coordination_event(root, host, "Stop", agent_id="native-a", stop_hook_active=False) == {}


@pytest.mark.parametrize("coordination", [("pi", "claude")], indirect=True)
def test_pi_managed_poll_allows_foreground_delivery_and_ack(coordination, monkeypatch):
    from bootgear_cli import coordination as store_api
    from bootgear_cli import coordination_poll, participant_evidence

    root, call, host = coordination
    monkeypatch.setenv("BOOTGEAR_PI_MANAGED", "1")
    assert "Pi runs" in call("main-a", "init")["next"]
    invitation = call("main-a", "reserve", "finder", "native_subagent")["invitation"]
    call("main-a", "join", invitation, participant="finder")
    caller = store_api.Caller(root, "main-a", host, None)
    with coordination_poll.Pulse(caller, 300, 5):
        sent = call("main-a", "send", "main", "ready", participant="finder")
        question = call("main-a", "send", "main", "question", participant="finder")
        message = call("main-a", "poll")
        assert message["message_id"] == sent["message_id"] + "," + question["message_id"]
        assert call("main-a", "poll", "--ack", message["message_id"])["status"] == "idle"
        assert participant_evidence.poll_valid(store_api.observe(caller))[0]


@pytest.mark.parametrize("coordination", [("pi", "claude")], indirect=True)
def test_pi_main_hook_reports_pending_work_without_repeated_reminders(coordination, monkeypatch):
    root, call, _ = coordination
    monkeypatch.setenv("BOOTGEAR_PI_MANAGED", "1")
    call("main-a", "init")
    invitation = call("main-a", "reserve", "finder", "native_subagent")["invitation"]
    call("main-a", "join", invitation, participant="finder")
    sent = call("main-a", "send", "main", "ready", participant="finder")

    def event():
        return call("main-a", route=("cli", "coordination-hook"),
                    body=json.dumps({"session_id": "main-a", "hook_event_name": "PostToolUse",
                                     "tool_name": "read", "tool_use_id": "read-1"}))

    index = root / "main-a" / "store.json"
    before = index.read_bytes()
    assert event() == {"kind": "observe", "coordination": {
        "heartbeat": True, "poll": True, "unread": [sent["message_id"]]}}
    assert index.read_bytes() == before
    call("main-a", "poll", "--ack", sent["message_id"])
    assert event()["coordination"] == {"heartbeat": True, "poll": False, "unread": []}


@include_pi
@pytest.mark.parametrize("reply", [None, "Decision needs approval"])
def test_done_wakes_main_after_result(coordination, reply):
    root, call, host = coordination
    route = ("converge", "converge")
    call("main-a", "init")
    call("main-a", "init", "--refuters", "1", "--no-gap-hunt", "--lenses", "example", route=route)
    first = call("main-a", "poll")
    action = batch_body(first, [assignment_actions(first)[0]["input"]], **({"reply": reply} if reply else {}))
    call("main-a", "act", "--input", "-", route=route, body=action)
    if reply:
        result = call("main-a", "poll")
        assert result["kind"] == "result" and result["message"] == reply
        call("main-a", "poll", "--ack", result["message_id"])
    done = call("main-a", "poll", "--wait", "1")
    assert done["status"] == "done"
    assert "converged" in done["next"] and "--wait" not in done["next"]
    assert call("main-a", "poll")["status"] == "done"
    assert call("main-a", "poll", prose=True).count("next:") == 1
    hook = _coordination_event(root, host, "Stop")
    assert "Required main poll" not in str(hook)
    call("main-a", "finish", route=route)
    assert call("main-a", "poll")["status"] == "idle"
