"""Built-in method coverage through the public Converge commands."""
from __future__ import annotations

import json

import pytest
from test_fresh_eye_guidance import _offer, _submit

from conftest import FILE_EVIDENCE, FINDER, MAIN, R1, R2, Converge

METHODS = {
    "evidence-sufficiency": (
        "The claim draws a conclusion from an observation.",
        "Assume every cited observation is accurate. Can the conclusion still be false? Give a concrete case.",
    ),
    "alternative-explanation": (
        "The claim attributes an observation to a cause.",
        "What other cause could explain the same observation? Find a check that distinguishes the two causes.",
    ),
    "independent-derivation": (
        "The claim reports a derived result, such as a calculation, classification, comparison or conclusion.",
        "Derive the result independently from the original inputs. Avoid using the author's intermediate results. Do the results agree?",
    ),
    "source-authority": (
        "The claim relies on a source to establish a fact.",
        "Is the source authoritative for this particular fact? Could the source be accurate while the claim remains false?",
    ),
}


def test_public_default_fixed_methods_are_first(cv: Converge) -> None:
    result = cv("angles", "--tag", "attack", "--project-root", str(cv.project), "--json")
    rows = json.loads(result.stdout)["angles"]
    assert [row["id"] for row in rows[:4]] == list(METHODS)
    for row in rows[:4]:
        assert (row["tell"], row["asks"]) == METHODS[row["id"]]
    cv.init()
    saved = [row for row in cv.events()[0]["angles"] if row["tag"] == "attack"]
    assert saved == rows


def _checks(names: list[str]) -> list[dict[str, str]]:
    return [{"angle": name, "tell": "PRIVATE_FIXED_OBSERVATION", "evidence": "PRIVATE_FIXED_CONCLUSION",
             "searches": "PRIVATE_SOURCE_SELECTION", "positive_control": "PRIVATE_CONTROL"}
            for name in names]


@pytest.mark.parametrize("mode", ["finding", "claim"])
@pytest.mark.parametrize("refuters", [1, 2])
def test_public_default_methods_block_fresh_eyes_and_gate(cv: Converge, mode: str, refuters: int) -> None:
    cv.init("s1", "correctness" if mode == "finding" else "", MAIN,
            "--mode", mode, "--refuters", str(refuters),
            config={"steps": {"cut": "none", "gap_hunt": False, "escalate": False}})
    assert cv.events()[0]["config"]["angles"]["disable"] == []
    claim = cv.file(lens="correctness" if mode == "finding" else "claims",
                    angle="broken-caller" if mode == "finding" else "load-bearing-assertions")
    if mode == "finding":
        cv.cover(lenses=("correctness",))
    else:
        cv.ok("find-run", "s1", "--as", FINDER, "--lens", "claims", "--angle", "load-bearing-assertions",
              "--tell", "the source states a claim", "--searches", "read the supplied source",
              "--positive-control", "the source includes the claim", "--result", claim)
    fixed = _offer(cv, R1)
    assert fixed["work"]["items"][0]["angles"][:4] == list(METHODS)
    definitions = {row["id"]: row for row in fixed["work"]["definitions"]}
    for name, expected in METHODS.items():
        assert (definitions[name]["tell"], definitions[name]["asks"]) == expected

    cv.check_cli(claim, "cited-but-unread")
    remaining = _offer(cv, R1)
    assert remaining["work"]["items"][0]["angles"] == [
        name for name in fixed["work"]["items"][0]["angles"] if name != "cited-but-unread"]
    before = cv.path().read_bytes()
    fresh_actor = R1 if refuters == 1 else R2
    refusal = cv.check_cli(claim, "new independent check", "--last", agent=fresh_actor,
                           batch="fresh-eye", code=2)
    assert "open batch is 1" in refusal.stderr
    gate = json.loads(cv.ok("gate", "s1", "--json", code=1).stdout)
    assert gate["ok"] is False
    assert f"{claim} is open in attack" in gate["problems"]
    assert cv.path().read_bytes() == before

    not_applicable = mode == "finding" and refuters == 1
    if not_applicable:
        reasons = {name: "the source has no matching tell" for name in METHODS}
        for name, reason in reasons.items():
            cv.ok("angle-na", "s1", "--as", R1, "--phase", "attack", "--claim", claim,
                  "--angle", name, "--reason", reason)
        saved = cv.status()["by_id"][claim]
        assert saved["na_reasons"] == reasons
        assert set(METHODS).isdisjoint(saved["fixed_remaining"])
    else:
        _submit(cv, remaining, "no-refutation", checks=_checks(list(METHODS)))
    fixed_names = [row["id"] for row in cv.events()[0]["angles"] if row["tag"] == "attack"]
    assert len(fixed_names) == 17
    for _ in range(len(fixed_names)):
        row = cv.status()["plan"][0][0]
        if row["batch"] == "fresh-eye":
            break
        _submit(cv, _offer(cv, R1), "no-refutation", checks=_checks(row["angles"]))
    else:
        pytest.fail("fixed attack work did not finish")

    fresh = _offer(cv, fresh_actor)
    item = fresh["work"]["items"][0]
    expected_used = set(fixed_names) - (set(METHODS) if not_applicable else set())
    assert set(item["used"]) == expected_used
    assert item["angles"] == []
    assert item["evidence"] == FILE_EVIDENCE
    assert item["attacks"] == item["replies"] == item["verdicts"] == []
    assert "PRIVATE_" not in json.dumps(fresh)
    _submit(cv, fresh, "no-refutation", last=True, checks=[{
        "angle": "independent original-input check", "tell": "the source states a claim",
        "evidence": "checked original input", "searches": "read the original input",
        "positive_control": "the original input contains the claim",
    }])
    cv.ok("cutoff", "s1")
    cv.ok("gate", "s1")
    cv.ok("converged", "s1")
    assert cv.status()["phase"] == "done"
