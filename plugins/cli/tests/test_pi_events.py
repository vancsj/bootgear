"""Check native Pi control output and worker evidence (test standard R004 and R006)."""
from io import StringIO

import pytest
from bootgear_cli import native_activity


def test_pi_worker_status_uses_actual_worker_states():
    result = native_activity._decode("pi", {"workers": [
        {"id": "one", "status": "waiting"}, {"id": "two", "status": "completed"},
        {"id": "three", "status": "failed"}, {"id": "four", "status": "running"},
        {"id": "five", "status": "idle"}, {"id": "six", "status": "aborted"}]})
    assert result == {"one": "running", "two": "ended", "three": "ended", "four": "running",
                      "five": "running", "six": "ended"}


def test_pi_provider_controls_reject_malformed_output():
    from bootgear_cli.pi_events import decision
    with pytest.raises(ValueError, match="malformed"):
        decision('{"unexpected":true}')
    assert decision('') == {"kind": "observe"}
    assert decision('{"decision":"block","reason":"pending"}') == {"kind": "continue", "content": "pending"}


def test_pi_stop_lock_refusal_names_the_failed_check(monkeypatch, capsys):
    from bootgear_cli import clikit, coordination, coordination_hook
    monkeypatch.setenv("BOOTGEAR_HOST", "pi")
    monkeypatch.setenv("PI_SESSION_ID", "stop-check")
    monkeypatch.setattr("sys.stdin", StringIO('{"session_id":"stop-check","hook_event_name":"Stop"}'))
    monkeypatch.setattr(coordination, "_state_path", lambda _caller: None)

    def refused(*_args, **_kwargs):
        raise clikit.Refusal("coordination store is busy; retry the command")

    monkeypatch.setattr(coordination, "transaction", refused)
    with pytest.raises(SystemExit):
        coordination_hook.main()
    assert "coordination store is busy" in capsys.readouterr().err
