from __future__ import annotations

import fcntl
import json
import os
import subprocess
from pathlib import Path

import pytest
from bootgear_cli import coordination

REPO = Path(__file__).resolve().parents[3]
GEAR = REPO / "plugins/cli/bin/gear"
POLL_TEXT = {
    "claude": "Run it in the background.",
    "codex": ('Run it in the foreground. Start it with the command tool. '
              'Then call write_stdin with empty chars and yield_time_ms 300000, until the poll ends. '
              'In the exec tool, start the code with the first line `// @exec: {"yield_time_ms": 340000}`. '
              'Without it, exec yields after 30 s. Make one write_stdin call per exec call, with no loop. '
              'Repeat with a new exec call until the poll ends.'),
}


@pytest.mark.parametrize(("requester_host", "advisor_host"), [("claude", "codex"), ("codex", "claude")])
def test_advisor_stop_allows_an_already_continued_turn(tmp_path, requester_host, advisor_host):
    requester = coordination.Caller(tmp_path, "requester", requester_host, None)
    advisor = coordination.Caller(tmp_path, "advisor-session", advisor_host, None)
    coordination.initialize(requester, coordination.DEFAULT_TIMEOUT)
    with coordination.transaction(requester) as store:
        invitation = coordination.reserve(store, "advisor", "advisor")["invitation"]
    coordination.join(advisor, invitation, coordination.DEFAULT_TIMEOUT)

    def run_stop(active: bool) -> str:
        result = subprocess.run(
            [str(GEAR), "--root", str(REPO), "--host", advisor_host, "advisor", "hook"],
            input=json.dumps({
                "session_id": advisor.shared_host_id,
                "hook_event_name": "Stop",
                "stop_hook_active": active,
            }),
            env={**os.environ, "BOOTGEAR_SESSION_ID": advisor.shared_host_id,
                 "BOOTGEAR_COORDINATION_DIR": str(tmp_path)},
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        return result.stdout

    state = requester.path / "store.json"
    before = (state.read_bytes(), state.stat().st_mtime_ns)
    with (requester.path / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        block = json.loads(run_stop(False))
        assert block["decision"] == "block"
        assert f"--host {advisor_host} cli coordination poll --wait 3000" in block["reason"]
        assert POLL_TEXT[advisor_host] in block["reason"]
        assert run_stop(True) == ""
    assert (state.read_bytes(), state.stat().st_mtime_ns) == before
