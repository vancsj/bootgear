from __future__ import annotations

import json
from pathlib import Path

CLI_ROOT = Path(__file__).resolve().parents[1]
GEAR = CLI_ROOT / "bin" / "gear"


REPO = Path(__file__).resolve().parents[3]


def batch_body(assignment, actions, **top):
    """The JSON body of one `act` call: the assignment ID and all its action inputs."""
    return json.dumps({"assignment_id": assignment["assignment_id"], "actions": list(actions), **top})


def saved(result):
    """The `act` output of a repeated call: the same result with each event marked saved."""
    return {**result, "events": [{**event, "saved": True} for event in result["events"]]}


def assert_poll_text(text, host):
    """The text names the waiting poll and gives the way that `host` runs it."""
    assert "poll --wait 3000" in text
    if host == "claude":
        assert "in the background" in text and "write_stdin" not in text
        return
    assert host == "codex" and "in the foreground" in text and "in the background" not in text
    for fragment in ("write_stdin", "empty chars", "yield_time_ms 300000", '// @exec: {"yield_time_ms": 340000}',
                     "one write_stdin call per exec call, with no loop", "until the poll ends"):
        assert fragment in text
