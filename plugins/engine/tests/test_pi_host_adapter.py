"""Pi native policy decisions (test standard R004 and R006)."""
import json
import os
import sys
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from engine import host_adapter


def invoke(tmp_path, event, handler, matcher, **extra):
    root = Path(__file__).resolve().parents[1]
    output, errors = StringIO(), StringIO()
    raw = {"session_id": "native-pi", "cwd": str(tmp_path), "hook_event_name": event,
           "turn_id": "turn-1", "tool_use_id": "tool-1", **extra}
    with patch.dict(os.environ, {"HOME": str(tmp_path), "BOOTGEAR_HOST": "pi", "PLUGIN_ROOT": str(root)}):
        status = host_adapter.run("pi", ["--handler", handler, "--matcher-pattern", matcher],
                                  stdin=StringIO(json.dumps(raw)), stdout=output, stderr=errors)
    return status, output.getvalue(), errors.getvalue()


def test_pi_recall_exposes_the_native_identity(tmp_path):
    status, output, errors = invoke(tmp_path, "SessionStart", "session_recall",
                                    "^(startup|resume|clear|compact|fork)$", source="resume")
    assert status == 0, errors
    assert "native-pi" in output
    assert "Pi" in output


def test_pi_question_refusal_preserves_the_retry_rule(tmp_path):
    directory = tmp_path / ".bootgear/session"
    directory.mkdir(parents=True)
    (directory / "native-pi.md").write_text("## settlement\nautonomy:\n  no_further_questions: true\n")
    args = (tmp_path, "PreToolUse", "question_boundary", "^bootgear_question$")
    _, output, errors = invoke(*args, tool_name="bootgear_question", tool_input={})
    assert not errors
    assert json.loads(output)["kind"] == "deny"
    _, output, errors = invoke(*args, tool_name="bootgear_question", tool_input={})
    assert not errors
    assert output == ""


def test_pi_control_failure_is_explicit(tmp_path):
    status, _output, errors = invoke(tmp_path, "Stop", "stop_reminder", "", stop_hook_active="wrong")
    assert status != 0
    assert "boolean" in errors
