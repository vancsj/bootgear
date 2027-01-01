"""Native Codex waits through the bound public command."""

from types import SimpleNamespace

import pytest

from .test_coordination import coordination

__all__ = ["coordination"]
pytestmark = pytest.mark.parametrize("coordination", [("codex", "claude")], indirect=True)


def worker(call, seat="worker"):
    invitation = call("main-a", "reserve", seat, "reader")["invitation"]
    call("main-a", "join", invitation, participant=seat)
    return lambda *args, **kwargs: call("main-a", *args, participant=seat, in_process_wait=True, **kwargs)


def test_native_poll_delivers_messages_and_stops_on_release(coordination, monkeypatch):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli

    _, call, _ = coordination
    call("main-a", "init")
    native = worker(call)
    duration = str(api.CODEX_WAIT // 60 * 60)
    assert "poll --wait " + duration in native("poll", prose=True)
    ticks = []

    def tick(seconds):
        ticks.append(seconds)
        if len(ticks) == 1:
            call("main-a", "send", "worker", "first")
            call("main-a", "send", "worker", "second")
        else:
            call("main-a", "release", "worker")

    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: sum(ticks), sleep=tick))
    messages = native("poll", "--wait", duration)
    assert ticks == [0.25]
    assert messages["message_id"] == "m1,m2" and "--ack m1,m2" in messages["next"]
    call("main-a", "send", "worker", "late")
    late = native("poll", "--ack", messages["message_id"])
    assert late["message"] == "late"
    assert "write_stdin" in native("poll", "--ack", late["message_id"])["next"]
    assert native("poll", "--wait", duration)["status"] == "stopped"
    assert ticks == [0.25, 0.25]


def test_only_full_empty_waits_count_and_delivery_resets_them(coordination, monkeypatch):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli

    _, call, _ = coordination
    call("main-a", "init")
    native = worker(call)
    monkeypatch.setattr(api, "CODEX_WAIT", 60)
    clock = SimpleNamespace(now=0)

    def tick(seconds):
        clock.now += 60 if long else seconds

    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=tick))
    for index in range(11):
        long = False
        assert "write_stdin" in native("poll", "--wait", "0.1")["next"]
        long = True
        step = native("poll", "--wait", "60")["next"]
        assert ("write_stdin" in step) == (index < 10)
    assert "write_stdin" not in native("poll")["next"]
    call("main-a", "send", "worker", "new input")
    item = native("poll")
    assert "write_stdin" in native("poll", "--ack", item["message_id"])["next"]


@pytest.mark.parametrize("pressure", ["yield", "limit", "delivery", "release"])
def test_pressure_targets_only_the_current_idle_poll(coordination, monkeypatch, pressure):
    from bootgear_cli import coordination_cli

    _, call, _ = coordination
    call("main-a", "init")
    native = worker(call)
    assert "seat" not in call("main-a", "capacity", "--yield")
    ticks = []

    def tick(seconds):
        ticks.append(seconds)
        assert len(ticks) == 1
        if pressure == "limit":
            call("main-a", "capacity", "--limit", "1")
        else:
            signal = call("main-a", "capacity", "--yield")
            assert signal["seat"] == "worker"
            if pressure == "delivery":
                call("main-a", "send", "worker", "urgent")
            elif pressure == "release":
                call("main-a", "release", "worker")

    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: sum(ticks), sleep=tick))
    result = native("poll", "--wait", "30")
    assert ticks == [0.25]
    if pressure == "release":
        assert result["status"] == "stopped"
        return
    if pressure == "delivery":
        assert result["message"] == "urgent"
        assert "write_stdin" in native("poll", "--ack", result["message_id"])["next"]
    else:
        assert result["status"] == "idle" and "write_stdin" not in result["next"]
    call("main-a", "capacity", "--limit", "unknown")
    assert "seat" not in call("main-a", "capacity", "--yield")
    assert "write_stdin" in native("poll")["next"]


def test_capacity_authority_and_refusals_preserve_store(coordination):
    from .gear_test_support import GEAR
    from .test_coordination import _coordination_event

    root, call, _ = coordination
    call("main-a", "init")
    worker(call)
    path = root / "main-a" / "store.json"
    before = path.read_bytes()
    for args in [("--limit", "-1"), ("--limit", "many"), ("--yield", "--limit", "1"), ()]:
        call("main-a", "capacity", *args, error=True)
    call("main-a", "capacity", "--yield", participant="worker", error=True)
    assert path.read_bytes() == before
    event = _coordination_event(root, "codex", "PreToolUse", agent_id="worker", tool_name="Bash",
                                tool_input={"command": f"{GEAR} --host codex cli coordination capacity --yield"})
    assert event["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_reduced_capacity_allows_issued_seats_to_join_one_at_a_time(coordination):
    from .test_coordination import _coordination_event
    from .test_coordination_act import Slate

    review = Slate(coordination, join=())
    call = review.call
    call("main-a", "capacity", "--limit", "1")
    invites = [review.seats[seat]["invitation"] for seat in ("finder", "r1")]
    call("main-a", "join", invites[0], participant="first")
    call("main-a", "join", invites[1], participant="second", error="capacity")
    _coordination_event(review.root, review.host, "SubagentStop", agent_id="first")
    assert call("main-a", "join", invites[1], participant="second")["status"] == "joined"


def test_printed_poll_cell_drains_output_and_fails_on_missing_or_bad_status(coordination):
    import json
    import subprocess

    _, call, _ = coordination
    call("main-a", "init")
    poll = worker(call)("poll")["next"]
    code = poll.split("```js\n")[1].split("```")[0]
    harness = """
        const run = async (chunks) => {
            let calls = 0;
            const output = [];
            const text = value => output.push(value);
            const tools = {exec_command() { calls++; return chunks.shift() },
                           write_stdin() { return chunks.shift() }};
            CODE
            if (calls !== 1 || chunks.length) throw Error("process was not drained");
            console.log(JSON.stringify(output));
        };
        await run([{output:"",exit_code:2}]);
        await run([{output:"A",session_id:1},{output:"B",session_id:1},{output:"C",exit_code:3}]);
        await run([{output:""}]);
        await run([{output:"A",session_id:1},{output:"B",exit_code:0}]);
    """
    result = subprocess.run(["node", "--input-type=module"], input=harness.replace("CODE", code),
                            capture_output=True, text=True, check=True)
    assert [json.loads(line) for line in result.stdout.splitlines()] == [
        ["", {"exit_code": 2, "failed": True}], ["ABC", {"exit_code": 3, "failed": True}],
        ["", {"exit_code": None, "failed": True}], ["AB", {"exit_code": 0, "failed": False}]]


def test_lost_lease_never_counts_a_timeout_or_ends_a_replacement_poll(coordination, monkeypatch):
    from bootgear_cli import clikit, coordination_cli, participant_evidence
    from bootgear_cli import coordination as api

    root, call, host = coordination
    call("main-a", "init")
    worker(call)
    caller = api.Caller(root, "main-a", host, "worker")
    store = api.observe(caller)
    assert store is not None
    identity, generation = participant_evidence._binding(store)

    def change_lease(*_args):
        participant_evidence._update(store.path, identity, generation,
                                     lambda value, now: value.update(poll_token="other", poll_at=now))
        return {"status": "idle"}

    clock = iter([0, 0, api.CODEX_WAIT])
    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(api, "poll", change_lease)
    with pytest.raises(clikit.Refusal):
        coordination_cli.poll(caller, None, api.CODEX_WAIT, 5)
    _, evidence = participant_evidence._load_status(store.path, identity, generation, 0)
    assert evidence and evidence["poll_token"] == "other" and not evidence.get("empty_waits")


def test_idle_refuter_receives_planned_work_during_its_wait(coordination, monkeypatch):
    from bootgear_cli import coordination_cli

    from .test_coordination_act import FILE, RUN, Slate, pick

    review = Slate(coordination, join=("finder", "r1"), max_workers=8)
    found = review.poll("finder")
    assert "write_stdin" in review.poll("r1")["next"]
    ticks = []

    def tick(seconds):
        ticks.append(seconds)
        assert len(ticks) == 1
        result = review.act("finder", found, {**pick(found, "file"), **FILE},
                            {**pick(found, "find-run"), **RUN, "result": ["actions[0]"]})
        assert result["next_work"]["status"] == "idle" and "write_stdin" in result["next"]

    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: sum(ticks), sleep=tick))
    result = review.call("main-a", "poll", "--wait", "60", participant="r1", in_process_wait=True)
    assert result["work"]["phase"] == "attack" and "act --input" in result["next"]
    assert ticks == [0.25]


def test_capacity_retry_after_work_and_replacement_lock_order(coordination, monkeypatch):
    from contextlib import contextmanager

    from bootgear_cli import coordination_cli, coordination_store, participant_evidence

    from .test_coordination import _coordination_event

    root, call, host = coordination
    call("main-a", "init")
    native = worker(call)
    call("main-a", "send", "worker", "busy")
    work = native("poll")
    assert call("main-a", "capacity", "--yield")["status"] == "no-idle-poll"
    assert "write_stdin" in native("poll", "--ack", work["message_id"])["next"]
    observed = []
    lock = participant_evidence.participant_lock

    @contextmanager
    def checked(path, identity, generation):
        with pytest.raises(coordination_store.StoreBusy), coordination_store.lock(path / ".lock", 0):
            pytest.fail("evidence lock precedes store lock")
        observed.append(identity["participant"])
        with lock(path, identity, generation):
            yield

    def retry(seconds):
        assert not observed
        assert call("main-a", "capacity", "--yield")["seat"] == "worker"

    monkeypatch.setattr(participant_evidence, "participant_lock", checked)
    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: 0, sleep=retry))
    assert native("poll", "--wait", "60")["yielded"]
    _coordination_event(root, host, "SubagentStop", agent_id="worker")
    invitation = call("main-a", "replace", "worker")["invitation"]
    assert observed == ["worker", "worker"]
    call("main-a", "join", invitation, participant="new")
    assert "write_stdin" in call("main-a", "poll", participant="new")["next"]
    assert native("poll")["status"] == "stopped"


def test_idle_poll_ends_for_an_outer_writer_reservation(coordination, monkeypatch):
    from bootgear_cli import coordination_cli

    _, call, _ = coordination
    call("main-a", "init")
    native = worker(call)
    advisor = call("main-a", "reserve", "outside", "advisor")["invitation"]
    call("advisor-a", "join", advisor)
    call("main-a", "capacity", "--limit", "2")
    assert "write_stdin" in native("poll")["next"]
    invites = []

    def tick(seconds):
        assert not invites
        invites.append(call("main-a", "reserve", "impl", "impl", "--writer")["invitation"])

    monkeypatch.setattr(coordination_cli, "time", SimpleNamespace(monotonic=lambda: 0, sleep=tick))
    assert native("poll", "--wait", "60")["yielded"]
    call("main-a", "launched", invites[0])
    assert "write_stdin" not in native("poll")["next"]
    call("main-a", "join", invites[0], participant="writer")
    call("main-a", "capacity", "--limit", "3")
    assert "write_stdin" in native("poll")["next"]


@pytest.mark.parametrize("arrival", ["none", "message", "assignment", "release", "timeout"])
def test_yield_accepted_during_poll_cleanup_rechecks_work(coordination, monkeypatch, arrival):
    from bootgear_cli import coordination as api
    from bootgear_cli import coordination_cli, participant_evidence

    root, call, host = coordination
    call("main-a", "init")
    native = worker(call)
    end_poll = participant_evidence.end_poll

    def finish(store, *args, **kwargs):
        if arrival != "timeout":
            assert call("main-a", "capacity", "--yield")["seat"] == "worker"
        if arrival in {"message", "timeout"}:
            call("main-a", "send", "worker", "next")
        elif arrival == "assignment":
            call.plan("worker", "next")
        elif arrival == "release":
            call("main-a", "release", "worker")
            worker(call)
        return end_poll(store, *args, **kwargs)

    ticks = []
    duration = api.CODEX_WAIT // 60 * 60
    clock = SimpleNamespace(monotonic=lambda: duration * len(ticks), sleep=ticks.append)
    monkeypatch.setattr(coordination_cli, "time", clock)
    monkeypatch.setattr(participant_evidence, "end_poll", finish)
    result = native("poll", "--wait", str(duration))
    if arrival == "none":
        assert "write_stdin" not in result["next"] and result["yielded"]
    elif arrival == "release":
        assert result["status"] == "stopped"
        return
    else:
        assert result["kind"] == ("message" if arrival == "timeout" else arrival) and result["message"] == "next"
    store = api.observe(api.Caller(root, "main-a", host, "worker"))
    assert store is not None
    identity, generation = participant_evidence._binding(store)
    _, evidence = participant_evidence._load_status(store.path, identity, generation, 0)
    assert evidence and not evidence.get("empty_waits")


def test_pending_external_advisor_leaves_native_capacity_available(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    native = worker(call)
    call("main-a", "capacity", "--limit", "2")
    invite = call("main-a", "reserve", "peer", "refuter", "--advisor")["invitation"]
    call("main-a", "launched", invite)
    assert "write_stdin" in native("poll")["next"]
    path = root / "main-a" / "store.json"
    before = path.read_bytes()
    call("main-a", "join", invite, participant="wrong", error=True)
    call("main-a", "reserve", "peer", "refuter", "--writer", "--advisor", error=True)
    assert path.read_bytes() == before
    call("advisor-a", "join", invite)
    assert "write_stdin" in native("poll")["next"]
    unknown = call("main-a", "reserve", "other", "refuter")["invitation"]
    call("main-a", "launched", unknown)
    assert "write_stdin" not in native("poll")["next"]
