"""Public help supplies runnable command examples."""
from __future__ import annotations

import json

import pytest

from conftest import Converge


def _action_example(text: str) -> dict[str, object]:
    decoder = json.JSONDecoder()
    for offset, character in enumerate(text):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[offset:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and isinstance(value.get("actions"), list):
            return value
    pytest.fail("help must include a JSON batch object example")


def _fill_action_context(batch: dict[str, object], cv: Converge, claim: str) -> dict[str, object]:
    [value] = batch["actions"]  # type: ignore[misc]
    value = dict(value)
    value.update(slate="s1", source_seq=len(cv.events()), role="r1", claim=claim, batch=1)
    return {"actions": [value]}


@pytest.mark.parametrize("command", [pytest.param("no-refutation", id="group-entry"), pytest.param("act", id="action-entry")])
def test_no_refutation_help_json_example_runs_against_a_ready_slate(cv: Converge, command: str) -> None:
    [claim] = cv.ready()
    help_text = cv(command, "--help").stdout
    batch = _action_example(help_text.split("For a separate slate", 1)[1] if command == "act" else help_text)
    [value] = batch["actions"]  # type: ignore[misc]
    assert value["action"] == "no-refutation"
    checks = value.get("checks")
    assert isinstance(checks, list) and checks
    check = checks[0]
    assert isinstance(check, dict)
    assert check.get("angle") in ("cited-but-unread", "point-in-time", "provenance",
                                  "reachability", "absent-vs-default")
    for field in ("tell", "evidence", "searches", "positive_control"):
        assert isinstance(check.get(field), str) and check[field].strip()

    path = cv.root / "no_refutation-help-example.json"
    path.write_text(json.dumps(_fill_action_context(batch, cv, claim)))
    before = len(cv.events())
    result = cv(command, "s1", "--dir", str(cv.dir), "--as", "r1", "--input", str(path))

    assert result.stdout.startswith("NO-REFUTATION seq=")
    assert len(cv.events()) == before + 1
    assert cv.events()[-1]["event"] == "no-refutation"
