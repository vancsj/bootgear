"""One coordinated `act` call sends all actions of an assignment."""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from .gear_test_support import REPO, assignment_actions, batch_body, saved
from .test_coordination import coordination, include_pi

__all__ = ["coordination"]
CONVERGE = ("converge", "converge")
FILE = {"loc": "example.py:1", "claim": "The caller loses its value.", "trigger": "Call the public route.",
        "evidence": "Read the return statement.", "tier": "traced"}
RUN = {"tell": "Read the sample.", "searches": "Read the sources.", "positive_control": "Read the control."}
STEPS = "cut: none, escalate: false, gap_hunt: false"


class Slate:
    def __init__(self, fixture, *, angles=("first",), finders=1, refuters=1, steps=STEPS, join=("finder",), max_workers=3):
        self.root, self.call, self.host = fixture
        config = self.root.parent / "act-config.yaml"
        config.write_text(f"steps: {{{steps}}}\n"
                          f"parallelism: {{finder: {finders}, r1: 1, r2: 1, max_workers: {max_workers}}}\n")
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
    return next(row["input"] for row in assignment_actions(assignment)
                if row["input"]["action"] == action and (angle is None or row["input"].get("angle") == angle))


def fresh_claims(coordination):
    review = Slate(coordination, refuters=2, join=("finder", "r1", "r2"))
    finding = review.poll("finder")
    claims = [{**pick(finding, "file"), **FILE, "loc": f"example.py:{index}"} for index in range(1, 4)]
    review.act("finder", finding, *claims,
               {**pick(finding, "find-run"), **RUN, "result": [f"actions[{index}]" for index in range(3)]})
    while (fixed := review.poll("r1")).get("kind") == "assignment":
        actions = [{**row["input"], "checks": [{**check, **RUN, "evidence": "Read the caller."}
                                               for check in row["input"]["checks"]]}
                   for row in assignment_actions(fixed) if row["input"]["action"] == "no-refutation"]
        review.act("r1", fixed, *actions)
    fresh = review.poll("r2")
    clean = {row["input"]["claim"]: row["input"] for row in assignment_actions(fresh)
             if row["input"]["action"] == "no-refutation"}
    assert set(clean) == {"F001", "F002", "F003"}
    return review, fresh, clean


@include_pi
def test_fresh_completion_groups_missing_closures_and_keeps_missing_checks(coordination):
    review, fresh, clean = fresh_claims(coordination)
    review.act("r2", fresh, {**clean["F002"], "checks": [{**RUN, "angle": "saved caller",
                                                       "evidence": "Read the saved control."}]}, complete=False)
    actions = [{**clean[claim], "checks": [{**RUN, "angle": "new caller", "evidence": "Read the control."}]}
               for claim in ("F001", "F002")]
    actions[0]["last"] = True
    before = review.snapshot()
    detail = review.refuse("r2", batch_body(fresh, actions), "F002")
    assert "last" in detail
    assert "attack claim F002" not in detail and "no-refutation claim F002" not in detail
    assert "F003" in detail and "check" in detail
    assert '"checks": []' not in detail.replace('\\"', '"')
    assert review.snapshot() == before
    done = review.act("r2", fresh, *[{**action, "last": True} for action in actions],
                      {**clean["F003"], "last": True, "checks": [{**RUN, "angle": "new caller",
                                                                  "evidence": "Read the control."}]})
    assert done["assignment"]["status"] == "complete"
    records = [json.loads(line) for line in review.ledger.read_text().splitlines()]
    assert [check["angle"] for event in records if event.get("claim") == "F002"
            and event.get("batch") == "fresh-eye" for check in event["checks"]] == ["saved caller", "new caller"]


@include_pi
def test_saved_fresh_checks_close_without_rewriting_evidence_and_replay(coordination):
    review, fresh, clean = fresh_claims(coordination)
    before = review.snapshot()
    close = [{"at": clean[claim]["at"], "checks": [], "last": True} for claim in clean]
    review.refuse("r2", batch_body(fresh, close), "checks")
    assert review.snapshot() == before
    checks = [{**clean[claim], "checks": [{**RUN, "angle": "new caller", "evidence": "Read the control."}]}
              for claim in clean]
    attack = next(row["input"] for row in assignment_actions(fresh)
                  if row["input"]["action"] == "attack" and row["input"]["claim"] == "F001")
    checks[0] = {**attack, **RUN, "angle": "new caller", "evidence": "The control refutes the claim."}
    review.act("r2", fresh, *checks, complete=False)
    source = review.ledger.read_bytes()
    before = review.snapshot()
    replay = review.refuse("r2", batch_body(fresh, [{**checks[0], "last": True}]), "actions[0]")
    assert "last" in replay and "checks" in replay
    assert "unchanged" not in json.loads(replay)["error"]["next"]
    detail = review.call("main-a", "complete", fresh["assignment_id"], participant="r2", error=True)
    assert "last" in detail
    assert "checks" in detail and "[]" in detail
    for action in clean.values():
        assert f'"at": {action["at"]}' in detail.replace('\\"', '"')
    assert review.snapshot() == before
    retry = review.poll("r2")
    done = review.act("r2", retry, *close)
    assert done["assignment"]["status"] == "complete"
    assert review.ledger.read_bytes().startswith(source)
    assert len(done["events"]) == 3 and all(event["checks"] == [] for event in done["events"])
    after = review.snapshot()
    assert review.act("r2", retry, *close) == saved(done)
    assert review.snapshot() == after


@include_pi
def test_fixed_retries_show_counts_then_only_unfinished_angles(coordination):
    review = Slate(coordination, join=("finder", "r1"))
    finding = review.poll("finder")
    file = {**pick(finding, "file"), **FILE}
    second = {**file, "loc": "example.py:2", "claim": "The second caller loses a value."}
    run = {**pick(finding, "find-run"), **RUN, "result": ["actions[0]", "actions[1]"]}
    review.act("finder", finding, file, second, run)
    first = review.poll("r1")
    items = first["work"]["items"]
    names = items[0]["angles"]
    assert len(names) >= 4
    assert first["work"]["templates"]["no-refutation"]["check"]["angles"] == []
    coordinates = {row["claim"]: row["actions"] for row in first["work"]["coordinates"]
                   if "no-refutation" in row["actions"]}

    def checks(claim, angles):
        return {"at": coordinates[claim]["no-refutation"],
                "checks": [{**RUN, "evidence": "The source confirms this.", "angles": list(angles)}]}

    skip = next(row["input"] for row in assignment_actions(first)
                if row["input"]["action"] == "angle-na" and row["input"]["claim"] == "F001")
    partial = [checks("F001", names[:1]), {"at": skip["at"], "angle": names[1], "reason": "No clock."},
               checks("F002", names[:1])]
    review.act("r1", first, *partial, complete=False)
    before = review.snapshot()
    refused = review.refuse("r1", batch_body(first, []), "fixed angles left")
    direct = review.call("main-a", "complete", first["assignment_id"], participant="r1", error="fixed angles left")
    for error in (refused, direct):
        assert f"F001: {len(names) - 2} fixed angles left" in error
        assert f"F002: {len(names) - 1} fixed angles left" in error
        assert names[-1] in error and names[0] not in error.split("fixed angles left", 1)[1].split("F002", 1)[0]
        assert json.loads(error)["error"]["next"].endswith("cli coordination poll")
    assert review.snapshot() == before
    retry = review.poll("r1")
    for page in (retry, review.poll("r1")):
        assert "definitions" not in page["work"] and "templates" not in page["work"]
        assert {row["id"]: row["angles"] for row in page["work"]["items"]} == {
            "F001": names[2:], "F002": names[1:]}
        assert names[0] not in json.dumps(page)
        assert FILE["claim"] not in json.dumps(page)
    manual = review.call("main-a", "complete", first["assignment_id"], participant="r1", prose=True,
                         error="fixed angles left")
    assert manual.rstrip().splitlines()[-1].endswith("cli coordination poll")
    assert "next: " in manual
    attempt = batch_body(first, [checks("F001", names[2:])])
    before = review.snapshot()
    error = review.refuse("r1", attempt, "fixed angles left")
    assert f"F001: {len(names) - 2} fixed angles left" in error
    assert review.snapshot() == before
    review.act("r1", retry, checks("F001", names[2:]), complete=False)
    last = review.poll("r1")
    assert [row["id"] for row in last["work"]["items"]] == ["F002"]
    assert all(row["claim"] == "F002" for row in last["work"]["coordinates"])
    assert "evidence_keys" not in last["next"]
    assert "checks" in last["next"]
    review.call("main-a", "release", "r1")
    new = review.call("main-a", "replace", "r1")
    review.call("main-a", "join", new["invitation"], participant="next-worker")
    replacement = review.poll("next-worker")
    assert {row["id"] for row in replacement["work"]["definitions"]} == set(names[1:])
    assert [row["id"] for row in replacement["work"]["items"]] == ["F002"]
    review.act("next-worker", replacement, checks("F002", replacement["work"]["items"][0]["angles"]), complete=False)
    pending = review.poll("next-worker")
    assert '"actions":[]' in pending["next"]
    done = review.act("next-worker", pending)
    assert done["assignment"]["status"] == "complete"


@include_pi
def test_every_role_and_phase_omits_empty_work_containers(coordination):
    from .test_converge_decisions import CHECK

    review = Slate(coordination, refuters=2, max_workers=5, join=("finder", "r1", "r2", "gap-hunter", "cutter"),
                   steps="cut: both, escalate: true, gap_hunt: true")
    pages = []

    def verify(value, path):
        # The example check shows an empty `angles` list for the refuter to fill.
        if isinstance(value, (dict, list)) and not path.endswith(".check.angles"):
            assert value, path
            for name, child in (value.items() if isinstance(value, dict) else enumerate(value)):
                verify(child, f"{path}.{name}")

    def page(seat):
        result = review.main_work() if seat == "main" else review.poll(seat)
        pages.append(result)
        return result

    def submit(seat, assignment, *actions):
        result = review.act(None if seat == "main" else seat, assignment, *actions)
        if result.get("next_work", {}).get("kind") == "assignment":
            pages.append(result["next_work"])

    finding = page("finder")
    submit("finder", finding, {**pick(finding, "file"), **FILE},
           {**pick(finding, "find-run"), **RUN, "result": ["actions[0]"]})
    submit("gap-hunter", page("gap-hunter"))
    escalation = page("finder")
    submit("finder", escalation, pick(escalation, "escalate"))
    for when in ("before", "after"):
        rating = page("cutter")
        cut = pick(rating, "cut")
        cut.update(impact="wrong-output", size="one", reach="normal",
                   evidence=dict.fromkeys(cut["evidence"], "Read the caller."))
        if when == "after":
            cut.update(difficulty="cross-cutting", choice="Check the input or change the caller.",
                       callers="none", migration="none")
        submit("cutter", rating, cut)
        answer = page("finder")
        response = f"Read the {when} caller response."
        submit("finder", answer, {**pick(answer, "rebut"), "evidence": response})
        rerating = page("cutter")
        tracks = rerating["work"]["items"][0]["cuts"]
        assert tracks[when]["rebuttals"] == [{"round": 1, "evidence": response}]
        assert all("rebuttals" not in track for name, track in tracks.items() if name != when)
        next_cut = {**pick(rerating, "cut"), **{key: value for key, value in cut.items()
                                               if key not in {"at", "round"}}, "size": "many"}
        submit("cutter", rerating, next_cut)
        answer = page("finder")
        submit("finder", answer, pick(answer, "accept"))
        if when == "before":
            fixed = page("r1")
            fixed_retry = page("r1")["work"]
            clean = pick(fixed, "no-refutation")
            submit("r1", fixed, {**clean, "checks": [{**row, **CHECK} for row in clean["checks"]]})
            fresh = page("r2")
            fresh_retry = page("r2")["work"]
            for work in (fresh["work"], fresh_retry):
                assert work["items"][0].get("progress")
            assert "definitions" in fixed_retry["note"].lower()
            for work in (fixed_retry, fresh_retry):
                assert "templates" not in work
                assert "templates" in work["note"].lower()
            submit("r2", fresh, {**pick(fresh, "attack"), **CHECK, "angle": "independent caller", "last": True})
            reply = page("finder")
            submit("finder", reply, {**pick(reply, "reply"), "stance": "rebut", "evidence": "Read the second path."})
            verdict = page("r2")
            submit("r2", verdict, {**pick(verdict, "verdict"), "verdict": "accept-reply"})
    cutoff = page("main")
    submit("main", cutoff, pick(cutoff, "cutoff"))
    assert review.call("main-a", "gate", route=CONVERGE)["ok"]
    for result in pages:
        verify(result, f"{result['executor_seat']}.{result['work']['phase']}")


@pytest.mark.parametrize("run_first", [False, True], ids=["files-first", "run-first"])
@include_pi
def test_one_batch_files_claims_and_records_the_find_run_with_references(coordination, run_first):
    if run_first:
        review = Slate(coordination, angles=("first", "second"), finders=2, join=("finder", "finder-2"))
        one, two = review.poll("finder"), review.poll("finder-2")
        review.act("finder", one, {**pick(one, "find-run"), **RUN, "result": "none"})
        run = {**pick(two, "find-run"), **RUN, "result": ["actions[1]"]}
        done = review.act("finder-2", two, run, {**pick(two, "file"), **FILE})
        seqs = {row["event"]: row["seq"] for row in done["events"]}
        assert seqs["file"] < seqs["find-run"]
        assert done["assignment"]["status"] == "complete"
        assert review.workflow() == ["find-run", "find-run"]
        return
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


@pytest.mark.parametrize("case,seat,labels", [
    ("grouped", "finder", ("actions[0]", "input", "actions[1]")),
    ("empty", "finder", ("at least one action", "input", "complete true")),
    ("wrong-seat", "r1", ("does not belong to this seat", "bogus", "actions[0]")),
])
@include_pi
def test_refused_batch_names_every_problem_and_writes_nothing(coordination, case, seat, labels):
    review = Slate(coordination, join=("finder", "r1"))
    assignment = review.poll("finder")
    before = review.snapshot()
    if case == "empty":
        body = batch_body(assignment, [], complete=False)
    elif case == "wrong-seat":
        body = json.dumps({"assignment_id": assignment["assignment_id"], "bogus": 1,
                           "actions": [{"action": "not-an-action"}]})
    else:
        bad_file = {**pick(assignment, "file"), **FILE, "evidence": "", "seq": 9}
        bad_run = {**pick(assignment, "find-run"), **RUN, "result": ["F099"]}
        body = batch_body(assignment, [bad_file, bad_run], complete=False, reply="Done")
    detail = review.refuse(seat, body, labels[0])
    for label in labels:
        assert label in detail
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
def test_completing_batch_returns_the_next_work_or_idle(coordination):
    review = Slate(coordination, refuters=2, max_workers=4, steps="cut: none, escalate: false",
                   join=("finder", "gap-hunter"))
    assignment = review.poll("finder")
    batch = [{**pick(assignment, "find-run"), **RUN, "result": "none"}]
    done = review.act("finder", assignment, *batch)
    assert done["assignment"] == {"assignment_id": assignment["assignment_id"], "status": "complete", "reply": None}
    assert done["next_work"] == {"status": "idle"}
    assert "end this idle turn" in done["next"]
    gap = review.poll("gap-hunter")
    assert gap["work"]["phase"] == "gap-hunt"
    review.act("gap-hunter", gap)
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
def test_main_completes_its_assignment_and_polls_done_without_a_routine_result(coordination):
    review = Slate(coordination)
    assignment = review.cutoff_work()
    done = review.call("main-a", "act", "--input", "-", route=CONVERGE,
                       body=batch_body(assignment, [assignment_actions(assignment)[0]["input"]]))
    assert done["assignment"]["status"] == "complete" and "next_work" not in done
    from .gear_test_support import assert_poll_text

    assert_poll_text(done["next"], review.host)
    result = review.call("main-a", "poll")
    assert result["status"] == "done"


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
    assert f'{{"assignment_id":"{assignment["assignment_id"]}","actions":[...]}}' in assignment["next"]
    assert '"at"' in assignment["next"]
    assert name in assignment["next"]
    assert f"--host {review.host}" in assignment["next"]
    assert f"converge converge act --input {review.root / 'main-a' / name}" in assignment["next"]


@pytest.mark.parametrize("seat", ["main", "finder"])
@pytest.mark.parametrize("coordination", [("pi", "claude")], indirect=True)
def test_pi_managed_participant_and_main_get_the_batch_act_step(coordination, monkeypatch, seat):
    monkeypatch.setenv("BOOTGEAR_PI_MANAGED", "1")
    if seat == "main":
        main = Slate(coordination).cutoff_work()
        assert main["kind"] == "assignment"
        assert "act --input" in main["next"]
        return
    review = Slate(coordination, join=("finder",))
    assignment = review.poll("finder")
    step = assignment["next"]
    assert 'bootgear_gear with argv ["converge","converge","act","--input","-"]' in step
    assert '"at"' in step
    assert f'{{"assignment_id":"{assignment["assignment_id"]}","actions":[...]}}' in step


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


@pytest.mark.real_gear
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


@include_pi
def test_role_delivery_keeps_independent_evidence_and_exposes_input_formats(coordination):
    from .gear_test_support import recover_output

    review = Slate(coordination, steps="cut: both, escalate: false, gap_hunt: true", max_workers=6,
                   join=("finder", "gap-hunter", "r1", "cutter"))

    def poll(seat):
        return recover_output(review.poll(seat), lambda kind, identifier, offset, presentation:
                              review.call("main-a", "lookup", kind, identifier, "--offset", str(offset),
                                          "--presentation", str(presentation), participant=seat))

    finding = poll("finder")
    assert "rule" in finding["work"]["templates"]["file"]["fields"]
    assert "loc" in finding["work"]["templates"]["file"]["formats"]
    assert "result" in finding["work"]["templates"]["find-run"]["formats"]
    source = "source-evidence-marker " * 700
    review.act("finder", finding, {**pick(finding, "file"), **FILE, "evidence": source},
               {**pick(finding, "find-run"), **RUN, "result": ["actions[0]"]})
    gap = poll("gap-hunter")
    assert "rule" in gap["work"]["templates"]["file"]["fields"]
    assert "request-against-itself" in gap["work"]["templates"]["file"]["formats"]["angle"]
    gap_text = json.dumps(gap)
    assert FILE["claim"] in gap_text
    assert "source-evidence-marker" not in gap_text
    assert "cutter-evidence-marker" not in gap_text
    review.act("gap-hunter", gap)
    cutting = poll("cutter")
    cut = pick(cutting, "cut")
    review.act("cutter", cutting, {**cut, "impact": "wrong-output", "size": "one", "reach": "normal",
                                  "evidence": dict.fromkeys(cut["evidence"], "cutter-evidence-marker")})
    accepting = poll("finder")
    review.act("finder", accepting, pick(accepting, "accept"))
    attacking = poll("r1")
    text = json.dumps(attacking)
    assert "source-evidence-marker" in text
    assert "cutter-evidence-marker" not in text
    while attacking.get("kind") == "assignment":
        checks = []
        for row in assignment_actions(attacking):
            value = row["input"]
            if value["action"] == "no-refutation":
                fresh = value["batch"] == "fresh-eye"
                checks.append({**value, **({"last": True} if fresh else {}),
                               "checks": [{**check, **RUN, "angle": check["angle"] or "Independent source check",
                                           "evidence": "refuter-evidence-marker"} for check in value["checks"]]})
        review.act("r1", attacking, *checks)
        attacking = poll("r1")
    after = poll("cutter")["work"]["templates"]["cut"]
    assert {"impact", "reach", "difficulty"} <= after["choices"].keys()
    assert after["formats"]["size"]["wrong-output"] == ["many", "one", "rare"]
    assert after["formats"]["size"]["other impacts"] == ["many", "one"]
    assert "patch" in after["formats"] and "rate" in after["formats"]


@include_pi
def test_grouped_exclusions_replay_without_duplicate_records(coordination):
    review = Slate(coordination, join=("finder", "r1"))
    finding = review.poll("finder")
    review.act("finder", finding, {**pick(finding, "file"), **FILE},
               {**pick(finding, "find-run"), **RUN, "result": ["actions[0]"]})
    fixed = review.poll("r1")
    names = fixed["work"]["items"][0]["angles"]
    check = {**pick(fixed, "no-refutation"), "checks": [
        {**RUN, "angle": names[0], "evidence": "The source check finds no matching trigger."}]}
    skip = {"at": pick(fixed, "angle-na")["at"], "angles": names[1:], "reason": "No matching source paths."}
    applied = review.act("r1", fixed, check, skip)
    assert applied["claims"][0]["batch"] == 1 and applied["claims"][0]["batch_state"] == "done"
    before = review.ledger.read_bytes()
    replayed = review.act("r1", fixed, check, skip)
    assert review.ledger.read_bytes() == before
    assert len(replayed["events"]) == len(names)
    assert all(event["saved"] for event in replayed["events"])
    assert [event["seq"] for event in replayed["events"]] == [event["seq"] for event in applied["events"]]

    def receipts(angles):
        prose = review.call("main-a", "act", "--input", "-", participant="r1", route=CONVERGE, prose=True,
                            body=batch_body(fixed, [check, {**skip, "angles": angles}]))
        return [line for line in prose.splitlines() if line.startswith("ANGLE-NA ")]

    seqs = [row["seq"] for row in applied["events"] if row["event"] == "angle-na"]
    assert receipts(names[1:]) == [f"ANGLE-NA seq={seqs[0]}-{seqs[-1]} F001"]
    assert receipts([names[1], *names[3:]]) == [
        f"ANGLE-NA seq={seqs[0]} F001", f"ANGLE-NA seq={seqs[2]}-{seqs[-1]} F001"]
