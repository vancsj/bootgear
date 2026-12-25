"""Run all three native adapters with isolated ledgers and a deterministic clock."""
import json
import os
import subprocess
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
CLI = PLUGIN.parent / "cli" / "src"
RUN = "import sys,runpy; from ledgerlib import nudge; instant=float(sys.argv[2]); nudge.time.time=lambda:instant; sys.argv=[sys.argv[1]]; runpy.run_path(sys.argv[0],run_name='__main__')"


@pytest.fixture(params=[("claude", "nudge.py"), ("codex", "codex_nudge.py"), ("pi", "pi_nudge.py")])
def hook(request, tmp_path):
    host, script = request.param
    shared = tmp_path / "shared"
    subprocess.run(["git", "init", "-q", str(shared)], check=True)
    env = {**os.environ, "HOME": str(tmp_path), "LEDGER_ROOT": str(shared),
           "LEDGER_LOCAL_ROOT": str(tmp_path / "local"), "LEDGER_DEPUTY_ROOT": str(tmp_path / "deputy"),
           "PYTHONPATH": os.pathsep.join([str(CLI), str(PLUGIN / "scripts")])}

    def invoke(now=1000, tool="Read", inputs=None, **extra):
        payload = {"session_id": "fixture-session", "cwd": str(tmp_path),
                   "hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_input": {} if inputs is None else inputs, **extra}
        result = subprocess.run([sys.executable, "-c", RUN, str(PLUGIN / "hooks" / script), str(now)],
            input=json.dumps(payload), capture_output=True, text=True, env=env, cwd=tmp_path, check=False)
        assert result.returncode == 0, result.stderr
        output = json.loads(result.stdout) if result.stdout.strip() else {}
        if host == "pi" and output:
            assert set(output) == {"kind", "content"} and output["kind"] == "add_context"
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": output["content"]}}
        return output
    return host, invoke, tmp_path, env


def context(output):
    assert set(output) == {"hookSpecificOutput"}
    envelope = output["hookSpecificOutput"]
    assert set(envelope) == {"hookEventName", "additionalContext"}
    assert envelope["hookEventName"] == "PreToolUse"
    return envelope["additionalContext"]


@pytest.mark.parametrize("read_tool,inputs", [
    pytest.param("Read", {}, id="native-read"),
    pytest.param("mcp__fixture__search_fixture", {}, id="failed-non-shell-search"),
])
def test_real_adapter_timing_lookup_and_combined_delivery(hook, read_tool, inputs):
    _, invoke, root, _ = hook
    assert invoke(tool=read_tool, inputs=inputs) == {}
    assert invoke(1001, tool=read_tool, inputs=inputs) == {}
    assert invoke(1299.999, tool=read_tool, inputs=inputs) == {}
    assert "resolve" in context(invoke(1300, tool=read_tool, inputs=inputs))
    assert invoke(2160, "Bash", {"command": "gear memory-ledger ledger resolve q --in missing"}) == {}
    assert "whole session" in context(invoke(2260, "Write"))
    assert "resolve" in context(invoke(2460, tool=read_tool, inputs=inputs))
    combined = context(invoke(3520, tool=read_tool, inputs=inputs))
    assert "resolve" in combined and "whole session" in combined
    states = list((root / ".memory-ledger/.nudge-state").glob("*.json"))
    assert len(states) == 1
    assert json.loads(states[0].read_text()) == {"query_last": 3520, "record_last": 3520}


@pytest.mark.parametrize("first_tool", ["Read", "Write"])
def test_first_query_comes_300_seconds_after_first_event(hook, first_tool):
    _, invoke, _, _ = hook
    assert invoke(tool=first_tool) == {}
    assert invoke(1299.999) == {}
    assert "resolve" in context(invoke(1300))


def test_saved_actor_paths_and_native_ids_are_separate(hook):
    _, invoke, _, _ = hook
    assert invoke(transcript_path="root.jsonl") == {}
    assert invoke(transcript_path="review.jsonl") == {}
    assert context(invoke(1300, transcript_path="root.jsonl"))
    assert context(invoke(1300, transcript_path="review.jsonl"))
    assert invoke(1301, transcript_path="root.jsonl") == {}
    assert invoke(agent_id="child", transcript_path="child.jsonl") == {}
    assert context(invoke(1300, agent_id="child", transcript_path="another.jsonl"))
    assert invoke(1301, agent_id="child", transcript_path="child.jsonl") == {}


def test_completion_compaction_and_prompt_callbacks_do_not_advance(hook):
    _, invoke, root, _ = hook
    invoke()
    states = {path: path.read_bytes() for path in root.rglob("*.json")}
    for event in ("PostToolUse", "PostToolUseFailure", "SessionStart", "PreCompact", "UserPromptSubmit"):
        assert invoke(9000, hook_event_name=event) == {}
        assert all(path.read_bytes() == value for path, value in states.items())
    assert "whole session" in context(invoke(2260))


def test_multiple_processes_emit_due_messages_once(hook):
    _, invoke, root, _ = hook
    invoke(tool="Write")
    with ThreadPoolExecutor(max_workers=4) as pool:
        outputs = list(pool.map(lambda _: invoke(2260), range(4)))
    assert sum(bool(output) for output in outputs) == 1
    states = list((root / ".memory-ledger/.nudge-state").glob("*.json"))
    assert len(states) == 1
    assert json.loads(states[0].read_text()) == {"query_last": 2260, "record_last": 2260}


def test_registration_observes_only_pretooluse(hook):
    host, _, _, _ = hook
    if host == "pi":
        registered = tomllib.loads((PLUGIN / "gear.toml").read_text())["pi"]["events"]
        assert registered == {"PreToolUse": [["pi-hook"]]}
        return
    name = "hooks.json" if host == "claude" else "codex-hooks.json"
    hooks = json.loads((PLUGIN / "hooks" / name).read_text())["hooks"]
    assert set(hooks) == {"PreToolUse"}
    assert hooks["PreToolUse"][0]["matcher"] == ".*"


def test_unconfigured_status_and_silent_lookup(hook):
    host, invoke, root, env = hook
    env["LEDGER_ROOT"] = str(root / "absent")
    assert invoke(tool="Bash", inputs={"command": "gear memory-ledger ledger resolve q"}) == {}
    output = invoke()
    if host == "codex":
        assert output == {"systemMessage": "memory-ledger: unconfigured"}
    else:
        assert context(output) == "memory-ledger: unconfigured"
    assert not (root / ".memory-ledger" / ".nudge-state").exists()
