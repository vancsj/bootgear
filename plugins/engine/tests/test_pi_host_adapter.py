"""Pi native policy decisions (test standard R004 and R006)."""
import json
import os
import sys
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from engine import host_adapter
from host_adapter_test_support import clean_env


def invoke(tmp_path, event, handler, matcher, extra_env=None, **extra):
    extra_env = extra_env or {}
    root = Path(__file__).resolve().parents[1]
    output, errors = StringIO(), StringIO()
    raw = {"session_id": "native-pi", "cwd": str(tmp_path), "hook_event_name": event,
           "turn_id": "turn-1", "tool_use_id": "tool-1", **extra}
    env = clean_env()
    env.update({"HOME": str(tmp_path), "BOOTGEAR_HOST": "pi", "PLUGIN_ROOT": str(root), **extra_env})
    with patch.dict(os.environ, env, clear=True):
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


@pytest.mark.parametrize('case,contents,expected', [
    pytest.param('missing', None, '- home rule', id='missing-profile'),
    pytest.param('profile', b'- profile rule\n', '- profile rule', id='profile-wins'),
    pytest.param('blank', b'  \n', None, id='blank-suppresses-home'),
    pytest.param('unreadable', b'\xff\xfe', '- home rule', id='unreadable-falls-back'),
])
def test_pi_agent_dir_principles_win_and_fall_back_to_home(tmp_path, case, contents, expected):
    (tmp_path / '.bootgear/session').mkdir(parents=True)
    (tmp_path / '.bootgear/session/native-pi.md').write_text('## settlement\ngoal: the goal text\n')
    (tmp_path / '.pi/agent').mkdir(parents=True)
    (tmp_path / '.pi/agent/principles.md').write_text('- home rule\n')
    profile = tmp_path / 'pi-profile'
    profile.mkdir()
    if contents is not None:
        (profile / 'principles.md').write_bytes(contents)
    _, output, errors = invoke(tmp_path, 'SessionStart', 'session_recall',
                               '^(startup|resume|clear|compact|fork)$',
                               extra_env={'PI_CODING_AGENT_DIR': str(profile)}, source='startup')
    assert not errors
    assert 'the goal text' in output
    if expected:
        assert expected in output
    else:
        assert '[user]' not in output
    if case in ('profile', 'blank'):
        assert '- home rule' not in output
