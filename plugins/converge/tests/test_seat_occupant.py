"""Seat output names each joined seat's occupant, through the coordinated Gear commands."""
from __future__ import annotations

import json
import os
import subprocess

import pytest
from coordination_test_support import assignment_actions

from conftest import GEAR, REPO_ROOT

REPO = REPO_ROOT
CONVERGE = ("converge", "converge")
ANGLES = "- {id: sample, tag: find, tell: sample tell, asks: sample question}\n"
CONFIG = "parallelism: {finder: 1, r1: 1, r2: 1, max_workers: 3}\n"
SETTLEMENT = ("converge_seats: {r2: advisor}\n"
              "advisor_roles:\n  roles: [refuter, gap-hunter]\n  brief: Act as r2.\n  startup: direct\n")


@pytest.fixture(params=[("claude", "codex"), ("codex", "claude"), ("pi", "claude"), ("pi", "codex")])
def seats(request, tmp_path):
    main_host, other_host = request.param
    root = tmp_path / "coordination"
    (tmp_path / "angles.yaml").write_text(ANGLES)
    (tmp_path / "converge.yaml").write_text(CONFIG)
    (tmp_path / "settlement.yaml").write_text(SETTLEMENT)

    def call(session, *argv, participant=None, route=("cli", "coordination"), prose=False, body=""):
        host = other_host if session.startswith("other") else main_host
        env = dict(os.environ, BOOTGEAR_COORDINATION_DIR=str(root),
                   BOOTGEAR_COORDINATION_PARTICIPANT=participant or ":host")
        for name in ("BOOTGEAR_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID",
                     "PI_SESSION_ID", "BOOTGEAR_COORDINATION_ROOT_SESSION_ID"):
            env.pop(name, None)
        if host == "pi":
            env["PI_SESSION_ID"] = participant or session
            env["BOOTGEAR_COORDINATION_ROOT_SESSION_ID"] = session
        else:
            env["CODEX_SESSION_ID" if host == "codex" else "CLAUDE_CODE_SESSION_ID"] = session
        result = subprocess.run([str(GEAR), "--root", str(REPO), "--host", host, *route, *argv,
                                 "--prose" if prose else "--json"],
                                env=env, input=body, text=True, capture_output=True, timeout=30, check=False)
        assert result.returncode == 0, result.stderr
        return result.stdout if prose else json.loads(result.stdout)

    def init(**kwargs):
        return call("main-a", "init", "--lenses", "example", "--angles", str(tmp_path / "angles.yaml"),
                    "--config", str(tmp_path / "converge.yaml"),
                    "--settlement", str(tmp_path / "settlement.yaml"), route=CONVERGE, **kwargs)

    return call, init, main_host, other_host


def _lines(prose, prefix):
    return {line.split()[1]: line for line in prose.splitlines() if line.startswith(prefix + " ")}


def _occupant(line):
    return next(word for word in line.split() if word.startswith("occupant="))


def _finish_finder(call, assignment):
    coverage = next(row["input"] for row in assignment_actions(assignment)
                    if row["input"]["action"] == "find-run")
    coverage.update(tell="Read sample", searches="Read sources", positive_control="Read control", result="none")
    batch = {"assignment_id": assignment["assignment_id"], "actions": [coverage]}
    call("main-a", "act", "--input", "-", body=json.dumps(batch), participant="finder-agent", route=CONVERGE)


def _seat_occupants(prose):
    return {line.split()[1].removeprefix("seat="): _occupant(line) for line in prose.splitlines()
            if line.startswith("SEAT ")}


def _join_and_finish_first_slate(call, opened):
    finder = next(row for row in opened["participants"] if row["seat"] == "finder")
    call("main-a", "join", finder["invitation"], participant="finder-agent")
    _finish_finder(call, call("main-a", "poll", participant="finder-agent"))
    ready = {row["seat"]: row for row in call("main-a", "status", route=CONVERGE)["ready"]}
    call("other-a", "join", ready["gap-hunter"]["invitation"])
    gap = call("other-a", "poll")
    call("other-a", "complete", gap["assignment_id"])
    call("main-a", "cutoff", route=CONVERGE)
    call("main-a", "finish", route=CONVERGE)


def test_status_names_the_occupant_of_each_ready_seat(seats):
    call, init, main_host, other_host = seats
    call("main-a", "init")
    opened = init()
    ready = {row["seat"]: row for row in call("main-a", "status", route=CONVERGE)["ready"]}
    assert ready["finder"]["occupant"] is None
    prose = call("main-a", "status", route=CONVERGE, prose=True)
    assert _occupant(_lines(prose, "READY")["finder"]) == "occupant=none"

    finder = next(row for row in opened["participants"] if row["seat"] == "finder")
    call("main-a", "join", finder["invitation"], participant="finder-agent")
    ready = {row["seat"]: row for row in call("main-a", "status", route=CONVERGE)["ready"]}
    assert ready["finder"]["occupant"] == {"host": main_host, "shared_host_id": "main-a",
                                           "participant": "finder-agent"}
    prose = call("main-a", "status", route=CONVERGE, prose=True)
    assert _occupant(_lines(prose, "READY")["finder"]) == f"occupant={main_host}/main-a/finder-agent"

    _finish_finder(call, call("main-a", "poll", participant="finder-agent"))
    ready = {row["seat"]: row for row in call("main-a", "status", route=CONVERGE)["ready"]}
    assert ready["gap-hunter"]["occupant"] is None
    call("other-a", "join", ready["gap-hunter"]["invitation"])
    ready = {row["seat"]: row for row in call("main-a", "status", route=CONVERGE)["ready"]}
    assert ready["gap-hunter"]["occupant"] == {"host": other_host, "shared_host_id": "other-a", "participant": None}
    prose = call("main-a", "status", route=CONVERGE, prose=True)
    assert _occupant(_lines(prose, "READY")["gap-hunter"]) == f"occupant={other_host}/other-a/none"


@pytest.mark.parametrize("prose", [False, True])
@pytest.mark.parametrize("joined", [pytest.param(False, id="unjoined"), pytest.param(True, id="joined")])
def test_init_names_the_occupant_of_a_joined_seat(seats, prose, joined):
    call, init, _main_host, other_host = seats
    call("main-a", "init")
    if not joined:
        if prose:
            assert _seat_occupants(init(prose=True)) == {seat: "occupant=none" for seat in ("finder", "r1", "r2", "gap-hunter", "cutter")}
        else:
            assert all(row["occupant"] is None for row in init()["participants"])
        return
    _join_and_finish_first_slate(call, init())
    advisor = f"{other_host}/other-a/none"
    if prose:
        occupants = _seat_occupants(init(prose=True))
        assert occupants == {"finder": "occupant=none", "r1": "occupant=none", "r2": "occupant=none",
                             "gap-hunter": f"occupant={advisor}", "cutter": "occupant=none"}
    else:
        members = {row["seat"]: row for row in init()["participants"]}
        assert members["finder"]["occupant"] is None
        assert members["gap-hunter"]["occupant"] == {"host": other_host, "shared_host_id": "other-a",
                                             "participant": None}
        assert members["r1"]["occupant"] is None
