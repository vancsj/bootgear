"""`escalate`: the finder's one chance to widen a claim before it is cut or attacked."""
from __future__ import annotations

from converge import ledger, protocol
from events_test_support import has_problem

from conftest import BATCH_1, CUTTER, DISABLED, FINDER, R1, Converge

WIDER = {"wider": "every caller passing None loses the row", "evidence": "api.py:40 passes None"}


def _slate(cv: Converge) -> None:
    cv.init(config={"steps": {"gap_hunt": False}})
    cv.file()
    cv.cover()


def _claim(cv: Converge, cid: str = "F001"):
    return ledger.read(cv.path(), "s1").claims[cid]


def test_only_the_finder_escalates_once(cv: Converge) -> None:
    _slate(cv)
    assert "escalate: only F001's finder finder may escalate" in cv.append(
        "escalate", R1, claim="F001")
    assert cv.append("escalate", FINDER, claim="F001") == []
    assert "escalate: F001 is already escalated" in cv.append("escalate", FINDER, claim="F001")
    assert "unknown claim 'F009'" in cv.append("escalate", FINDER, claim="F009")


def test_escalate_command(cv: Converge) -> None:
    cv.init(config={"steps": {"gap_hunt": False}})
    cv.file()
    cv.file(claim="another supported claim")
    cv.cover()
    before = cv.path().read_bytes()
    err = cv.refused("escalate", "s1", "--as", FINDER, "--claim", "F001", "--wider", WIDER["wider"])
    assert "`wider` and `evidence` are given together" in err
    assert cv.path().read_bytes() == before
    out = cv.ok("escalate", "s1", "--as", FINDER, "--claim", "F001", "--wider", WIDER["wider"],
                "--evidence", WIDER["evidence"]).stdout
    assert out.startswith("ESCALATE seq=") and " F001 wider=yes" in out
    assert " F002 wider=no" in cv.ok("escalate", "s1", "--as", FINDER, "--claim", "F002").stdout
    assert cv.status(full=True)["by_id"]["F001"]["claim"] == WIDER["wider"]
    err = cv.refused("escalate", "s1", "--as", FINDER, "--claim", "F001", "--wider", "wider")
    assert all(part in err for part in ('`wider`', '`evidence`', 'together'))

    assert _claim(cv).original == "x breaks y"
    assert _claim(cv, "F002").text == "another supported claim"


def test_no_cut_or_attack_before_every_claim_is_escalated(cv: Converge) -> None:
    cv.init(config={"steps": {"cut": "both", "gap_hunt": False, "escalate": True},
                    "angles": {"disable": DISABLED}})
    cv.file()
    cv.file(claim="another supported claim")
    cv.cover()
    assert cv.append("escalate", FINDER, claim="F001") == []
    assert (has_problem(cv.append("cut", CUTTER, claim="F001", round=1, when="before"), 'cut:', 'phase escalate', 'cut-before'))
    assert (any(all(part in problem for part in ('attack:', 'phase escalate', 'phase attack')) for problem in cv.check("F001", BATCH_1[0])))
    assert cv.append("escalate", FINDER, claim="F002") == []
    assert protocol.slate_phase(ledger.read(cv.path(), "s1")) == "cut-before"


def test_escalate_is_not_needed_when_the_step_is_off(cv: Converge) -> None:
    cv.ready(escalate=False)
    assert protocol.slate_phase(ledger.read(cv.path(), "s1")) == "attack"
    assert cv.check("F001", BATCH_1[0]) == []
    assert (has_problem(cv.append("escalate", FINDER, claim="F001"), 'escalate:', 'phase attack', 'phase escalate'))
