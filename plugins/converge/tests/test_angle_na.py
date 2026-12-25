"""Not-applicable attack angles on one claim: a refuter records them in the attack phase."""
from __future__ import annotations

import pytest
from converge import ledger

from conftest import BATCH_1, CUTTER, FINDER, MAIN, R1, R2, Converge


def _na(cv: Converge, agent: str, angle: str, claim: str | None = "F001", **extra: str
        ) -> list[str]:
    fields = {"phase": "attack", "angle": angle, "reason": "no such path here", **extra}
    if claim is not None:
        fields["claim"] = claim
    return cv.append("angle-na", agent, **fields)


def test_status_shows_a_fresh_eye_attack_on_a_not_applicable_angle(cv: Converge) -> None:
    cv.ready()
    assert _na(cv, R1, BATCH_1[0], reason="no time window") == []
    for angle in BATCH_1[1:]:
        assert cv.check("F001", angle) == []
    assert cv.check("F001", BATCH_1[0], agent=R2, batch="fresh-eye") == []
    claim = cv.status()["by_id"]["F001"]
    assert claim["fresh_eye"] == [BATCH_1[0]]
    [line] = [line for line in cv.ok("status", "s1").stdout.splitlines()
              if line.startswith("F001 ")]
    assert f"fresh-eye={BATCH_1[0]} artifact_patch_eligible=false na[{BATCH_1[0]}]=no time window" in line


def test_roles_and_shape(cv: Converge) -> None:
    cv.ready(cut="before")
    assert cv.append("cut", CUTTER, claim="F001", round=1, when="before") == []
    assert cv.append("accept", FINDER, claim="F001", round=1, when="before") == []
    assert "attack: finder filed F001 and may not attack it" in _na(cv, FINDER, BATCH_1[0])
    assert "attack: orch wrote init; the orchestrator never writes attack" in _na(
        cv, MAIN, BATCH_1[0])
    assert "attack: cutter cut F001; refuters and cutters are disjoint" in _na(
        cv, CUTTER, BATCH_1[0])
    assert "angle-na: phase attack needs `claim`" in _na(cv, R1, BATCH_1[0], claim=None)
    assert "unknown claim 'F009'" in _na(cv, R1, BATCH_1[0], claim="F009")
    assert "`lens` is only recorded for phase find" in _na(cv, R1, BATCH_1[0],
                                                           lens="correctness")
    assert "unknown attack angle 'intended-or-decided' (not in this slate's init snapshot)" in _na(
        cv, R1, "intended-or-decided")
    assert cv.check("F001", BATCH_1[1]) == []
    assert (f"angle-na: angle {BATCH_1[1]!r} was already used on F001"
            in _na(cv, R2, BATCH_1[1]))
    assert _na(cv, R1, BATCH_1[0]) == []
    assert (f"angle-na: angle {BATCH_1[0]!r} is already recorded not applicable to F001"
            in _na(cv, R2, BATCH_1[0]))
    problems = cv.append("angle-na", FINDER, phase="find", angle="broken-write",
                         lens="correctness", reason="no I/O", claim="F001")
    assert any(("angle-na: `claim` is only recorded for phase attack") in problem for problem in problems)


@pytest.mark.parametrize(("phase", "missing"), [
    pytest.param("attack", "claim", id="attack-needs-claim"),
    pytest.param("find", "lens", id="find-needs-lens"),
    pytest.param("attack", "reason", id="attack-needs-reason"),
    pytest.param("find", "reason", id="find-needs-reason"),
])
def test_angle_na_command_takes_a_claim(cv: Converge, phase: str, missing: str) -> None:
    cv.ready()
    values = {"as": R1 if phase == "attack" else FINDER, "phase": phase,
              "angle": BATCH_1[0] if phase == "attack" else "broken-write",
              "reason": "no boundary in a constant",
              "claim" if phase == "attack" else "lens": "F001" if phase == "attack" else "correctness"}
    args = [part for key, value in values.items() if key != missing for part in (f"--{key}", value)]
    before = cv.path().read_bytes()
    err = cv.refused("angle-na", "s1", *args)
    assert missing in err and "angle-na" in err
    assert cv.path().read_bytes() == before
    cv.ok("angle-na", "s1", *(part for key, value in values.items() for part in (f"--{key}", value)))
    if phase == "attack":
        claim = ledger.read(cv.path(), "s1").claims["F001"]
        assert claim.na_reasons == {BATCH_1[0]: values["reason"]}
        status = cv.status()["by_id"]["F001"]
        assert status["na_reasons"] == claim.na_reasons
        assert BATCH_1[0] not in status["fixed_remaining"]
        assert any("not applicable" in p for p in cv.check("F001", BATCH_1[0], agent=R2))
