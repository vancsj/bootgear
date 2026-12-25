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
from coordination_test_support import assignment_actions
from test_effort import patch

from conftest import GEAR, REPO_ROOT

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
        self.project = tmp_path / "project"
        self.project.mkdir()
        for argv in (("init", "-q"), ("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                                      "--allow-empty", "-m", "base")):
            subprocess.run(["git", "-C", str(self.project), *argv], check=True)
        (tmp_path / "angles.yaml").write_text(ANGLES)
        (tmp_path / "converge.yaml").write_text(CONFIG)
        self.tmp = tmp_path

    def run(self, *argv: str, participant: str = ":host", route: tuple[str, ...] = CLI,
            body: str = "", code: int = 0, prose: bool = False) -> subprocess.CompletedProcess[str]:
        env = {key: value for key, value in os.environ.items()
               if key not in ("BOOTGEAR_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID")}
        env.update(BOOTGEAR_COORDINATION_DIR=str(self.root), BOOTGEAR_COORDINATION_PARTICIPANT=participant)
        env["CODEX_SESSION_ID" if self.host == "codex" else "CLAUDE_CODE_SESSION_ID"] = "main-a"
        result = subprocess.run([str(GEAR), "--root", str(REPO_ROOT), "--host", self.host, *route, *argv,
                                 "--prose" if prose else "--json"],
                                env=env, input=body, text=True, capture_output=True, timeout=60, check=False)
        assert result.returncode == code, (argv, result.stdout, result.stderr)
        return result

    def call(self, *argv: str, **kwargs: Any) -> Any:
        return json.loads(self.run(*argv, **kwargs).stdout)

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
            local = ratings[int(value["claim"][1:]) - 1] == "local"
            fix = ({"difficulty": "local", "patch": patch(lines=4), "callers": "none", "migration": "none"}
                   if local else {"difficulty": "cross-cutting", "choice": "patch the caller or move the check"})
            actions.append({**value, "impact": "wrong-output", "size": "one", "reach": "normal", **fix,
                            "evidence": {angle: "a.py:10 shows it" for angle in value["evidence"]}})
        self.act("cutter", assignment, actions)

    def accept(self, assignment: dict[str, Any]) -> None:
        self.act("finder", assignment, self.inputs(assignment, "accept"))

    def slate_one(self, mode: str, ratings: tuple[str, ...], *, cut: bool = True) -> str:
        """Open slate 1 with one claim per rating, `local` for a fix-now patch and `wide` for any
        other result, and run it to the cutoff (`cut=False`: stop before `cutoff`). Returns the slate ID."""
        self.call("init")
        opened = self.open("--mode", mode, "--lenses", "example", "--snapshot", "--pass", "1")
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

    def rereview(self, text: str) -> dict[str, Any]:
        """Run the `init` command that the text prints; it opens the patch-only slate."""
        command = re.search(r"converge init (--lenses \S+ --snapshot --pass \d+ --since \S+)", text)
        assert command, text
        opened = self.open(*shlex.split(command.group(1)))
        for row in opened["participants"]:
            if row.get("invitation"):
                self.call("join", row["invitation"], participant=row["seat"])
        return opened


@pytest.fixture(params=["claude", "codex"])
def run(request: pytest.FixtureRequest, tmp_path: Path) -> Run:
    return Run(tmp_path, request.param)


def _last(text: str) -> str:
    return text.strip().splitlines()[-1]


def _problems(result: subprocess.CompletedProcess[str]) -> list[str]:
    error = json.loads(result.stderr)["error"]
    return [*(item for group in error["problems"] for item in group["items"]), error["next"]]


def test_a_fix_now_claim_does_not_block_finish(run: Run) -> None:
    run.slate_one("finding", ("local",))
    assert run.main_poll()["status"] == "done"
    assert run.call("finish", route=CONVERGE)["status"] == "finished"


@pytest.mark.parametrize("mode", ["finding", "both"])
def test_finish_names_the_fix_now_claims_and_the_rereview(run: Run, mode: str) -> None:
    slate = run.slate_one(mode, ("local", "wide"))
    prose = run.converge("finish", prose=True).stdout
    lines = prose.splitlines()
    assert lines[0] == f"FINISHED {slate}"
    assert lines[-2] == "FIX-NOW F001"
    last = lines[-1]
    assert last.startswith("next: ")
    assert f"init --lenses example --snapshot --pass 2 --since {slate}" in last
    assert f"fix-check {slate}" in last
    assert "claims" not in last.split("--lenses")[1].split()[0]
    assert run.rereview(prose)["slate"] != slate


def test_finish_json_names_the_fix_now_claims(run: Run) -> None:
    slate = run.slate_one("both", ("local", "wide"))
    result = run.call("finish", route=CONVERGE)
    assert result["fix_now"] == ["F001"]
    assert result["status"] == "finished"
    assert f"init --lenses example --snapshot --pass 2 --since {slate}" in result["next"]
    assert f"fix-check {slate}" in result["next"]


def test_finish_names_every_fix_now_claim(run: Run) -> None:
    run.slate_one("finding", ("local", "local"))
    assert run.converge("finish", prose=True).stdout.splitlines()[-2] == "FIX-NOW F001 F002"


def test_finish_json_lists_every_fix_now_claim(run: Run) -> None:
    run.slate_one("finding", ("local", "local"))
    assert run.call("finish", route=CONVERGE)["fix_now"] == ["F001", "F002"]


def test_finish_without_a_fix_now_claim_prints_only_finished(run: Run) -> None:
    slate = run.slate_one("finding", ("wide",))
    assert run.converge("finish", prose=True).stdout == f"FINISHED {slate}\n"


def test_finish_json_without_a_fix_now_claim_has_no_nudge(run: Run) -> None:
    slate = run.slate_one("finding", ("wide",))
    assert run.call("finish", route=CONVERGE) == {"slate": slate, "status": "finished"}


def test_fix_check_pass_waits_for_the_patch_review_cutoff(run: Run) -> None:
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

    run.find()
    run.converge("cutoff")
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


def test_fix_check_help_example_has_no_dir(run: Run) -> None:
    example = next(line for line in run.converge("fix-check", "--help", prose=True).stdout.splitlines()
                   if "fix-check" in line and "--claim" in line)
    assert "--dir" not in example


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


def test_fix_check_pass_refused_for_a_review_slate_finding_prints_no_dir(run: Run) -> None:
    slate = run.slate_one("finding", ("local",))
    review = run.rereview(run.converge("finish", prose=True).stdout)
    run.find(("The sample loses value 1.",))
    run.drain("r1", run.attack)
    run.drain("cutter", lambda assignment: run.rate(("wide",), assignment))
    run.drain("finder", run.accept)
    run.converge("cutoff")
    before = run.ledger(slate)
    refused = run.converge("fix-check", slate, "--claim", "F001", "--outcome", "pass", "--evidence", "tests pass",
                           code=2)
    assert any(f"slate {review['slate']!r} holds findings" in text for text in _problems(refused)), _problems(refused)
    assert not [text for text in _problems(refused) if "--dir" in text], _problems(refused)
    assert run.ledger(slate) == before
