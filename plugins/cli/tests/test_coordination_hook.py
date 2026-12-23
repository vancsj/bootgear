from __future__ import annotations

import json
import os
import shlex
import subprocess
from typing import Any
from uuid import uuid4

import pytest

from .gear_test_support import GEAR, REPO
from .test_coordination import _coordination_event, coordination
from .test_poll_reporting import ANGLE_NAMES, LENS_NAMES, _crowded_finder

pytestmark = pytest.mark.real_gear

__all__ = ["coordination"]


@pytest.fixture(autouse=True)
def isolated_coordination_events(tmp_path, monkeypatch):
    monkeypatch.setenv("BOOTGEAR_COORDINATION_DIR", str(tmp_path / "coordination"))
    monkeypatch.setenv("BOOTGEAR_SESSION_ID", "hook-fixture")


def _hook(host: str, command: str, participant: str | None = None, *,
          env: dict[str, str] | None = None) -> dict[str, Any]:
    environment = env if env is not None else dict(os.environ)
    event: dict[str, Any] = {"session_id": environment["BOOTGEAR_SESSION_ID"],
                             "cwd": str(REPO), "hook_event_name": "PreToolUse",
                             "tool_name": "Bash", "tool_use_id": f"call-{uuid4().hex}",
                             "tool_input": {"command": command}}
    if participant is not None:
        event["agent_id"] = participant
    result = subprocess.run(
        [str(GEAR), "--root", str(REPO), "--host", host, "cli", "coordination-hook"],
        input=json.dumps(event), env=environment, text=True, capture_output=True, timeout=15, check=True,
    )
    return json.loads(result.stdout).get("hookSpecificOutput", {}) if result.stdout else {}


def _run_native(tmp_path, host, args):
    store = tmp_path / "coordination"
    env = dict(os.environ, BOOTGEAR_COORDINATION_DIR=str(store), BOOTGEAR_SESSION_ID=f"help-{host}")
    command = shlex.join([str(GEAR), "--host", host, *args])
    decision = _hook(host, command, "native", env=env)
    assert decision.get("permissionDecision") == "allow", decision
    result = subprocess.run(["bash", "-c", decision["updatedInput"]["command"]], env=env, text=True,
                            capture_output=True, timeout=15, check=False)
    assert not store.exists()
    return result


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("args,usage", [
    (["cli", "coordination", "--help"], "cli coordination"),
    (["cli", "coordination", "reserve", "-h"], "cli coordination reserve"),
    (["cli", "coordination", "poll", "--help"], "cli coordination poll"),
    (["converge", "converge", "--help"], "converge converge"),
    (["converge", "converge", "status", "--help"], "converge converge status"),
    (["converge", "converge", "status", "review-old", "--dir", ".", "-h"], "converge converge status"),
    (["converge", "converge", "act", "--help"], "converge converge act"),
])
def test_native_help_reaches_public_parser(tmp_path, host, args, usage):
    result = _run_native(tmp_path, host, args)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("usage:")
    assert usage in result.stdout


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("args,hint", [("act --help", True), ("act --input action.json --json", True),
                                       ("typo --help", False)])
def test_native_invalid_coordination_command_reaches_public_parser(tmp_path, host, args, hint):
    result = _run_native(tmp_path, host, ["cli", "coordination", *args.split()])
    assert result.returncode == 2
    message = json.loads(result.stderr)["error"]["message"] if "--json" in args else result.stderr
    assert f"invalid choice: {args.split()[0]!r}" in message
    assert ("converge converge act --input" in message) == hint


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("argument", ['"$(< /tmp/invitation)"', '"`cat /tmp/invitation`"'])
def test_native_join_refuses_shell_substitution(host, argument, tmp_path, monkeypatch):
    store = tmp_path / "coordination"
    monkeypatch.setenv("BOOTGEAR_COORDINATION_DIR", str(store))
    gear = shlex.join([str(GEAR), "--host", host, "cli", "coordination"])

    decision = _hook(host, f"{gear} join {argument}", "native")

    assert decision["permissionDecision"] == "deny"
    assert "shell substitution" in decision["permissionDecisionReason"]
    assert "join <owner>/<key>" in decision["permissionDecisionReason"]
    assert "separate Bash call" in decision["permissionDecisionReason"]
    assert "updatedInput" not in decision
    assert not store.exists()


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("form", ["plain", "options", "cwd"])
def test_native_hook_binds_public_gear_forms(tmp_path, host, form):
    env = dict(os.environ, BOOTGEAR_COORDINATION_DIR=str(tmp_path / "coordination"),
               BOOTGEAR_SESSION_ID=f"hook-{host}")
    env.pop("BOOTGEAR_COORDINATION_PARTICIPANT", None)
    gear = shlex.join([str(GEAR), "--host", host, "cli", "coordination"])

    def run(command):
        result = subprocess.run(["bash", "-c", command], env=env, text=True, capture_output=True,
                                timeout=15, check=True)
        return json.loads(result.stdout)

    main = _hook(host, f"{gear} init --json", env=env)
    assert main["permissionDecision"] == "allow"
    run(main["updatedInput"]["command"])
    reserve = _hook(host, f"{gear} reserve worker finder --json", env=env)
    invitation = run(reserve["updatedInput"]["command"])["invitation"]

    prefix = ""
    if form == "options":
        gear = shlex.join([str(GEAR), f"--host={host}", "--root", str(REPO), "--json",
                          "cli", "coordination"])
    if form == "cwd":
        directory = tmp_path / "worker directory"
        directory.mkdir()
        prefix = f"cd -- {shlex.quote(str(directory))} && "
    worker = _hook(host, f"{prefix}{gear} join {shlex.quote(invitation)} --json", "native", env=env)
    assert worker.get("permissionDecision") == "allow", worker
    assert run(worker["updatedInput"]["command"])["seat"] == "worker"

    blocked = _hook(host, f"{prefix}{gear} reserve unexpected finder", "native", env=env)
    assert blocked["permissionDecision"] == "deny"
    assert _hook(host, f"true && {gear} reserve unexpected finder", "native", env=env) == {}
    assert _hook(host, f"cd /tmp '&&' {gear} poll", "native", env=env) == {}
    other = shlex.join([str(GEAR), "--root", str(tmp_path / "other root"),
                       "cli", "coordination", "poll"])
    assert _hook(host, other, "native", env=env) == {}


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_native_replacement_joins_with_the_returned_command(tmp_path, host):
    env = dict(os.environ, BOOTGEAR_COORDINATION_DIR=str(tmp_path / "coordination"),
               BOOTGEAR_SESSION_ID=f"handoff-{host}")
    gear = shlex.join([str(GEAR), "--host", host])
    coordination = f"{gear} cli coordination"

    def call(command, participant=None):
        decision = _hook(host, f"{command} --json", participant, env=env)
        assert decision["permissionDecision"] == "allow", decision
        result = subprocess.run(["bash", "-c", decision["updatedInput"]["command"]], env=env,
                                text=True, capture_output=True, timeout=15, check=True)
        return json.loads(result.stdout)

    call(f"{coordination} init")
    opened = call(f"{gear} converge converge init --lenses correctness --refuters 1")
    original = next(row for row in opened["participants"] if row["seat"] == "r1")
    call(f"{coordination} join {original['invitation']}", "original")
    call(f"{coordination} release r1")

    replacement = call(f"{coordination} replace r1")
    assert replacement["invitation"] != original["invitation"]
    assert "join_command" in replacement["next"]
    join_command = replacement["join_command"]
    assert shlex.split(join_command)[1:] == ["--host", host, "cli", "coordination", "join", replacement["invitation"]]
    joined = call(join_command, "replacement")
    assert (joined["status"], joined["seat"]) == ("joined", "r1")


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("args", ["cli coordination init", "cli coordination replace worker",
                                  "cli coordination release worker", "cli coordination reserve -- --help finder",
                                  "converge converge status", "converge converge status -- --help",
                                  "converge converge cutoff"])
def test_native_main_controls_remain_denied(host, args):
    command = shlex.join([str(GEAR), "--host", host, *args.split()])
    assert _hook(host, command, "native")["permissionDecision"] == "deny"


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_uninitialized_session_has_no_coordination_warning(host):
    result = subprocess.run(
        [str(GEAR), "--root", str(REPO), "--host", host, "cli", "coordination-hook"],
        input=json.dumps({"session_id": "hook-fixture", "hook_event_name": "PostToolUse",
                          "tool_name": "Bash", "tool_input": {"command": "true"}}),
        text=True, capture_output=True, timeout=15, check=True,
    )
    assert result.stdout == ""
    assert result.stderr == ""


def test_stop_note_groups_owed_work_and_keeps_assignment_and_message_subjects(coordination):
    root, call, host = coordination
    assignment_id, _ = _crowded_finder(call, root)
    reason = _coordination_event(root, host, "Stop", stop_hook_active=False)["reason"]
    [owes] = [line for line in reason.splitlines() if line.startswith("seat: finder liveness")]
    subjects = call("main-a", "poll")["blocked"][0]["subjects"]
    for action in ("file", "find-run", "angle-na"):
        assert f"{action} x{sum(s.startswith(action + ' ') for s in subjects)}" in owes
    assert f"{assignment_id}: Check the normal caller" in owes
    assert "m1: unread assignment; m2: unread message" in owes
    for name in (*LENS_NAMES, *ANGLE_NAMES):
        assert name not in reason
    assert any(" angle " in subject for subject in
               call("main-a", "poll")["blocked"][0]["subjects"])


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_abort_hook_binds_main_and_refuses_native_workflow_mutation(host, tmp_path):
    """test-standard R004/R006: the public abort route retains main authorization."""
    env = dict(os.environ, BOOTGEAR_COORDINATION_DIR=str(tmp_path / "coordination"),
               BOOTGEAR_SESSION_ID=f"abort-{host}")
    env.pop("BOOTGEAR_COORDINATION_PARTICIPANT", None)
    prefix = [str(GEAR), "--host", host]

    def run(route):
        decision = _hook(host, shlex.join([*prefix, *route, "--json"]), env=env)
        assert decision.get("permissionDecision") == "allow", decision
        output = subprocess.run(["bash", "-c", decision["updatedInput"]["command"]], env=env,
                                text=True, capture_output=True, timeout=15, check=True)
        return json.loads(output.stdout)

    run(["cli", "coordination", "init"])
    opened = run(["converge", "converge", "init", "--lenses", "example", "--refuters", "1"])
    route = ["converge", "converge", "abort", opened["slate"], "--reason", "Stop this visit"]
    refused = _hook(host, shlex.join([*prefix, *route]), "finder", env=env)
    assert refused["permissionDecision"] == "deny"
    assert "main" in refused["permissionDecisionReason"]
    assert run(route)["status"] == "aborted"
