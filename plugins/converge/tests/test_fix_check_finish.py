"""A fix-now claim does not block `converge finish`: the finish nudge and fix-check on the finished slate,
through the public commands on both hosts."""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pytest
from bootgear_cli import clikit, coordination_cli
from coordination_test_support import assignment_actions
from test_effort import patch

from conftest import GEAR, REPO_ROOT
from quality.cli_test_support import run_cli
from quality.git_test_support import git_repo

CLI = ("cli", "coordination")
CONVERGE = ("converge", "converge")
ANGLES = "- {id: sample, tag: find, tell: sample tell, asks: sample question}\n"
CONFIG = ("steps: {cut: after, escalate: false, gap_hunt: false}\n"
          "parallelism: {finder: 1, r1: 1, r2: 1, max_workers: 3}\n")
SEATS = ("finder", "r1", "cutter")


class Run:
    """One coordinated store and one git project, driven through the public Gear commands."""

    def __init__(self, tmp_path: Path, host: str):
        self.host = host
        self.root = tmp_path / "coordination"
        self.project = git_repo(tmp_path / "project")
        subprocess.run(["git", "-C", str(self.project), "-c", "user.name=t", "-c", "user.email=t@t",
                        "commit", "-q", "--allow-empty", "-m", "base"], check=True)
        (tmp_path / "angles.yaml").write_text(ANGLES)
        (tmp_path / "converge.yaml").write_text(CONFIG)
        self.tmp = tmp_path

    def run(self, *argv: str, participant: str = ":host", route: tuple[str, ...] = CLI,
            body: str = "", code: int = 0, prose: bool = False) -> subprocess.CompletedProcess[str]:
        env = {key: value for key, value in os.environ.items()
               if key not in ("BOOTGEAR_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID",
                              "PI_SESSION_ID", "BOOTGEAR_COORDINATION_ROOT_SESSION_ID")}
        env.update(BOOTGEAR_COORDINATION_DIR=str(self.root), BOOTGEAR_COORDINATION_PARTICIPANT=participant)
        if self.host == "pi":
            env.update(PI_SESSION_ID=participant if participant != ":host" else "main-a",
                       BOOTGEAR_COORDINATION_ROOT_SESSION_ID="main-a")
        else:
            env["CODEX_SESSION_ID" if self.host == "codex" else "CLAUDE_CODE_SESSION_ID"] = "main-a"
        mode = "--prose" if prose else "--json"
        if route == CLI and not code and os.getenv("BOOTGEAR_TEST_REAL_GEAR") != "1":
            program = clikit.gear_command(*route, host=self.host)
            env.update(BOOTGEAR_HOST=self.host, BOOTGEAR_PROG=program, GEAR_ROOT=str(REPO_ROOT))
            result = run_cli(coordination_cli.main, [program, *argv, mode], env=env, cwd=REPO_ROOT, stdin=body)
        else:
            result = subprocess.run([str(GEAR), "--root", str(REPO_ROOT), "--host", self.host, *route, *argv, mode],
                                    env=env, input=body, text=True, capture_output=True, timeout=60, check=False)
        assert result.returncode == code, f"{argv}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        return result

    def call(self, *argv: str, **kwargs: Any) -> Any:
        result = json.loads(self.run(*argv, **kwargs).stdout)
        if argv[0] == "lookup":
            return result
        while result.get("kind") in {"report", "delivery"} and "text" in result:
            page = result
            text = page["text"]
            while page["next_offset"] is not None:
                page = self.call("lookup", result["kind"], result["id"], "--offset", str(page["next_offset"]), **kwargs)
                text += page["text"]
            result = json.loads(text)
        if "work_page" in result:
            page = result["work_page"]
            text = page["text"]
            while page["next_offset"] is not None:
                page = self.call("lookup", "work", result["assignment_id"], "--offset", str(page["next_offset"]),
                                 "--presentation", str(result["presentation"]), **kwargs)
                text += page["text"]
            result = json.loads(text)
        return result

    def converge(self, *argv: str, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return self.run(*argv, route=CONVERGE, **kwargs)

    def gear(self) -> str:
        return shlex.join([str(GEAR), "--host", self.host, "converge", "converge"])

    @staticmethod
    def inputs(assignment: dict[str, Any], action: str) -> list[dict[str, Any]]:
        return [row["input"] for row in assignment_actions(assignment) if row["input"]["action"] == action]

    def act(self, seat: str, assignment: dict[str, Any], actions: list[dict[str, Any]], **fields: Any) -> Any:
        """One batch for the assignment; it completes the assignment unless `fields` say otherwise."""
        body = json.dumps({"assignment_id": assignment["assignment_id"], "actions": actions, **fields})
        return json.loads(self.converge("act", "--input", "-", participant=seat, body=body).stdout)

    def drain(self, seat: str, handle: Any) -> None:
        """Do the seat's work until its poll has none."""
        while (assignment := self.call("poll", participant=seat)).get("kind") == "assignment":
            handle(assignment)

    def main_poll(self) -> dict[str, Any]:
        """Main's next work, after it reads every seat result."""
        poll = self.call("poll")
        while poll.get("kind") == "result":
            poll = self.call("poll", "--ack", poll["message_id"])
        return poll

    def open(self, *argv: str) -> dict[str, Any]:
        """Open a slate; `argv` holds the init options after `init`."""
        extra = ("--refuters", "1", "--angles", str(self.tmp / "angles.yaml"),
                 "--config", str(self.tmp / "converge.yaml"), "--project-root", str(self.project))
        return json.loads(self.converge("init", *argv, *extra).stdout)

    def find(self, claims: tuple[str, ...] = ()) -> None:
        """The finder covers every angle of the slate and files `claims` under lens example."""
        todo = list(claims)

        def handle(assignment: dict[str, Any]) -> None:
            actions: list[dict[str, Any]] = []
            refs: list[str] = []
            for value in self.inputs(assignment, "file"):
                while value["lens"] == "example" and todo:
                    refs.append(f"actions[{len(actions)}]")
                    actions.append({**value, "angle": "sample", "origin": "lens", "loc": "src/a.py:10",
                                    "claim": todo.pop(0), "trigger": "Read the sample",
                                    "evidence": "a.py:10 drops it.", "tier": "traced"})
            for value in self.inputs(assignment, "find-run"):
                actions.append({**value, "tell": "Read the sample", "searches": "Read the path",
                                "positive_control": "Read the control",
                                "result": refs if value["lens"] == "example" and refs else "none"})
            self.act("finder", assignment, actions)

        self.drain("finder", handle)

    def attack(self, assignment: dict[str, Any]) -> None:
        actions = []
        for value in self.inputs(assignment, "no-refutation"):
            checks = [{**check, "angle": check["angle"] or "retry timing", "tell": "The claim cites a source",
                       "evidence": "a.py:10 read", "searches": "rg x", "positive_control": "rg y finds y"}
                      for check in value["checks"]]
            fresh_eye = value["batch"] == "fresh-eye"
            actions.append({**value, "checks": checks, **({"last": True} if fresh_eye else {})})
        self.act("r1", assignment, actions)

    def rate(self, ratings: tuple[str, ...], assignment: dict[str, Any]) -> None:
        actions = []
        for value in self.inputs(assignment, "cut"):
            rating = ratings[int(value["claim"][1:]) - 1]
            local = rating in ("local", "options")
            fix = ({"difficulty": "local", "patch": patch(lines=4), "callers": "none", "migration": "none"}
                   if local else {"difficulty": "cross-cutting", "choice": "patch the caller or move the check"})
            if rating == "options":
                fix["choice"] = "skip or retry"
            if rating == "rare":
                fix = {"difficulty": "cross-cutting"}
            actions.append({**value, "impact": "wrong-output", "size": "rare" if rating == "rare" else "one", "reach": "normal", **fix,
                            "evidence": {angle: "a.py:10 shows it" for angle in value["evidence"]}})
        self.act("cutter", assignment, actions)

    def accept(self, assignment: dict[str, Any]) -> None:
        self.act("finder", assignment, self.inputs(assignment, "accept"))

    def slate_one(self, mode: str, ratings: tuple[str, ...], *, cut: bool = True, review_pass: int = 1, request: str | None = None) -> str:
        """Open slate 1 with one claim per rating, `local` for a fix-now patch and `wide` for any
        other result, and run it to the cutoff (`cut=False`: stop before `cutoff`). Returns the slate ID."""
        self.call("init")
        opened = self.open("--mode", mode, "--lenses", "example", "--snapshot", "--pass", str(review_pass),
                           *(("--request", request) if request else ()))
        for row in opened["participants"]:
            if row["seat"] in SEATS:
                self.call("join", row["invitation"], participant=row["seat"])
        self.find(tuple(f"The sample loses value {n}." for n in range(len(ratings))))
        self.drain("r1", self.attack)
        self.drain("cutter", lambda assignment: self.rate(ratings, assignment))
        self.drain("finder", self.accept)
        if cut:
            self.converge("cutoff")
        return opened["slate"]

    def ledger(self, slate: str) -> bytes:
        return next(self.root.rglob(f"{slate}.jsonl")).read_bytes()

    def rereview(self, text: str, *, full_scope: bool = False) -> dict[str, Any]:
        """Run the `init` command that the text prints; it opens the patch-only slate."""
        command = re.search(r"converge init (--lenses \S+ --snapshot --pass \d+ --since \S+)", text)
        assert command, text
        opened = self.open(*shlex.split(command.group(1)), *(("--full-scope",) if full_scope else ()))
        for row in opened["participants"]:
            if row.get("invitation"):
                self.call("join", row["invitation"], participant=row["seat"])
        return opened


@pytest.fixture(params=["claude", "codex", "pi"])
def run(request: pytest.FixtureRequest, tmp_path: Path) -> Run:
    return Run(tmp_path, request.param)


def _last(text: str) -> str:
    return text.strip().splitlines()[-1]


def _problems(result: subprocess.CompletedProcess[str]) -> list[str]:
    error = json.loads(result.stderr)["error"]
    return [*(item for group in error["problems"] for item in group["items"]), error["next"]]


@pytest.mark.parametrize("mode", ["finding", "both"])
def test_finish_names_the_fix_now_claims_and_the_rereview(run: Run, mode: str) -> None:
    slate = run.slate_one(mode, ("local", "local", "wide"))
    prose = run.converge("finish", prose=True).stdout
    lines = prose.splitlines()
    assert lines[0] == f"FINISHED {slate}"
    assert lines[-2] == "FIX-NOW F001 F002"
    last = lines[-1]
    assert last.startswith("next: ")
    assert f"init --lenses example --snapshot --pass 2 --since {slate}" in last
    assert f"fix-check {slate}" in last
    assert "claims" not in last.split("--lenses")[1].split()[0]
    assert run.rereview(prose)["slate"] != slate


def test_fix_now_retains_a_cutter_choice(run: Run) -> None:
    run.slate_one("finding", ("options",))
    report = run.call("render", route=CONVERGE)
    assert report["choices"] == [{"claim": "F001", "result": "fix-now", "choice": "skip or retry"}]


def test_finish_json_names_the_fix_now_claims(run: Run) -> None:
    slate = run.slate_one("both", ("local", "local", "wide"))
    assert run.main_poll()["status"] == "done"
    result = run.call("finish", route=CONVERGE)
    assert result["fix_now"] == ["F001", "F002"]
    assert result["status"] == "finished"
    assert f"init --lenses example --snapshot --pass 2 --since {slate}" in result["next"]
    assert f"fix-check {slate}" in result["next"]


@pytest.mark.parametrize("prose", [pytest.param(True, id="prose"), pytest.param(False, id="json")])
def test_finish_json_without_a_fix_now_claim_has_no_nudge(run: Run, prose: bool) -> None:
    slate = run.slate_one("finding", ("wide",))
    if prose:
        assert run.converge("finish", prose=True).stdout == f"FINISHED {slate}\n"
    else:
        assert run.call("finish", route=CONVERGE) == {"slate": slate, "status": "finished"}


@pytest.mark.parametrize("finding", [pytest.param(False, id="clean-review"), pytest.param(True, id="review-has-finding")])
def test_fix_check_pass_waits_for_the_patch_review_cutoff(run: Run, finding: bool) -> None:
    slate = run.slate_one("finding", ("local",))
    nudge = run.converge("finish", prose=True).stdout
    evidence = ("--claim", "F001", "--outcome", "pass", "--evidence", "tests pass")

    early = run.converge("fix-check", slate, *evidence, code=2, prose=True)
    assert f"init --lenses example --snapshot --pass 2 --since {slate}" in _last(early.stderr)
    assert "--review-slate" in _last(early.stderr)

    run.rereview(nudge)
    before = run.ledger(slate)
    refused = run.converge("fix-check", slate, *evidence, code=2)
    assert run.ledger(slate) == before
    assert not [text for text in _problems(refused) if "--dir" in text], _problems(refused)

    run.find(("The sample loses value 1.",) if finding else ())
    if finding:
        run.drain("r1", run.attack)
        run.drain("cutter", lambda assignment: run.rate(("wide",), assignment))
        run.drain("finder", run.accept)
    run.converge("cutoff")
    if finding:
        before = run.ledger(slate)
        refused = run.converge("fix-check", slate, *evidence, code=2)
        assert any("holds findings" in text for text in _problems(refused))
        assert not [text for text in _problems(refused) if "--dir" in text]
        assert run.ledger(slate) == before
        return
    passed = run.converge("fix-check", slate, *evidence, prose=True)
    assert _last(passed.stdout) == f"next: {run.gear()} cutoff {slate}"
    cutoff = run.converge("cutoff", slate, prose=True).stdout
    assert any(line.startswith("F001 fixed") for line in cutoff.splitlines()), cutoff


def test_fix_check_fail_turns_the_claim_back_into_a_finding(run: Run) -> None:
    slate = run.slate_one("finding", ("local",))
    run.converge("finish")
    failed = run.converge("fix-check", slate, "--claim", "F001", "--outcome", "fail",
                          "--evidence", "tests fail", prose=True)
    assert _last(failed.stdout) == f"next: {run.gear()} cutoff {slate}"
    cutoff = run.converge("cutoff", slate, prose=True).stdout
    assert any(line.startswith("F001 finding") and "reason=fix-check failed" in line
               for line in cutoff.splitlines()), cutoff


def test_act_refuses_a_fix_check_action(run: Run) -> None:
    store = run.tmp / "ledgers"
    run.converge("init", "s1", "--dir", str(store), "--as", "orch", "--lenses", "example",
                 "--angles", str(run.tmp / "angles.yaml"), "--config", str(run.tmp / "converge.yaml"),
                 "--project-root", str(run.project))
    path = store / "s1.jsonl"
    before = path.read_bytes()
    value = {"slate": "s1", "source_seq": 1, "role": "orch", "action": "fix-check", "claim": "F001",
             "outcome": "fail", "evidence": "tests fail"}
    result = run.converge("act", "s1", "--dir", str(store), "--as", "orch", "--input", "-",
                          body=json.dumps({"actions": [value]}), code=2)
    items = _problems(result)
    assert any(item.startswith("action: choose from") and "fix-check" not in item for item in items), items
    assert path.read_bytes() == before


def _next_lines(result: subprocess.CompletedProcess[str]) -> list[str]:
    """The step the command printed: the prose `next:` lines, or the JSON `next` field."""
    text = result.stdout + result.stderr
    if text.lstrip().startswith("{"):
        return [value for value in (json.loads(text).get("next"), json.loads(text).get("error", {}).get("next"))
                if value]
    return [line for line in text.splitlines() if line.startswith("next: ")]


@pytest.mark.parametrize("prose", [True, False])
def test_read_only_reports_on_a_coordinated_slate_print_no_dir_cutoff(run: Run, prose: bool) -> None:
    slate = run.slate_one("finding", ("local",), cut=False)
    slates = next(run.root.rglob(f"{slate}.jsonl")).parent

    def steps(converged_code: int) -> list[str]:
        found = []
        for command, code in (("status", 0), ("converged", converged_code)):
            found += _next_lines(run.converge(command, slate, "--dir", str(slates), prose=prose, code=code))
        return found

    def no_dir_cutoff(found: list[str]) -> bool:
        return bool(found) and not [step for step in found if "cutoff" in step and "--dir" in step]

    before = steps(1)
    assert no_dir_cutoff(before), before
    run.converge("cutoff")
    run.converge("finish")
    after = steps(0)
    assert no_dir_cutoff(after), after
    run.converge("fix-check", slate, "--claim", "F001", "--outcome", "fail", "--evidence", "tests fail")
    stale = steps(1)
    assert no_dir_cutoff(stale) and any(f"cutoff {slate}" in step for step in stale), stale


def test_finished_repair_refreshes_historical_cutoff_and_prints_review_id(run: Run) -> None:
    slate = run.slate_one("finding", ("local",))
    nudge = run.converge("finish", prose=True).stdout
    review = run.rereview(nudge)["slate"]
    run.find()
    run.converge("cutoff")
    finished = run.call("finish", route=CONVERGE)
    assert review in finished["next"] and "--review-slate" in finished["next"]
    slates = next(run.root.rglob(f"{slate}.jsonl")).parent
    before = run.ledger(slate)
    wrong = run.converge("fix-check", slate, "--dir", str(slates), "--claim", "F001",
                          "--outcome", "fail", "--evidence", "tests fail", code=2, prose=True)
    assert "omit --dir" in wrong.stderr
    assert run.ledger(slate) == before
    run.converge("fix-check", slate, "--claim", "F001", "--outcome", "pass",
                 "--review-slate", review, "--evidence", "tests pass")
    polled = run.main_poll()
    assert f"cutoff {slate}" in polled["next"]
    run.converge("cutoff", slate)
    idle = run.main_poll()
    assert idle["status"] == "idle" and idle["wait"] is False
    assert " init " not in idle["next"]
    assert run.call("status", slate, route=CONVERGE)["slate"] == slate
    assert run.call("converged", slate, route=CONVERGE)["converged"] is True


def test_named_init_without_standalone_options_uses_coordination(run: Run) -> None:
    run.call("init")
    opened = run.open("sample-review", "--lenses", "example")
    assert opened["slate"] == "sample-review"
    assert opened["participants"]
    assert run.call("status", "sample-review", route=CONVERGE)["slate"] == "sample-review"


def test_finish_skips_closed_assignment_bodies(run: Run, monkeypatch) -> None:
    # Check the readiness guard with real committed work.
    from bootgear_cli import coordination, coordination_store
    from converge import coordination_commands, ledger

    name = run.slate_one("finding", ())
    store = coordination.observe(coordination.Caller(run.root, "main-a", run.host, None))
    assert store and store.state["assignments"]
    active = coordination.active_slate(store)
    assert active
    slate = ledger.read(ledger.slate_path(store.path / "slates", name), name, workflow=active["workflow"])
    monkeypatch.setattr(coordination_store, "_read_ref", lambda *_: pytest.fail("read closed assignment"))
    assert not coordination_commands.finish_problems(store, active, slate)


def test_status_shows_finish_readiness_and_finish_refusal_gives_recovery(run: Run) -> None:
    run.slate_one("finding", (), cut=False)
    assert run.call("status", route=CONVERGE)["finish_ready"] is False
    refused = run.converge("finish", code=2, prose=True)
    assert "next:" in refused.stderr
    run.converge("cutoff")
    assert run.call("status", route=CONVERGE)["finish_ready"] is True
    run.converge("finish")


def test_rare_result_finishes_without_repair_or_choice_work(run: Run) -> None:
    slate = run.slate_one("finding", ("rare",))
    report = run.call("render", route=CONVERGE)
    assert report["fix_now"] == [] and report["choices"] == []
    assert report["claims"][0]["artifact_patch_eligible"] is False
    assert run.main_poll()["status"] == "done"
    finished = run.call("finish", route=CONVERGE)
    assert finished == {"slate": slate, "status": "finished"}
    idle = run.main_poll()
    assert idle["status"] == "idle" and idle["wait"] is False
    assert " init " not in idle["next"]


@pytest.mark.parametrize("fix_now", [False, True])
def test_original_requirement_rows_are_independent_and_unavailable_is_explicit(run: Run, fix_now: bool) -> None:
    run.call("init")
    opened = run.open("--lenses", "example", "--request", "Handle saved state. Handle live state.")
    for row in opened["participants"]:
        if row["seat"] in (SEATS if fix_now else ("finder", "r1")):
            run.call("join", row["invitation"], participant=row["seat"])
    body = {"requirements": {"quotes": ["Handle saved state.", "Handle live state."], "complete": True,
                              "results": {"C1": {"check": "saved-state CLI check", "result": "saved state accepted",
                                                 "pass": ["Q1"]}}}}
    before = run.ledger(opened["slate"])
    run.converge("review-check", "--input", "-", body=json.dumps(body), code=2)
    assert run.ledger(opened["slate"]) == before
    for fields in ({"as": "finder"}, {"event": "cutoff"}, {"seq": 1}, {"ts": "forged"}):
        run.converge("review-check", "--input", "-", participant="finder", body=json.dumps({**body, **fields}), code=2)
        assert run.ledger(opened["slate"]) == before
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps(body))
    run.find(("The sample loses a value.",) if fix_now else ())
    if fix_now:
        run.drain("r1", run.attack)
        run.drain("cutter", lambda assignment: run.rate(("local",), assignment))
        run.drain("finder", run.accept)
    run.converge("cutoff")
    assert not run.call("status", route=CONVERGE)["finish_ready"]
    refused = run.converge("finish", code=2, prose=True)
    assert "Handle live state." in refused.stderr
    bad: dict[str, Any] = {"requirements": {"quotes": ["Handle live state."], "results": {
        "C1": {"check": "live-state query", "result": "not run", "unchecked": {"Q1": {}}}}}}
    before = run.ledger(opened["slate"])
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps(bad), code=2)
    assert run.ledger(opened["slate"]) == before
    bad["requirements"]["results"]["C1"]["unchecked"]["Q1"] = {
        "mechanism": "live-state source", "diagnostic": "access denied"}
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps(bad))
    run.converge("review-check", "--input", "-", participant="r1", body=json.dumps({"requirements": {"comparison": {
        "inventory": run.call("review-check", "--show", participant="r1", route=CONVERGE)["requirements"]["inventory"],
        "missing": [],
        "check": "compare raw request and quoted rows", "result": "both requirements listed"}}}))
    run.converge("cutoff")
    report = run.call("render", route=CONVERGE)
    coverage = report["requirements"]
    assert coverage["passed"] == 1 and coverage["unchecked"] == 1
    assert coverage["results"]["C2"]["unchecked"]["Q2"]["diagnostic"] == "access denied"
    assert run.call("status", route=CONVERGE)["finish_ready"]
    prose = run.converge("finish", prose=True).stdout
    assert "Handle live state." in prose and "live-state source: access denied" in prose
    assert "each unchecked requirement quote and its reason" in prose
    assert ("FIX-NOW F001" in prose) == fix_now


def test_requirement_override_records_each_open_quote(run: Run) -> None:
    run.call("init")
    opened = run.open("--lenses", "example", "--request", "Handle saved state.")
    for row in opened["participants"]:
        if row["seat"] == "finder":
            run.call("join", row["invitation"], participant="finder")
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps({
        "requirements": {"quotes": ["Handle saved state."], "complete": True, "results": {}}}))
    run.find()
    run.converge("cutoff")
    before = run.ledger(opened["slate"])
    run.converge("finish", "--force", code=2)
    assert run.ledger(opened["slate"]) == before
    result = run.call("finish", "--force", "--reason", "human accepts the unchecked requirement", route=CONVERGE)
    assert result["override"]["reason"] == "human accepts the unchecked requirement"
    assert result["requirements"]["quotes"] == ["Handle saved state."]
    assert result["requirements"]["pending"] == ["Q1"]
    assert result["requirements"]["passed"] == 0
    directory = next(run.root.rglob(f"{opened['slate']}.jsonl")).parent
    assert run.call("gate", opened["slate"], "--dir", str(directory), route=CONVERGE)["ok"]


@pytest.mark.parametrize("rating,result", [("rare", "finding"), ("wide", "finding"), ("local", "finding")])
def test_failed_requirement_can_finish_a_revision_handoff(run: Run, rating: str, result: str) -> None:
    slate = run.slate_one("finding", (rating,), request="Handle state.")
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps({"requirements": {
        "complete": True, "quotes": ["Handle state."], "results": {
            "C1": {"check": "state probe", "result": "state lost", "fail": {"Q1": "F001"}}}}}))
    run.converge("review-check", "--input", "-", participant="r1", body=json.dumps({"requirements": {"comparison": {
        "inventory": run.call("review-check", "--show", participant="r1", route=CONVERGE)["requirements"]["inventory"],
        "missing": [], "check": "read request and inventory", "result": "all listed"}}}))
    run.converge("cutoff")
    assert run.call("status", route=CONVERGE)["claims"][0]["result"] == result
    assert run.call("status", route=CONVERGE)["requirements"]["failed"] == 1
    run.converge("finish")
    assert run.ledger(slate)


@pytest.mark.parametrize("mode,exact", [("both", "yes"), ("both", "no"), ("after", "no"), ("before", "late"), ("after", "stale")])
def test_patch_requirement_priority_and_finish(run: Run, mode: str, exact: str) -> None:
    """A failed broad quote stays visible even when its rare finding needs no repair."""
    quote = "Keep the saved value on retry." if exact == "yes" else "Handle state."
    extra = "Keep the saved value on retry."
    run.slate_one("finding", ("local",), review_pass=2, request=quote + " " + extra if exact == "stale" else quote)

    def evidence(actor, **fields):
        run.converge("review-check", "--input", "-", participant=actor, body=json.dumps({"requirements": fields}))

    def compare():
        inventory = run.call("review-check", "--show", participant="r1", route=CONVERGE)["requirements"]["inventory"]
        evidence("r1", comparison={"inventory": inventory, "missing": [], "check": "read request", "result": "all listed"})

    evidence("finder", complete=True, quotes=[quote], results={"C1": {"check": "save", "result": "kept", "pass": ["Q1"]}})
    compare()
    run.converge("cutoff")
    (run.tmp / "converge.yaml").write_text(CONFIG.replace("cut: after", f"cut: {mode}"))
    slate = run.rereview(run.converge("finish", prose=True).stdout)["slate"]
    run.find(("Retry drops the saved value.",))
    if exact == "late":
        # A finder can link a missed requirement after a rare cut.
        first = run.call("poll", participant="cutter")
        initial, = run.inputs(first, "cut")
        assert "exact" not in first["work"]["templates"]["cut"]["fields"]
        run.act("cutter", first, [{**initial, "impact": "wrong-output", "size": "rare", "reach": "normal",
                                   "evidence": dict.fromkeys(initial["evidence"], "rare retry")}])
        run.drain("finder", run.accept)
    evidence("finder", complete=True, affected=[quote], quotes=[quote],
             results={"C1": {"check": "retry", "result": "lost", "fail": {"Q1": "F001"}}})
    compare()
    if mode == "after":
        run.drain("r1", run.attack)
    if exact == "late":
        assert run.call("status", route=CONVERGE)["phase"] == "attack"
        run.drain("r1", run.attack)
    else:
        assignment = run.call("poll", participant="cutter")
        template = assignment["work"]["templates"]["cut"]
        assert "exact" in template["required"]
        assert quote in json.dumps(assignment["work"]["items"])
        action, = run.inputs(assignment, "cut")
        action.update(impact="wrong-output", size="rare", reach="normal",
                      evidence={angle: "retry loses a saved value" for angle in action["evidence"]})
        if mode == "after":
            action["difficulty"] = "cross-cutting"
        before = run.ledger(slate)
        refused = run.converge("act", "--input", "-", participant="cutter", code=2,
                               body=json.dumps({"assignment_id": assignment["assignment_id"], "actions": [action]}))
        assert "exact" in refused.stderr and before == run.ledger(slate)
        if exact == "stale":
            evidence("finder", quotes=[quote, extra], results={
                "C2": {"check": "recheck", "result": "only retry fails", "pass": ["Q1"], "fail": {"Q2": "F001"}}})
            compare()
        run.act("cutter", assignment, [{**action, "exact": "no" if exact == "stale" else exact}])
        offer = run.call("poll", participant="finder")
        assert "Retry drops the saved value." in json.dumps(offer["work"]["items"][0]["cuts"])
        prose = run.run("lookup", "work", offer["assignment_id"], participant="finder", prose=True).stdout
        assert quote in prose and "Retry drops the saved value." not in prose
        run.accept(offer)
        run.drain("finder", run.accept)
    if mode == "both" and exact == "yes":
        assert run.call("status", route=CONVERGE)["phase"] == "attack"
        run.drain("r1", run.attack)
        run.drain("cutter", lambda work: run.rate(("rare",), work))
        run.drain("finder", run.accept)
    run.converge("cutoff")
    status = run.call("status", route=CONVERGE)
    assert status["claims"][0]["result"] == ("follow-up" if exact == "no" else "finding")
    assert status["finish_ready"] and run.call("gate", route=CONVERGE)["ok"]
    report = run.call("render", route=CONVERGE)
    assert report["requirements"]["failed"] == 1
    assert any("F001" in row.get("fail", {}).values() for row in report["requirements"]["results"].values())
    assert quote in report["markdown"] and "F001" in report["markdown"]
    assert run.call("finish", route=CONVERGE)["status"] == "finished"


def test_cut_template_keeps_rare_out_of_population_choices(run: Run) -> None:
    run.call("init")
    opened = run.open("--lenses", "example")
    for row in opened["participants"]:
        if row["seat"] in SEATS:
            run.call("join", row["invitation"], participant=row["seat"])
    run.find(("The caller loses state.",))
    run.drain("r1", run.attack)
    work = run.call("poll", participant="cutter")
    template = work["work"]["templates"]["cut"]
    assert "size" not in template["choices"]
    assert template["formats"]["size"]["wrong-output"] == ["many", "one", "rare"]
    assert template["formats"]["size"]["other impacts"] == ["many", "one"]
    run.rate(("rare",), work)
    run.drain("finder", run.accept)
    run.converge("cutoff")
    assert run.call("finish", route=CONVERGE)["status"] == "finished"


def test_inventory_needs_another_existing_reader_and_retains_named_gaps(run: Run) -> None:
    run.call("init")
    opened = run.open("--lenses", "example", "--request", "Handle saved state. Handle live state.")
    for member in opened["participants"]:
        if member["seat"] in ("finder", "r1"):
            run.call("join", member["invitation"], participant=member["seat"])
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps({"requirements": {
        "complete": True, "quotes": ["Handle saved state."], "results": {
            "C1": {"check": "saved probe", "result": "passed", "pass": ["Q1"]}}}}))
    run.find()
    run.converge("cutoff")
    run.converge("finish", code=2)
    comparison = {"requirements": {"comparison": {
        "inventory": run.call("review-check", "--show", participant="r1", route=CONVERGE)["requirements"]["inventory"],
        "missing": ["Handle live state."],
                                                      "check": "read raw request against inventory", "result": "live state was missing"}}}
    before = run.ledger(opened["slate"])
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps(comparison), code=2)
    assert run.ledger(opened["slate"]) == before
    run.converge("review-check", "--input", "-", participant="r1", body=json.dumps(comparison))
    run.converge("cutoff")
    run.converge("finish", code=2)
    assert run.call("status", route=CONVERGE)["requirements"]["open"] == 1
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps({"requirements": {
        "quotes": ["Handle live state."], "results": {"C1": {"check": "live probe", "result": "passed", "pass": ["Q1"]}}}}))
    assignment = run.call("poll", participant="r1")
    assert assignment["work"]["requirements"]["quotes"] == ["Handle saved state.", "Handle live state."]
    assert "results" not in assignment["work"]["requirements"]
    schema = assignment["work"]["templates"]["review-check"]["formats"]["requirements"]["comparison"]
    assert set(schema) == {"inventory", "missing", "check", "result"}
    action = run.inputs(assignment, "review-check")[0]
    comparison["requirements"]["comparison"].update(
        inventory=assignment["work"]["requirements"]["inventory"], missing=[], result="all requirements listed")
    receipt = run.act("r1", assignment, [{**action, **comparison}])
    assert receipt["events"][0]["requirements"]["missing"] == 0
    run.converge("cutoff")
    assert run.call("finish", route=CONVERGE)["status"] == "finished"


@pytest.mark.parametrize("created_phase", ["find", "gap-hunt"])
def test_inventory_comparison_completes_across_phases_without_closing_the_gap_hunt(run: Run, created_phase: str) -> None:
    (run.tmp / "converge.yaml").write_text(CONFIG.replace("gap_hunt: false", "gap_hunt: true"))
    run.call("init")
    opened = run.open("--lenses", "example", "--request", "Keep the input.")
    for row in opened["participants"]:
        if row["seat"] in ("finder", "r1", "gap-hunter"):
            run.call("join", row["invitation"], participant=row["seat"])
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps({"requirements": {
        "complete": True, "quotes": ["Keep the input."], "results": {
            "C1": {"check": "run input", "result": "retained", "pass": ["Q1"]}}}}))
    if created_phase == "gap-hunt":
        run.find()
    assignment = run.call("poll", participant="r1")
    if created_phase == "find":
        run.find()
    value = run.inputs(assignment, "review-check")[0]
    value["requirements"] = {"comparison": {"missing": [], "check": "compare raw request", "result": "all outcomes listed"}}
    before = run.ledger(opened["slate"])
    run.run("complete", assignment["assignment_id"], "not checked yet", participant="r1", code=1)
    assert run.ledger(opened["slate"]) == before
    result = run.act("r1", assignment, [value])
    assert result["assignment"]["status"] == "complete"
    status = run.call("status", route=CONVERGE)
    assert status["requirements"]["inventory_compared"]
    assert not status["gap_hunt_done"]


def test_finder_assignment_can_file_a_failure_and_its_requirement_check_together(run: Run) -> None:
    run.call("init")
    opened = run.open("--lenses", "example", "--request", "Keep the input.")
    finder = next(row for row in opened["participants"] if row["seat"] == "finder")
    run.call("join", finder["invitation"], participant="finder")
    assignment = run.call("poll", participant="finder")
    assert assignment["work"]["request"]["text"] == "Keep the input."
    review = run.inputs(assignment, "review-check")[0]
    review["requirements"] = {"quotes": ["Keep the input."], "results": {
        "C1": {"check": "run input", "result": "lost", "fail": {"Q1": "actions[1]"}}}}
    file = run.inputs(assignment, "file")[0]
    file.update(angle="sample", origin="lens", loc="src/a.py:10", claim="The input is lost.",
                trigger="Read the input", evidence="a.py:10 drops the input", tier="traced")
    receipt = run.act("finder", assignment, [review, file], complete=False)
    assert receipt["events"][0]["requirements"]["results"] == 1
    assert "Keep the input." not in json.dumps(receipt)
    assert run.call("status", "--full", route=CONVERGE)["requirements"]["results"]["C1"]["fail"] == {"Q1": "F001"}


def test_changed_inventory_refuses_the_old_comparison_without_writing(run: Run) -> None:
    run.call("init")
    opened = run.open("--lenses", "example", "--request", "Keep input. Keep output.")
    for row in opened["participants"]:
        if row["seat"] in ("finder", "r1"):
            run.call("join", row["invitation"], participant=row["seat"])
    def check(quote: str) -> None:
        run.converge("review-check", "--input", "-", participant="finder", body=json.dumps({"requirements": {
            "complete": True, "quotes": [quote], "results": {
                "C1": {"check": "run probe", "result": "retained", "pass": ["Q1"]}}}}))

    check("Keep input.")
    assignment = run.call("poll", participant="r1")
    check("Keep output.")
    value = run.inputs(assignment, "review-check")[0]
    value["requirements"] = {"comparison": {"missing": [], "check": "compare raw request", "result": "all listed"}}
    before = run.ledger(opened["slate"])
    refused = run.converge("act", "--input", "-", participant="r1", body=json.dumps({
        "assignment_id": assignment["assignment_id"], "actions": [value]}), code=2)
    assert f"complete {assignment['assignment_id']}" in refused.stderr
    assert run.ledger(opened["slate"]) == before
    run.call("complete", assignment["assignment_id"], "inventory changed", participant="r1")
    assignment = run.call("poll", participant="r1")
    fresh = run.inputs(assignment, "review-check")[0]
    fresh["requirements"] = value["requirements"]
    run.act("r1", assignment, [fresh])
    assert run.call("status", route=CONVERGE)["requirements"]["inventory_compared"]


def test_requirement_shared_result_does_not_reach_another_reader(run: Run) -> None:
    (run.tmp / "converge.yaml").write_text(CONFIG.replace("gap_hunt: false", "gap_hunt: true"))
    run.call("init")
    opened = run.open("--lenses", "example", "--request", "Handle saved state. Handle live state.")
    for row in opened["participants"]:
        if row["seat"] in ("finder", "gap-hunter"):
            run.call("join", row["invitation"], participant=row["seat"])
    body = {"requirements": {"complete": True, "quotes": ["Handle saved state.", "Handle live state."],
                             "results": {"both-shapes": {"check": "two-shape CLI probe", "result": "private-result-marker",
                                                         "pass": ["Q1", "Q2"]}}}}
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps(body))
    assert run.ledger(opened["slate"]).decode().count("private-result-marker") == 1
    finder = run.call("poll", participant="finder")["work"]["requirements"]
    assert "results" not in finder and "request" not in finder
    run.find()
    delivery = run.call("poll", participant="gap-hunter")
    assert delivery["work"]["request"]["text"] == "Handle saved state. Handle live state."
    assert "results" not in delivery["work"]["requirements"]
    assert "--show" in delivery["work"]["requirements"]["read"]
    assert "private-result-marker" not in json.dumps(delivery)
    before = {path: path.read_bytes() for path in run.root.rglob("*.json*")}
    for seat in (":host", "finder", "gap-hunter"):
        for prose in (False, True):
            result = run.converge("review-check", "--show", participant=seat, prose=prose)
            assert ("Handle saved state. Handle live state." in result.stdout) == (seat == ":host")
            assert ("private-result-marker" in result.stdout) == (seat != "gap-hunter")
    spoofed = run.converge("review-check", "--show", "--as", "main", participant="gap-hunter")
    assert "private-result-marker" not in spoofed.stdout
    directory = next(run.root.rglob(f"{opened['slate']}.jsonl")).parent
    run.converge("review-check", opened["slate"], "--dir", str(directory), "--as", "main", "--show",
                 participant="gap-hunter", code=2)
    assert before == {path: path.read_bytes() for path in run.root.rglob("*.json*")}
    assert run.call("status", route=CONVERGE)["requirements"]["passed"] == 2


def test_second_finder_does_not_repeat_a_completed_inventory(run: Run) -> None:
    (run.tmp / "converge.yaml").write_text(CONFIG.replace("finder: 1", "finder: 2"))
    run.call("init")
    opened = run.open("--lenses", "example,other", "--request", "Keep input.")
    for row in opened["participants"]:
        if row["role"] == "finder":
            run.call("join", row["invitation"], participant=row["seat"])
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps({"requirements": {
        "complete": True, "quotes": ["Keep input."], "results": {
            "C1": {"check": "read", "result": "kept", "pass": ["Q1"]}}}}))
    summary = run.call("poll", participant="finder-2")["work"]["requirements"]
    assert "results" not in summary and "rule" not in summary


def test_inherited_passes_stay_private_to_their_original_finder(run: Run) -> None:
    source = run.slate_one("finding", ("local",), review_pass=2, request="Keep input.")
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps({"requirements": {
        "complete": True, "quotes": ["Keep input."], "results": {
            "C1": {"check": "private inherited probe", "result": "private-inherited-marker", "pass": ["Q1"]}}}}))
    run.converge("review-check", "--input", "-", participant="r1", body=json.dumps({"requirements": {
        "comparison": {
            "inventory": run.call("review-check", "--show", participant="r1", route=CONVERGE)["requirements"]["inventory"],
            "missing": [], "check": "read request", "result": "all listed"}}}))
    run.converge("cutoff")
    finished = run.converge("finish", prose=True).stdout
    (run.tmp / "converge.yaml").write_text(CONFIG.replace("gap_hunt: false", "gap_hunt: true"))
    opened = run.rereview(finished)
    assert any(row["seat"] == "gap-hunter" for row in opened["participants"])
    run.converge("review-check", "--input", "-", participant="finder",
                 body=json.dumps({"requirements": {"complete": True}}))
    finder_work = run.call("poll", participant="finder")
    assert "affected" in finder_work["work"]["requirements"]["template"]["requirements"]
    assert "private-inherited-marker" in json.dumps(finder_work)
    run.find()
    gap_work = run.call("poll", participant="gap-hunter")
    assert "private-inherited-marker" not in json.dumps(gap_work)
    assert source == run.call("status", "--full", route=CONVERGE)["requirements"]["previous"]["slate"]


@pytest.mark.parametrize("settled", [False, True])
def test_settled_conflicts_reach_coordinated_judges_without_reasoning(run: Run, settled: bool) -> None:
    context = {"conflicts": [{"id": "conflict-1", "quotes": ["Keep every message.", "Hide private messages."],
                              "input": "A private message arrives.", "chosen": "Hide private messages."}],
               "reduction_returned": False}
    settlement = run.tmp / "settlement.yaml"
    settlement.write_text(json.dumps({"review_context": context} if settled else {}))
    run.call("init")
    opened = run.open("--lenses", "example", "--settlement", str(settlement))
    for row in opened["participants"]:
        if row["seat"] in SEATS:
            run.call("join", row["invitation"], participant=row["seat"])
    finder = run.call("poll", participant="finder")["work"]
    assert "rule" in finder["templates"]["file"]["fields"]
    run.find(("An ordinary message is lost.",))
    refuter = run.call("poll", participant="r1")["work"]
    run.drain("r1", run.attack)
    assignment = run.call("poll", participant="cutter")
    cutter = assignment["work"]
    assert "file" not in refuter.get("templates", {}) and "file" not in cutter.get("templates", {})
    for work in (finder, refuter, cutter):
        assert bool(work.get("conflict_rule")) == settled
        if settled:
            assert work["review_context"] == context
    if run.host in {"codex", "pi"}:
        assert cutter["model_rule"]
    run.rate(("wide",), assignment)
    run.drain("finder", run.accept)
    run.converge("cutoff")
    run.converge("finish")


@pytest.mark.parametrize("source_pass,full_scope", [(1, False), (2, True), (2, False)])
def test_repair_relation_preserves_full_scope_findings_and_strict_patch_checks(run: Run, source_pass: int, full_scope: bool) -> None:
    source = run.slate_one("finding", ("local",), review_pass=source_pass)
    review = run.rereview(run.converge("finish", prose=True).stdout, full_scope=full_scope)["slate"]
    text = "The unrelated route loses a value."
    run.find((text,))
    run.drain("r1", run.attack)
    run.drain("cutter", lambda assignment: run.rate(("wide",), assignment))
    run.drain("finder", run.accept)
    run.converge("cutoff")
    check = ("fix-check", source, "--claim", "F001", "--outcome", "pass", "--review-slate", review,
             "--evidence", "repair test passed")
    refused = run.converge(*check, code=2)
    if source_pass == 1 or full_scope:
        assert "review-check" in _problems(refused)[-1]
        assert "revert" not in _problems(refused)[-1]
    evidence = {"repairs": [{"source": source, "claim": "F001", "check": "compare repair and unchanged route",
                              "result": "the unchanged route has an independent finding", "findings": {
                                  "F001": {"relation": "unknown", "finding_text": text,
                                           "evidence": "read the original source and both snapshots"}}}]}
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps(evidence))
    run.converge("cutoff")
    run.converge(*check, code=2)
    evidence["repairs"][0]["findings"]["F001"]["relation"] = "unrelated"
    before = run.ledger(review)
    run.converge("review-check", "--input", "-", body=json.dumps(evidence), code=2)
    assert run.ledger(review) == before
    run.converge("review-check", "--input", "-", participant="finder", body=json.dumps(evidence))
    run.converge("cutoff")
    run.converge(*check, code=2 if source_pass == 2 and not full_scope else 0)
    current = run.call("status", route=CONVERGE)
    assert current["claims"][0]["result"] == "finding"
