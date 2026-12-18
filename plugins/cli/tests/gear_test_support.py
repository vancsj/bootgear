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
