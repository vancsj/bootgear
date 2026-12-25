from __future__ import annotations

import json
from itertools import product
from pathlib import Path

CLI_ROOT = Path(__file__).resolve().parents[1]
GEAR = CLI_ROOT / "bin" / "gear"


REPO = Path(__file__).resolve().parents[3]


def assignment_actions(assignment):
    """Read saved action identifiers from compact subject coordinates."""
    result = []
    for coordinate in assignment["work"]["coordinates"]:
        for kind, index in coordinate["actions"].items():
            value = {"at": index, "action": kind,
                     **{key: item for key, item in coordinate.items() if key != "actions"}}
            if kind == "no-refutation":
                item = next(row for row in assignment["work"]["items"]
                            if row.get("id") == value.get("claim") and row.get("batch") == value.get("batch"))
                value["checks"] = [{"angle": angle} for angle in item.get("angles", []) or [""]]
            template = assignment["work"].get("templates", {}).get(kind, {})
            if kind == "cut":
                value["evidence"] = dict.fromkeys(template.get("evidence_keys", []), "")
            choices = template.get("choices", {})
            defaults = {"reply": {"stance": ["rebut", "withdraw"]},
                        "verdict": {"verdict": ["accept-reply", "reject-reply"]}}
            selections = {name: items for name, items in choices.items() if name in {"stance", "verdict"}}
            selections = selections or defaults.get(kind, {})
            for values in product(*selections.values()):
                chosen = dict(zip(selections, values, strict=True))
                row = {"input": {**value, **chosen}}
                for effect in template.get("effects", []):
                    if effect["when"] == chosen:
                        item = next(item for item in assignment["work"]["items"]
                                    if item.get("id") == value.get("claim") and item.get("batch") == value.get("batch"))
                        row.update(effect=effect["effect"], target={"claim": item["id"],
                                   "kind": item.get("kind", "finding"), "batch": item["batch"]})
                result.append(row)
    return result


def recover_output(value, fetch):
    """Recover a paged public result with read-only lookup calls."""
    field = "result_page" if "result_page" in value else "work_page" if "work_page" in value else None
    if field is None:
        return value
    kind = "result" if field == "result_page" else "work"
    identifier = value["assignment"]["assignment_id"] if kind == "result" else value["assignment_id"]
    page = value[field]
    text = page["text"]
    while page["next_offset"] is not None:
        page = fetch(kind, identifier, page["next_offset"], value["presentation"])
        text += page["text"]
    return json.loads(text)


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
