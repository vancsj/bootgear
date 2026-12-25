"""Shared timer behavior for host-emitted tool attempts."""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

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
def test_first_query_comes_300_seconds_after_first_event(actor, first_tool):
    call(actor, 1000, first_tool)
    before = snapshot(actor)
    assert call(actor, 1299.999).message is None
    assert snapshot(actor) == before
    assert "resolve" in (call(actor, 1300).message or "")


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
    assert ("Will an agent on a different task run into this while it works? "
            "If not, do not write it.") in message
    assert "record nothing" in message
    assert "resolve the investigation" not in message
    assert call(actor, 3519.999, "Write").message is None
    assert "whole session" in (call(actor, 3520, "Write").message or "")


def test_lookup_attempt_renews_only_query_even_if_later_failed_or_denied(actor):
    call(actor, 1000)
    lookup = {"command": "gear --host codex memory-ledger ledger resolve q --in missing"}
    assert call(actor, 2160, "Bash", lookup).message is None
    assert call(actor, 2259.999).message is None
    assert "whole session" in (call(actor, 2260).message or "")
    assert "resolve the investigation" not in (call(actor, 2261).message or "")
    assert "resolve" in (call(actor, 2460).message or "")


def test_first_lookup_initializes_recording_and_help_does_not_renew_query(actor):
    assert call(actor, 1000, "Bash", {"command": "gear memory-ledger ledger show q"}).message is None
    assert call(actor, 1299, "Bash", {"command": "gear memory-ledger ledger show --help"}).message is None
    assert "resolve" in (call(actor, 1300).message or "")
    assert "whole session" in (call(actor, 2260, "Write").message or "")


def test_ledger_bookkeeping_defers_record_and_both_due_combine(actor):
    call(actor, 1000)
    before = snapshot(actor)
    assert call(actor, 2260, "Bash", {"command": "gear memory-ledger ledger save"}).message is None
    assert snapshot(actor) == before
    message = call(actor, 2260).message or ""
    assert "resolve the investigation" in message and "whole session" in message
    assert len(files(actor)) == 1


@pytest.mark.parametrize("event", ["PostToolUse", "PostToolUseFailure", "SessionStart", "PreCompact", "UserPromptSubmit"])
def test_other_phases_preserve_bytes_and_clocks(actor, event):
    call(actor, 1000)
    before = snapshot(actor)
    assert call(actor, 9000, hook_event_name=event).message is None
    assert snapshot(actor) == before
    assert "whole session" in (call(actor, 2260).message or "")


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


def test_concurrent_due_reminders_selected_once(actor):
    call(actor, 1000, "Write")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: call(actor, 2260), range(8)))
    assert sum(bool(result.message) for result in results) == 1
    state = json.loads(files(actor)[0].read_text())
    assert state == {"query_last": 2260, "record_last": 2260}


@pytest.mark.parametrize("payload", [
    {"tool_name": ""}, {"tool_input": []}, {"tool_input": "text"},
    {"session_id": "../bad"}, {"tool_name": None},
])
def test_invalid_events_do_not_create_state(actor, payload):
    event = nudge.NudgeEvent.from_payload({**actor, "hook_event_name": "PreToolUse",
        "tool_name": "Read", "tool_input": {}, **payload}, host=actor["host"])
    assert event is None
    assert files(actor) == []


def test_unavailable_lookup_is_silent_and_has_no_state(actor):
    with patch.object(nudge, "capability_status", return_value="unconfigured"):
        assert not call(actor, 1000, "Bash", {"command": "gear memory-ledger ledger resolve q"}).visible_status
        assert call(actor, 1000).visible_status
    assert files(actor) == []


@pytest.mark.parametrize("tool,inputs", [
    ("Bash", {"command": "gh search code memory-ledger --repo example/repo"}),
    ("Bash", {"command": "gh api -X GET search/issues -f q=memory-ledger"}),
    ("Bash", {"command": "gh api --method=GET search/issues --raw-field=q=memory-ledger"}),
    ("exec_command", {"cmd": "gh api graphql -f 'query={ viewer { login } }'"}),
    ("Bash", {"command": "gh api graphql -F owner=example -f 'query=query { viewer { login } }'"}),
    ("Bash", {"command": "grep -rn fixture_pattern"}),
    ("Bash", {"command": "grep -R fixture_pattern"}),
    ("Bash", {"command": "grep --recursive fixture_pattern"}),
    ("Bash", {"command": "curl -sG --data-urlencode q=fixture https://example.com/page"}),
    ("mcp__plugin_sentry_sentry__search_agent_conversations", {}),
    ("mcp__plugin_sentry_sentry__get_agent_conversation_details", {}),
    ("mcp__claude_ai_Notion__notion-search-agents", {}),
])
def test_read_operations_emit_both_due_messages(actor, tool, inputs):
    call(actor, 1000, "Write")
    message = call(actor, 2260, tool, inputs).message or ""
    assert "resolve the investigation" in message
    assert "whole session" in message
    assert json.loads(files(actor)[0].read_text()) == {"query_last": 2260, "record_last": 2260}


@pytest.mark.parametrize("command", [
    "gh api repos/example/repo/issues --field title=fixture",
    "gh api --method=POST repos/example/repo/issues",
    "gh api -XPOST repos/example/repo/issues",
    "gh api graphql -f 'query=mutation { createIssue(input:{}) { clientMutationId } }'",
    "curl --data-binary @body https://example.com/page",
    "curl --data-urlencode q=fixture https://example.com/page",
    "curl -XPOST https://example.com/page",
    "curl --request=POST https://example.com/page",
    "curl -sd fixture https://example.com/page",
    "curl -sXPOST https://example.com/page",
    "curl -fsSd fixture https://example.com/page",
])
def test_http_write_forms_only_emit_due_recording(actor, command):
    call(actor, 1000, "Write")
    message = call(actor, 2260, "Bash", {"command": command, "description": "Read API result"}).message or ""
    assert "resolve the investigation" not in message
    assert "whole session" in message
    assert json.loads(files(actor)[0].read_text()) == {"query_last": 1000, "record_last": 2260}


@pytest.mark.parametrize("declaration", ["export", "readonly", "declare", "typeset", "local"])
def test_declaration_substitutions_renew_query_silently(actor, declaration):
    call(actor, 1000)
    source = f'{declaration} ANSWER="$(gear memory-ledger ledger resolve q)"'
    if declaration == "local":
        source = f"f(){{ {source}; }}; f"
    assert call(actor, 2260, "Bash", {"command": source}).message is None
    assert json.loads(files(actor)[0].read_text()) == {"query_last": 2260, "record_last": 1000}
    message = call(actor, 2559).message or ""
    assert "whole session" in message and "resolve the investigation" not in message
    assert "resolve the investigation" in (call(actor, 2560).message or "")
