"""One coordinated `act` call sends all actions of an assignment (test-standard R004, R006)."""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from .gear_test_support import REPO, batch_body, saved
from .test_coordination import coordination, include_pi

__all__ = ["coordination"]
CONVERGE = ("converge", "converge")
FILE = {"loc": "example.py:1", "claim": "The caller loses its value.", "trigger": "Call the public route.",
        "evidence": "Read the return statement.", "tier": "traced"}
RUN = {"tell": "Read the sample.", "searches": "Read the sources.", "positive_control": "Read the control."}
STEPS = "cut: none, escalate: false, gap_hunt: false"


class Slate:
    def __init__(self, fixture, *, angles=("first",), finders=1, refuters=1, steps=STEPS, join=("finder",)):
        self.root, self.call, self.host = fixture
        config = self.root.parent / "act-config.yaml"
        config.write_text(f"steps: {{{steps}}}\n"
                          f"parallelism: {{finder: {finders}, r1: 1, r2: 1, max_workers: 3}}\n")
        names = self.root.parent / "act-angles.yaml"
        names.write_text("".join(f"- {{id: {name}, tag: find, tell: {name}, asks: {name}}}\n" for name in angles))
        self.call("main-a", "init")
        self.opened = self.call("main-a", "init", "--refuters", str(refuters), "--lenses", "example",
                                "--angles", str(names), "--config", str(config), route=CONVERGE)
        self.slate = self.opened["slate"]
        self.seats = {row["seat"]: row for row in self.opened["participants"]}
        for seat in join:
            self.call("main-a", "join", self.seats[seat]["invitation"], participant=seat)
        self.store = self.root / "main-a" / "store.json"
        self.ledger = self.root / "main-a" / "slates" / f"{self.slate}.jsonl"

    def poll(self, seat):
        return self.call("main-a", "poll", participant=seat)

    def act(self, seat, assignment, *actions, **top):
        return self.call("main-a", "act", "--input", "-", participant=seat, route=CONVERGE,
                         body=batch_body(assignment, actions, **top))

    def refuse(self, seat, body, error):
        return self.call("main-a", "act", "--input", "-", participant=seat, route=CONVERGE, body=body, error=error)

    def state(self):
        from bootgear_cli import coordination as store_api

        store = store_api.observe(store_api.Caller(self.root, "main-a", self.host, None))
        assert store is not None
        return store.state

    def workflow(self):
        return [row["event"] for row in self.state()["slates"][self.slate]["workflow"]]

    def main_work(self):
        result = self.call("main-a", "poll")
        while result.get("kind") in {"result", "message", "blocked"}:
            result = self.call("main-a", "poll", "--ack", result["message_id"])
        return result

    def cutoff_work(self):
        assignment = self.poll("finder")
        self.act("finder", assignment, {**pick(assignment, "find-run"), **RUN, "result": "none"})
        work = self.main_work()
        assert work["work"]["phase"] == "cutoff", work
        return work

    def snapshot(self):
        return self.store.read_bytes(), self.ledger.read_bytes()


def pick(assignment, action, angle=None):
    return next(row["input"] for row in assignment["work"]["actions"]
                if row["input"]["action"] == action and (angle is None or row["input"].get("angle") == angle))


@include_pi
def test_one_batch_files_claims_and_records_the_find_run_with_references(coordination):
    review = Slate(coordination)
    assignment = review.poll("finder")
    first = {**pick(assignment, "file"), **FILE}
    second = {**first, "loc": "example.py:2", "claim": "A second caller loses its value."}
    run = {**pick(assignment, "find-run"), **RUN, "result": ["actions[0]", "actions[1]"]}
    prose = review.call("main-a", "act", "--input", "-", participant="finder", route=CONVERGE, prose=True,
                        body=batch_body(assignment, [first, second, run]))
    lines = prose.splitlines()
    assert lines[-1].startswith("next:")
    order = [next(index for index, line in enumerate(lines) if line.startswith(prefix))
             for prefix in ("FILE seq=2 F001", "FILE seq=3 F002", "FIND-RUN", "CLAIM claim=F001",
                            "CLAIM claim=F002", f"COMPLETE {assignment['assignment_id']}")]
    assert order == sorted(order)
    state = review.state()
    [event] = state["slates"][review.slate]["workflow"]
    assert event["event"] == "find-run" and event["result"] == ["F001", "F002"]
    assert event["seq"] > 3


@include_pi
def test_find_run_listed_before_files_succeeds_when_it_closes_find_coverage(coordination):
    review = Slate(coordination, angles=("first", "second"), finders=2, join=("finder", "finder-2"))
    one, two = review.poll("finder"), review.poll("finder-2")
    review.act("finder", one, {**pick(one, "find-run"), **RUN, "result": "none"})
    run = {**pick(two, "find-run"), **RUN, "result": ["actions[1]"]}
    done = review.act("finder-2", two, run, {**pick(two, "file"), **FILE})
    seqs = {row["event"]: row["seq"] for row in done["events"]}
    assert seqs["file"] < seqs["find-run"]
    assert done["assignment"]["status"] == "complete"
    assert review.workflow() == ["find-run", "find-run"]


@include_pi
def test_refused_batch_names_every_problem_and_writes_nothing(coordination):
    review = Slate(coordination)
    assignment = review.poll("finder")
    before = review.snapshot()
    bad_file = {**pick(assignment, "file"), **FILE, "evidence": "", "seq": 9}
    bad_run = {**pick(assignment, "find-run"), **RUN, "result": ["F099"]}
    body = batch_body(assignment, [bad_file, bad_run], complete=False, reply="Done")
    detail = review.refuse("finder", body, "actions[0]")
    for label in ("input", "actions[0]", "actions[1]"):
        assert label in detail
    assert review.snapshot() == before


@include_pi
def test_old_one_object_form_is_refused_without_a_write(coordination):
    review = Slate(coordination)
    assignment = review.poll("finder")
    before = review.snapshot()
    old = {**pick(assignment, "file"), **FILE, "assignment_id": assignment["assignment_id"]}
    detail = review.refuse("finder", json.dumps(old), "actions")
    assert "input" in detail
    assert review.snapshot() == before


@include_pi
def test_empty_batch_that_does_not_complete_is_refused_without_a_write(coordination):
    review = Slate(coordination)
    assignment = review.poll("finder")
    before = review.snapshot()
    detail = review.refuse("finder", batch_body(assignment, [], complete=False), "at least one action")
    assert "input" in detail and "complete true" in detail
    assert review.snapshot() == before


@include_pi
def test_unusable_assignment_does_not_hide_the_other_problems(coordination):
    review = Slate(coordination, join=("finder", "r1"))
    assignment = review.poll("finder")
    before = review.snapshot()
    body = json.dumps({"assignment_id": assignment["assignment_id"], "bogus": 1,
                       "actions": [{"action": "not-an-action"}]})
    detail = review.refuse("r1", body, "does not belong to this seat")
    assert "bogus" in detail and "actions[0]" in detail
    assert review.snapshot() == before


@include_pi
def test_repeat_with_a_different_reply_names_only_the_reply_problem(coordination):
    review = Slate(coordination)
    assignment = review.poll("finder")
    batch = [{**pick(assignment, "file"), **FILE}, {**pick(assignment, "find-run"), **RUN, "result": ["actions[0]"]}]
    done = review.act("finder", assignment, *batch, reply="One")
    before = review.snapshot()
    detail = review.refuse("finder", batch_body(assignment, batch, reply="Two"), "different reply")
    assert "actions[" not in detail
    assert review.snapshot() == before
    assert review.act("finder", assignment, *batch, reply="One") == saved(done)


@include_pi
def test_no_active_slate_names_the_slate_and_not_the_action_context(coordination):
    review = Slate(coordination)
    assignment = review.poll("finder")
    review.call("main-a", "abort", "--reason", "Stop", route=CONVERGE)
    valid = {**pick(assignment, "file"), **FILE}
    detail = review.refuse("finder", batch_body(assignment, [valid, {"action": "not-an-action"}]),
                           "no active coordination slate")
    assert "actions[1]" in detail and "actions[0]" not in detail


@include_pi
def test_completing_batch_returns_the_next_work_or_idle(coordination):
    review = Slate(coordination, refuters=2, steps="cut: none, escalate: false", join=("finder", "r2"))
    assignment = review.poll("finder")
    batch = [{**pick(assignment, "find-run"), **RUN, "result": "none"}]
    done = review.act("finder", assignment, *batch)
    assert done["assignment"] == {"assignment_id": assignment["assignment_id"], "status": "complete", "reply": None}
    assert done["next_work"] == {"status": "idle"}
    assert "end this idle turn" in done["next"]
    gap = review.poll("r2")
    assert gap["work"]["phase"] == "gap-hunt"
    review.act("r2", gap)
    assert review.workflow() == ["find-run", "gap-hunt-done"]
    assert review.act("finder", assignment, *batch) == saved(done)


@include_pi
def test_batch_that_leaves_work_open_refuses_and_names_the_remaining_subject(coordination):
    review = Slate(coordination, angles=("first", "second"))
    assignment = review.poll("finder")
    before = review.snapshot()
    body = batch_body(assignment, [{**pick(assignment, "find-run", "first"), **RUN, "result": "none"}])
    detail = review.refuse("finder", body, "find-run or angle-na lens example angle second")
    assert "add the remaining actions" in json.loads(detail)["error"]["next"]
    assert review.snapshot() == before


@include_pi
def test_incomplete_batch_keeps_the_assignment_open_and_the_full_batch_dedupes(coordination):
    review = Slate(coordination)
    assignment = review.poll("finder")
    claim = {**pick(assignment, "file"), **FILE}
    first = review.act("finder", assignment, claim, complete=False)
    assert first["assignment"]["status"] == "open"
    assert "stays open" in first["next"]
    run = {**pick(assignment, "find-run"), **RUN, "result": ["actions[0]"]}
    done = review.act("finder", assignment, claim, run)
    assert done["events"][0]["saved"] is True and "saved" not in done["events"][1]
    assert done["assignment"]["status"] == "complete"
    assert review.ledger.read_text().count("The caller loses its value.") == 1


@include_pi
def test_main_completes_its_assignment_and_reads_the_result_on_the_next_poll(coordination):
    review = Slate(coordination)
    assignment = review.cutoff_work()
    done = review.call("main-a", "act", "--input", "-", route=CONVERGE,
                       body=batch_body(assignment, [assignment["work"]["actions"][0]["input"]]))
    assert done["assignment"]["status"] == "complete" and "next_work" not in done
    assert done["next"].endswith("poll --wait 300")
    result = review.call("main-a", "poll")
    assert result["kind"] == "result" and result["assignment_id"] == assignment["assignment_id"]


@include_pi
def test_message_returned_by_act_needs_an_acknowledging_poll(coordination):
    review = Slate(coordination)
    assignment = review.poll("finder")
    sent = review.call("main-a", "send", "finder", "Read this first")
    done = review.act("finder", assignment, {**pick(assignment, "find-run"), **RUN, "result": "none"})
    assert done["next_work"]["message_id"] == sent["message_id"]
    assert done["next"].endswith(f"poll --ack {sent['message_id']}")


@pytest.mark.parametrize("coordination", [("claude", "codex"), ("codex", "claude")], indirect=True)
def test_participant_next_line_is_the_file_form_act_step(coordination):
    review = Slate(coordination)
    assignment = review.poll("finder")
    name = f"action-{review.slate}-{assignment['assignment_id']}.json"
    expected = (f'save {{"assignment_id":"{assignment["assignment_id"]}","actions":[...]}} '
                "with each work action input and your evidence to ")
    assert assignment["next"].startswith(expected)
    assert name in assignment["next"]
    assert assignment["next"].endswith(
        f"It completes {assignment['assignment_id']} and returns your next work")


@pytest.mark.parametrize("coordination", [("pi", "claude")], indirect=True)
def test_pi_managed_participant_and_main_get_the_batch_act_step(coordination, monkeypatch):
    monkeypatch.setenv("BOOTGEAR_PI_MANAGED", "1")
    review = Slate(coordination, join=("finder",))
    assignment = review.poll("finder")
    step = assignment["next"]
    assert 'bootgear_gear with argv ["converge","converge","act","--input","-"]' in step
    assert f'{{"assignment_id":"{assignment["assignment_id"]}","actions":[...]}}' in step
    assert "It completes" in step and "poll again" not in step


@pytest.mark.parametrize("coordination", [("pi", "claude")], indirect=True)
def test_pi_managed_main_poll_of_work_prints_the_act_step(coordination, monkeypatch):
    monkeypatch.setenv("BOOTGEAR_PI_MANAGED", "1")
    review = Slate(coordination)
    main = review.cutoff_work()
    assert main["kind"] == "assignment"
    assert "act --input" in main["next"] and "Do the assigned work" not in main["next"]


@include_pi
def test_planner_refusal_in_the_next_work_step_keeps_the_batch_and_completion(coordination):
    from bootgear_cli import coordination as store_api

    review = Slate(coordination)
    assignment = review.poll("finder")
    with store_api.transaction(store_api.Caller(review.root, "main-a", review.host, None)) as store:
        active = store_api.active_slate(store)
        assert active is not None
        active["planner"] = ["absent-planner", "plan"]
    done = review.act("finder", assignment, {**pick(assignment, "find-run"), **RUN, "result": "none"})
    assert done["assignment"]["status"] == "complete"
    assert done["next_work"]["status"] == "retry"
    assert "coordination planner failed" in done["next_work"]["reason"]
    assert done["next"].endswith("coordination poll")
    assert review.workflow() == ["find-run"]
    assert review.state()["assignments"][assignment["assignment_id"]]["status"] == "complete"


def test_slow_planner_in_the_next_work_step_does_not_block_heartbeat_or_delivery(coordination, monkeypatch, capsys):
    root, call, main_host = coordination
    sys.path.insert(0, str(REPO / "plugins" / "converge" / "src"))
    coordination_commands = importlib.import_module("converge.coordination_commands")

    call("main-a", "init")
    invitation = call("main-a", "reserve", "r2", "refuter")["invitation"]
    call("advisor-a", "join", invitation)
    config = root.parent / "slow-config.yaml"
    config.write_text("steps: {cut: none, escalate: false, gap_hunt: false}\n"
                      "parallelism: {finder: 1, r1: 1, r2: 1, max_workers: 3}\n")
    names = root.parent / "slow-angles.yaml"
    names.write_text("- {id: first, tag: find, tell: first, asks: first}\n")
    opened = call("main-a", "init", "--refuters", "1", "--lenses", "example", "--angles", str(names),
                  "--config", str(config), route=CONVERGE)
    finder = next(row for row in opened["participants"] if row["seat"] == "finder")
    call("main-a", "join", finder["invitation"], participant="finder")
    assignment = call("main-a", "poll", participant="finder")
    path = root.parent / "slow-batch.json"
    path.write_text(batch_body(assignment, [{**pick(assignment, "find-run"), **RUN, "result": "none"}]))
    session_name = "CODEX_SESSION_ID" if main_host == "codex" else "CLAUDE_CODE_SESSION_ID"
    for name, value in {"BOOTGEAR_COORDINATION_DIR": str(root), "BOOTGEAR_HOST": main_host,
                        "GEAR_ROOT": str(REPO), "BOOTGEAR_COORDINATION_PARTICIPANT": "finder",
                        session_name: "main-a"}.items():
        monkeypatch.setenv(name, value)
    real_run = subprocess.run
    planner_running, finish_plan = Event(), Event()

    def pause_planner(argv, *args, **kwargs):
        if tuple(argv[-2:]) == ("converge", "plan"):
            planner_running.set()
            assert finish_plan.wait(10)
            return subprocess.CompletedProcess(argv, 0, stdout="null", stderr="")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", pause_planner)
    arguments = type("Arguments", (), {"input": str(path), "output_mode": "json", "command": "act"})()
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(coordination_commands.cmd_act, arguments)
        try:
            assert planner_running.wait(5)
            assert call("advisor-a", "heartbeat", "--timeout", "0")["status"] == "live"
            call("advisor-a", "send", "main", "Information during planning", "--timeout", "0")
        finally:
            finish_plan.set()
        pending.result()
    result = json.loads(capsys.readouterr().out)
    assert result["assignment"]["status"] == "complete"
    assert result["next_work"] == {"status": "idle"}
