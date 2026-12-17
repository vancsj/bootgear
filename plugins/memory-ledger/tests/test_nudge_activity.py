"""Visible activity and lookup recognition without executing submitted text."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ledgerlib.nudge_activity import classify


@pytest.mark.parametrize("command", [
    "gear memory-ledger ledger resolve q", "gear --host codex memory-ledger ledger show q",
    "gear >out memory-ledger ledger resolve q",
    "a | grep x | head -30\ngear memory-ledger ledger show q && cd src",
    "G='/opt/gear'; \"$G\" memory-ledger ledger resolve q",
    "python3 '/opt/scripts/ledger.py' resolve q", "uv run /opt/scripts/ledger.py show q",
    "bash -c 'gear memory-ledger ledger resolve q'",
    'echo "$(gear memory-ledger ledger show q)"',
    'f(){ gear memory-ledger ledger "$@"; }; f resolve q',
    "gear memory-ledger ledger resolve -- --help",
    "env LEDGER_ROOT=/tmp/fixture python3 /opt/scripts/ledger.py resolve q",
])
def test_visible_lookup(command):
    result = classify("Bash", {"command": command})
    assert result.lookup and result.ledger
    assert not result.investigation


@pytest.mark.parametrize("command", [
    "printf '%s' 'gear memory-ledger ledger resolve q'",
    "f(){ gear memory-ledger ledger resolve q; }; echo ready",
    "cat <<'EOF'\ngear memory-ledger ledger resolve q\nEOF\n",
    "echo gear memory-ledger ledger resolve q",
    "GEAR=/opt/gear $GEAR memory-ledger ledger resolve q",
    "bash -c '$GEAR memory-ledger ledger resolve q'",
])
def test_data_or_unresolved_commands_are_not_lookups(command):
    assert not classify("Bash", {"command": command}).lookup


@pytest.mark.parametrize("command", [
    "gear memory-ledger ledger resolve --help", "gear memory-ledger ledger show -h",
    "gear memory-ledger ledger new topic", "gear memory-ledger ledger save",
])
def test_ledger_help_and_bookkeeping(command):
    result = classify("Bash", {"command": command})
    assert result.ledger and not result.lookup and not result.investigation


@pytest.mark.parametrize("tool,inputs", [
    ("Read", {"file_path": "README.md"}), ("Grep", {}), ("Glob", {}),
    ("WebSearch", {}), ("WebFetch", {}), ("mcp__service__find_projects", {}),
    ("mcp__service__download_file_content", {}), ("mcp__service__getPage", {}),
    ("mcp__service__search", {}), ("mcp__service__query_database", {}),
    ("Bash", {"command": "cat source.py"}),
    ("exec_command", {"cmd": "rg symbol src"}),
    ("Bash", {"command": "rg --files -g '*.py'"}),
    ("Bash", {"command": "rg symbol"}),
    ("Bash", {"command": "sed -n '1,20p' docs.md"}),
    ("Bash", {"command": "git -C project show HEAD:file.py"}),
    ("Bash", {"command": "git diff -- file.py"}),
    ("Bash", {"command": "gh pr view 42 --json body"}),
    ("Bash", {"command": "gh api repos/example/project/issues/42"}),
    ("Bash", {"command": "curl -s https://example.com/page"}),
    ("Bash", {"command": "curl --get --data-urlencode q=fixture https://example.com/page"}),
    ("Bash", {"command": "wget -qO- https://example.com/page"}),
    ("Bash", {"command": "psql -c 'SELECT id FROM records'"}),
    ("Bash", {"command": "aws s3api list-objects --bucket fixture"}),
    ("Bash", {"command": "./read-report.sh"}),
    ("Bash", {"command": "python inspect_module.py", "description": "Read the module source"}),
    ("Bash", {"command": "cat source.py >copy.txt; cat copy.txt"}),
    ("read", {"path": "src/a.py"}), ("Read", {"file_path": "/x/tasks/b1.output.bak"}),
    ("Bash", {"command": "cat /x/tasks/b1.output src/a.py"}),
    ("Bash", {"command": "tail /x/tasks/b1.output; cat src/a.py", "description": "Read task output"}),
    ("exec_command", {"cmd": "rg symbol /x/tool-results/a.txt src"}),
])
def test_investigation(tool, inputs):
    assert classify(tool, inputs).investigation


@pytest.mark.parametrize("tool,inputs", [
    ("Write", {"content": "search query"}), ("Edit", {}), ("ToolSearch", {}),
    ("mcp__service__tool_search", {}), ("mcp__coordination__get_status", {}),
    ("mcp__service__search_tools", {}), ("mcp__service__write_page", {"text": "get search"}),
    ("spawn_agent", {}), ("wait_agent", {}), ("request_user_input", {}),
    ("Bash", {"command": "printf '%s' 'cat source.py'"}),
    ("Bash", {"command": "git status --short"}),
    ("Bash", {"command": "git diff --stat"}),
    ("Bash", {"command": "git diff --check"}),
    ("Bash", {"command": "printf x | grep x | head -30"}),
    ("Bash", {"command": "printf x | rg x"}),
    ("Bash", {"command": "printf x | grep -n x"}),
    ("Bash", {"command": "grep -e -r"}),
    ("Bash", {"command": "grep -f pattern-file"}),
    ("Bash", {"command": "jq .", "description": "Read results"}),
    ("Bash", {"command": "sed -i '' source.py", "description": "Read and edit source"}),
    ("Bash", {"command": "pytest tests/test_search.py", "description": "Read test results"}),
    ("Bash", {"command": "gh pr merge 42"}),
    ("Bash", {"command": "curl -X POST https://example.com/page"}),
    ("Bash", {"command": "psql -c 'DELETE FROM records'"}),
    ("Bash", {"command": "aws s3api put-object --bucket fixture"}),
    ("Bash", {"command": "gear engine task state current >status.txt; cat status.txt"}),
    ("Bash", {"command": "gear converge converge status >status.txt; jq . status.txt"}),
    ("Read", {"file_path": "/x/tool-results/a.txt"}), ("Read", {"file_path": "/x/tasks/b1.output"}),
    ("Grep", {"pattern": "x", "path": "/x/tool-results/a.txt"}),
    ("read", {"path": "/x/tasks/b1.output"}), ("Glob", {"pattern": "*.txt", "path": "/x/tool-results"}),
    ("Bash", {"command": "tail /x/tasks/b1.output"}),
    ("Bash", {"command": "tail /x/tasks/b1.output", "description": "Read task output"}),
    ("exec_command", {"cmd": "cat /x/tool-results/a.txt"}),
    ("Bash", {"command": "rg symbol /x/tool-results/a.txt"}),
    ("Bash", {"command": "head -n 5 /x/tool-results/a.txt | grep x"}),
])
def test_control_write_test_or_data(tool, inputs):
    assert not classify(tool, inputs).investigation


def test_parser_never_executes_or_opens_script(tmp_path):
    marker = tmp_path / "never"
    command = f"echo $(touch {marker}); bash -c 'touch {marker}'; ./read-missing-file.sh"
    classify("Bash", {"command": command})
    assert not marker.exists()
