"""Shared timer behavior for host-emitted tool attempts."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ledgerlib import nudge


@pytest.fixture(params=["claude", "codex", "pi"])
def actor(request, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(nudge, "capability_status", lambda _: "configured")
    return {"session_id": "root-session", "cwd": str(tmp_path), "host": request.param}


def call(actor, now, tool="Read", inputs=None, **extra):
    payload = {"hook_event_name": "PreToolUse", "tool_name": tool,
               "tool_input": {} if inputs is None else inputs, **actor, **extra}
    event = nudge.NudgeEvent.from_payload(payload, host=actor["host"])
    assert event is not None
    return nudge.evaluate(event, now=now)


def files(actor):
    return sorted((Path(actor["cwd"]) / ".memory-ledger" / ".nudge-state").glob("*.json"))


def snapshot(actor):
    return {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in files(actor)}


@pytest.mark.parametrize("first_tool", ["Read", "Write"])
def test_first_event_is_silent_and_starts_both_clocks(actor, first_tool):
    assert call(actor, 1000, first_tool).message is None
    assert json.loads(files(actor)[0].read_text()) == {"query_last": 1000, "record_last": 1000}


@pytest.mark.parametrize("first_tool", ["Read", "Write"])
def test_query_clock_counts_from_last_query_reminder(actor, first_tool):
    call(actor, 1000, first_tool)
    assert "resolve" in (call(actor, 1300).message or "")
    assert call(actor, 1599.999).message is None
    assert "resolve" in (call(actor, 1600).message or "")


def test_null_query_state_is_seeded_by_next_event(actor):
    call(actor, 1000, "Write")
    path = files(actor)[0]
    path.write_text(json.dumps({"query_last": None, "record_last": 1000}))
    assert call(actor, 1100).message is None
    assert json.loads(path.read_text()) == {"query_last": 1100, "record_last": 1000}
    assert call(actor, 1399.999).message is None
    assert "resolve" in (call(actor, 1400).message or "")


def test_record_starts_on_write_and_uses_own_clock(actor):
    assert call(actor, 1000, "Write").message is None
    assert call(actor, 2259.999, "Write").message is None
    message = call(actor, 2260, "Write").message or ""
    assert "whole session" in message
    assert "earlier work" in message
    assert "different task" in message
    assert "do not write" in message
    assert "record nothing" in message
    assert "resolve the investigation" not in message
    assert call(actor, 3519.999, "Write").message is None
    assert "whole session" in (call(actor, 3520, "Write").message or "")


@pytest.mark.parametrize("case", ["failed-lookup", "first-lookup-help", "export", "readonly", "declare", "typeset", "local"])
def test_lookup_attempt_renews_only_query_even_if_later_failed_or_denied(actor, case):
    first_lookup = case == "first-lookup-help"
    initial_tool = "Bash" if first_lookup else "Read"
    initial_input = {"command": "gear memory-ledger ledger show q"} if first_lookup else None
    assert call(actor, 1000, initial_tool, initial_input).message is None
    if first_lookup:
        assert call(actor, 1299, "Bash", {"command": "gear memory-ledger ledger show --help"}).message is None
        assert "resolve" in (call(actor, 1300).message or "")
        assert "whole session" in (call(actor, 2260, "Write").message or "")
        return
    if case == "failed-lookup":
        source = "gear --host codex memory-ledger ledger resolve q --in missing"
        lookup_time = 2160
    else:
        source = f'{case} ANSWER="$(gear memory-ledger ledger resolve q)"'
        if case == "local":
            source = f"f(){{ {source}; }}; f"
        lookup_time = 2260
    assert call(actor, lookup_time, "Bash", {"command": source}).message is None
    assert json.loads(files(actor)[0].read_text()) == {"query_last": lookup_time, "record_last": 1000}
    if case == "failed-lookup":
        assert call(actor, 2259.999).message is None
        message = call(actor, 2260).message or ""
        assert "whole session" in message and "resolve the investigation" not in message
        assert "resolve the investigation" not in (call(actor, 2261).message or "")
    else:
        message = call(actor, 2559).message or ""
        assert "whole session" in message and "resolve the investigation" not in message
    assert "resolve the investigation" in (call(actor, lookup_time + 300).message or "")


def test_ledger_bookkeeping_defers_record_and_both_due_combine(actor):
    call(actor, 1000)
    before = snapshot(actor)
    assert call(actor, 2260, "Bash", {"command": "gear memory-ledger ledger save"}).message is None
    assert snapshot(actor) == before
    message = call(actor, 2260).message or ""
    assert "resolve the investigation" in message and "whole session" in message
    assert len(files(actor)) == 1


def test_independent_native_ids_paths_hosts_and_root(actor):
    other = {**actor, "host": "codex" if actor["host"] == "claude" else "claude"}
    starts = [(1000, actor, {"agent_id": "one"}), (1001, actor, {"agent_id": "two"}),
              (1002, actor, {"transcript_path": "one"}), (1002, actor, {"transcript_path": "two"}),
              (1003, actor, {}), (1005, other, {})]
    for now, who, extra in starts:
        assert call(who, now, **extra).message is None
    assert call(actor, 1001, agent_id="one", transcript_path="changed").message is None
    assert call(actor, 1004).message is None
    assert len(files(actor)) == 6
    for now, who, extra in starts:
        assert "resolve" in (call(who, now + 300, **extra).message or "")
