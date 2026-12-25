"""Fresh-eye assignments deliver guidance and preserve independent claim checks."""
from __future__ import annotations

import json

import pytest
from test_plan_discovery import _call, _request

from conftest import BATCH_1, FILE_EVIDENCE, HOST, R1, R2, Converge


def _offer(cv: Converge, actor: str) -> dict:
    request = _request(cv)
    request.update(discover=False, seat=actor, role=actor)
    result = _call(request, HOST)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _submit(cv: Converge, offer: dict, kind: str, **fields) -> None:
    value = next(row["input"] for row in offer["work"]["actions"]
                 if row["input"]["action"] == kind)
    actor = offer["work"]["items"][0]["agent_role"]
    value.update(slate="s1", role=actor)
    value.update(fields)
    path = cv.root / "generated-action.json"
    path.write_text(json.dumps({"actions": [value]}))
    cv.ok("act", "s1", "--as", actor, "--input", str(path))


def test_public_fresh_eye_keeps_independent_context_and_guidance(cv: Converge) -> None:
    cv.ready(fresh_eye=7)
    cv.ok("attack", "s1", "--as", R1, "--claim", "F001", "--batch", "1",
          "--angle", BATCH_1[0], "--tell", "PRIVATE_OBSERVATION",
          "--evidence", "PRIVATE_CONCLUSION", "--searches", "PRIVATE_SOURCE_SELECTION",
          "--positive-control", "PRIVATE_CONTROL")
    for angle in BATCH_1[1:]:
        cv.check_cli("F001", angle, agent=R1)
    offer = _offer(cv, R2)
    item = offer["work"]["items"][0]
    assert item["evidence"] == FILE_EVIDENCE
    assert item["used"] == list(BATCH_1)
    assert item["angles"] == []
    assert item["attacks"] == item["replies"] == item["verdicts"] == []
    text = json.dumps(offer)
    for hidden in ("PRIVATE_", "read a.py:10", "rg foo", "rg bar finds bar", "accept-reply"):
        assert hidden not in text
    for prompt in (
        "Try to defeat the claim through a different source, observation or reasoning method from the previous checks.",
        "Do not expose another refuter's reasoning for diversity, including source selections, observations, conclusions, or arguments.",
    ):
        assert prompt in item["rule"]

    action = next(row["input"] for row in offer["work"]["actions"] if row["input"]["action"] == "no-refutation")
    assert action["checks"][0]["angle"] == ""
    assert offer["work"]["caps"]["fresh_eye"] == 7
    assert "last=true" in json.dumps(offer["work"]["actions"])


@pytest.mark.parametrize("refuters", [1, 2])
def test_public_fresh_eye_generated_actions_complete_with_a_free_name(cv: Converge, refuters: int) -> None:
    cv.ready(refuters=refuters)
    fixed = _offer(cv, R1)
    checks = [{**row, "tell": "caller applies", "evidence": "original input read",
               "searches": "inspect input", "positive_control": "input exists"}
              for row in fixed["work"]["actions"][0]["input"]["checks"]]
    _submit(cv, fixed, "no-refutation", checks=checks)
    actor = R1 if refuters == 1 else R2
    fresh = _offer(cv, actor)
    _submit(cv, fresh, "no-refutation", last=True,
            checks=[{"angle": "counterexample with accurate inputs", "tell": "inference applies",
                     "evidence": "no counterexample found", "searches": "derive from original input",
                     "positive_control": "input exists"}])
    cv.ok("cutoff", "s1")
    cv.ok("gate", "s1")
    cv.ok("converged", "s1")
    assert cv.status()["phase"] == "done"
