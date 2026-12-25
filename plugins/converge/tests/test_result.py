"""The result: computed cutoff rows (status, cut, result, rank, reason), the cutoff table,
the `cutoff` event and its recompute on replay, and `converged`."""
from __future__ import annotations

import json
from typing import Any

from converge import ledger, model, protocol
from events_test_support import has_problem

from conftest import (
    BATCH_1,
    DISABLED,
    FINDER,
    GAP,
    GEAR_COMMAND,
    MAIN,
    R1,
    Converge,
)


def _slate(cv: Converge) -> model.Slate:
    return ledger.read(cv.path(), "s1")


def _build(cv: Converge, *specs: dict[str, Any], cut: str = "after",
           config: dict[str, Any] | None = None, extra: tuple[str, ...] = ()) -> list[str]:
    """One claim per spec, every batch has no refutation, rated after the attack with the spec's values.

    A spec may carry `lens`, `origin` and `rule`; the rest are cut values."""
    gap_hunt = any(spec.get("origin") == "gap-hunt" for spec in specs)
    task = {"steps": {"cut": cut, "gap_hunt": gap_hunt, "escalate": False},
            "angles": {"disable": DISABLED}, **(config or {})}
    cv.init("s1", "correctness,security", MAIN, *extra, config=task)
    rows = [dict(spec) for spec in specs]
    ids: dict[int, str] = {}
    for index, spec in enumerate(rows):
        if spec.get("origin", "lens") == "lens":
            rule = spec.pop("rule", None)
            ids[index] = cv.file(lens=spec.pop("lens", "correctness"), claim=f"claim {index}",
                                 extra=("--rule", rule) if rule else ())
    cv.cover()
    for index, spec in enumerate(rows):
        if spec.get("origin") == "gap-hunt":
            ids[index] = cv.file(agent=GAP, origin="gap-hunt", lens=spec.pop("lens", "correctness"),
                                 claim=f"gap claim {index}")
    if gap_hunt:
        cv.ok("gap-hunt-done", "s1", "--as", GAP)
    gaps = [spec.pop("origin", "lens") == "gap-hunt" for spec in rows]
    for index in range(len(gaps)):
        cv.no_refutation(ids[index])
    if cut != "none":
        for index, gap in enumerate(gaps):
            cv.rate(ids[index], finder=GAP if gap else FINDER, **rows[index])
    return [ids[i] for i in range(len(rows))]


def _rows(cv: Converge) -> dict[str, dict[str, Any]]:
    return {row["claim"]: row
            for row in protocol.cutoff_results(protocol.compute_cutoff(_slate(cv)))}


def _write_cutoff(cv: Converge) -> list[str]:
    results = protocol.cutoff_results(protocol.compute_cutoff(_slate(cv)))
    return cv.append("cutoff", model.CONVERGE_AGENT, results=results)


def _results(cv: Converge) -> dict[str, tuple[str, str]]:
    return {cid: (row["result"], row["reason"]) for cid, row in _rows(cv).items()}


# -- rows --------------------------------------------------------------------------


def test_default_rules_and_rank(cv: Converge) -> None:
    a, b, c, d, e, f = _build(
        cv,
        {"impact": "security"},
        {"impact": "data-loss", "reach": "crafted"},
        {"impact": "wrong-output", "reach": "unreachable"},
        {"impact": "cosmetic"},
        {"impact": "clarity"},
        {"impact": "wrong-output", "size": "many"},
    )
    rows = _rows(cv)
    assert {rows[cid]["reason"] for cid in (a, b, f)} == {"report_if[0]"}
    assert {rows[cid]["result"] for cid in (a, b, f)} == {"finding"}
    assert {rows[cid]["result"] for cid in (c, d, e)} == {"follow-up"}
    assert {rows[cid]["reason"] for cid in (c, d, e)} == {"no rule matched"}
    assert [rows[cid]["rank"] for cid in (a, b, f, c, e, d)] == [1, 2, 3, 4, 5, 6]
    assert rows[a] == {"claim": a, "status": "survived", "cut": "no", "result": "finding",
                       "rank": 1, "reason": "report_if[0]"}
    assert rows[c]["cut"] == "yes"


def test_origin_rules(cv: Converge) -> None:
    lenses = {"default": {"report_if": [{"origin": ["gap-hunt"], "impact": ["cosmetic"]}]}}
    gap, plain = _build(cv, {"origin": "gap-hunt", "impact": "cosmetic"}, {"impact": "cosmetic"},
                        config={"cutoff": {"lenses": lenses}})
    assert _results(cv) == {gap: ("finding", "report_if[0]"),
                            plain: ("follow-up", "no rule matched")}


def test_rereview_pass_rules(cv: Converge) -> None:
    rereview = {"lenses": {"default": {"report_if": [{"impact": ["security"]}]}}}
    wrong, security = _build(cv, {"impact": "wrong-output"}, {"impact": "security"},
                             config={"cutoff": {"rereview": rereview}}, extra=("--pass", "2"))
    assert _results(cv) == {wrong: ("follow-up", "no rule matched"),
                            security: ("finding", "report_if[0]")}


def test_report_rules_report_a_claim_below_the_rules(cv: Converge) -> None:
    tagged, other, plain = _build(
        cv,
        {"rule": "R002", "impact": "cosmetic"},
        {"rule": "R003", "impact": "cosmetic"},
        {"impact": "cosmetic"},
        config={"cutoff": {"report_rules": ["R002"]}})
    assert _results(cv) == {tagged: ("finding", "report_rules[R002]"),
                            other: ("follow-up", "no rule matched"),
                            plain: ("follow-up", "no rule matched")}


def test_report_rules_default_empty(cv: Converge) -> None:
    (tagged,) = _build(cv, {"rule": "R002", "impact": "cosmetic"})
    assert _results(cv) == {tagged: ("follow-up", "no rule matched")}


def test_report_rules_claim_is_exempt_from_the_per_lens_cap(cv: Converge) -> None:
    top, tagged, past = _build(
        cv,
        {"impact": "security"},
        {"rule": "R002", "impact": "cosmetic"},
        {"impact": "wrong-output"},
        config={"cutoff": {"report_rules": ["R002"]}, "caps": {"per_lens": {"default": 1}}})
    assert _results(cv) == {top: ("finding", "report_if[0]"),
                            tagged: ("finding", "report_rules[R002]"),
                            past: ("follow-up", "per-lens cap 1 (correctness)")}


def test_report_rules_claims_take_no_cap_slot(cv: Converge) -> None:
    ids = _build(
        cv,
        *({"rule": "R002", "impact": "security"} for _ in range(2)),
        *({"impact": "wrong-output"} for _ in range(2)),
        config={"cutoff": {"report_rules": ["R002"]}, "caps": {"per_lens": {"default": 2}}})
    results = _results(cv)
    assert [results[cid] for cid in ids] == [("finding", "report_rules[R002]")] * 2 + [
        ("finding", "report_if[0]")] * 2


def test_per_lens_cap_ranks_within_the_lens(cv: Converge) -> None:
    ids = _build(
        cv,
        *({"impact": impact} for impact in ("wrong-output", "security", "data-loss", "security")),
        {"lens": "security", "impact": "wrong-output"},
        config={"caps": {"per_lens": {"default": 3}}})
    results = _results(cv)
    assert results[ids[0]] == ("follow-up", "per-lens cap 3 (correctness)")
    assert {results[cid][0] for cid in ids[1:]} == {"finding"}


def test_killed_unverified_and_cut_none_rows(cv: Converge) -> None:
    cv.ready(cut="before", claims=3)
    cv.rate("F001", "before", impact="wrong-output")
    cv.rate("F002", "before", impact="wrong-output")
    cv.rate("F003", "before", impact="cosmetic")
    cv.batch_1("F001", refuted=(BATCH_1[0],))
    cv.finish_checks()
    assert cv.append("reply", FINDER, claim="F001", batch=1, stance="withdraw") == []
    cv.no_refutation("F002")
    rows = _rows(cv)
    assert rows["F001"] == {"claim": "F001", "status": "killed", "cut": "no",
                            "result": "killed", "rank": 3, "reason": "killed"}
    assert rows["F002"]["result"] == "finding"
    assert rows["F003"] == {"claim": "F003", "status": "unverified", "cut": "yes",
                            "result": "follow-up", "rank": 2, "reason": "unverified"}


def test_cut_none_rows_are_findings(cv: Converge) -> None:
    cv.ready(cut="none")
    cv.no_refutation()
    assert _rows(cv)["F001"] == {"claim": "F001", "status": "survived", "cut": "no",
                                 "result": "finding", "rank": 1, "reason": "cut none"}


# -- the cutoff event ---------------------------------------------------------------


def test_cutoff_closes_the_slate(cv: Converge) -> None:
    _build(cv, {"impact": "security"})
    assert protocol.slate_phase(_slate(cv)) == "cutoff"
    assert _write_cutoff(cv) == []
    slate = _slate(cv)
    assert protocol.slate_phase(slate) == "done" and slate.cutoff_valid
    assert slate.cutoff is not None and slate.cutoff["results"] == list(_rows(cv).values())
    assert has_problem(_write_cutoff(cv), 'cutoff:', 'phase done', 'phase cutoff')


def test_cutoff_is_invalid_after_a_later_event(cv: Converge) -> None:
    _build(cv, {"impact": "security"})
    assert _write_cutoff(cv) == []
    assert cv.append("find-run", FINDER, lens="correctness", angle="broken-write", tell="t",
                     searches="s", positive_control="p", result="none") == []
    slate = _slate(cv)
    assert not slate.cutoff_valid and protocol.slate_phase(slate) == "cutoff"
    assert _write_cutoff(cv) == []


def test_cutoff_refused_with_open_claims(cv: Converge) -> None:
    cv.ready(claims=2)
    cv.no_refutation("F001")
    problems = _write_cutoff(cv)
    assert any(all(part in problem for part in ('cutoff:', 'phase attack', 'phase cutoff')) for problem in problems)
    assert any(all(part in problem for part in ('cutoff:', 'open claims', 'F002', 'attack')) for problem in problems)


def test_cutoff_refused_from_an_agent(cv: Converge) -> None:
    _build(cv, {"impact": "security"})
    results = protocol.cutoff_results(protocol.compute_cutoff(_slate(cv)))
    problems = cv.append("cutoff", MAIN, results=results)
    assert any((f"cutoff is computed by `{GEAR_COMMAND} cutoff` only; it is rejected from --as input") in problem for problem in problems)


def test_cutoff_results_must_match_the_recompute(cv: Converge) -> None:
    _build(cv, {"impact": "security"})
    results = protocol.cutoff_results(protocol.compute_cutoff(_slate(cv)))
    results[0]["result"] = "follow-up"
    problems = cv.append("cutoff", model.CONVERGE_AGENT, results=results)
    assert any(("cutoff: results differ from the computed cutoff") in problem for problem in problems)


def test_hand_edited_cutoff_is_refused_on_replay(cv: Converge) -> None:
    _build(cv, {"impact": "cosmetic"})
    assert _write_cutoff(cv) == []
    lines = cv.path().read_text().splitlines()
    event = json.loads(lines[-1])
    event["results"][0]["result"] = "finding"
    lines[-1] = json.dumps(event)
    cv.path().write_text("\n".join(lines) + "\n")
    assert "results differ from the computed cutoff" in cv.refused("status", "s1")


# -- converged -----------------------------------------------------------------------


def _dispute(cv: Converge) -> None:
    cv.batch_1("F001", refuted=(BATCH_1[0],))
    cv.finish_checks()
    for n, (kind, fields) in enumerate((("reply", {"stance": "rebut"}),
                                        ("verdict", {"verdict": "reject-reply", "evidence": "b"}))):
        agent = R1 if kind == "verdict" else FINDER
        if kind == "reply":
            fields = {**fields, "evidence": f"e{n}", "evidence_sha256": ledger.evidence_hash(f"e{n}")}
        assert cv.append(kind, agent, claim="F001", batch=1, **fields) == []
    cv.fresh_eye("F001")


def test_converged_needs_the_cutoff(cv: Converge) -> None:
    cv.ready()
    cv.no_refutation()
    assert not protocol.converged(_slate(cv))
    assert _write_cutoff(cv) == []
    assert protocol.converged(_slate(cv))


def test_a_disputed_finding_is_not_converged(cv: Converge) -> None:
    cv.ready(cut="after")
    _dispute(cv)
    cv.rate("F001", impact="security")
    assert _write_cutoff(cv) == []
    assert _rows(cv)["F001"]["status"] == "disputed"
    assert not protocol.converged(_slate(cv))


def test_a_disputed_follow_up_is_converged(cv: Converge) -> None:
    cv.ready(cut="after")
    _dispute(cv)
    cv.rate("F001", impact="cosmetic")
    assert _write_cutoff(cv) == []
    assert (_rows(cv)["F001"]["status"], _rows(cv)["F001"]["cut"]) == ("disputed", "yes")
    assert protocol.converged(_slate(cv))
