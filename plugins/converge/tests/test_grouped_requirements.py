"""Grouped product evidence through public commands (test-standard R004, R006)."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from bootgear_cli import coordination
from converge import ledger, review_evidence
from test_fix_check_finish import CONVERGE, Run, run

__all__ = ["run"]
QUOTES = ["Keep zero.", "Keep one.", "Keep two.", "Keep three."]
SEARCH = {"tell": "The route accepts a value.", "searches": "Read the route.",
          "positive_control": "The value reaches the route.", "result": "none"}
FINDING = {"loc": "sample.py:1", "claim": "The route loses its value.", "trigger": "Call the route.",
           "evidence": "The route returns no value.", "tier": "traced"}


def opened(run: Run, *, finders=1, gap=False, request=None, snapshot=()):
    (run.tmp / "converge.yaml").write_text(
        f"steps: {{cut: none, escalate: false, gap_hunt: {str(gap).lower()}}}\n"
        f"parallelism: {{finder: {finders}, r1: 1, r2: 1, max_workers: 6}}\n")
    (run.tmp / "angles.yaml").write_text("".join(
        f"- {{id: route-{index}, tag: find, lens: example, tell: route, asks: caller}}\n"
        for index in range(finders)))
    run.call("init")
    result = run.open("--lenses", "example", "--request", request or " ".join(QUOTES), *snapshot)
    for member in result["participants"]:
        if member["role"] in {"finder", "r1", "gap-hunter"}:
            run.call("join", member["invitation"], participant=member["seat"])
    return result


def evidence(quotes=QUOTES, *, passed=(), failed=None, unchecked=None, complete=None, label="C1", marker="probe"):
    result: dict[str, Any] = {"check": f"Execute {marker}.", "result": f"Observed {marker}."}
    if passed:
        result["pass"] = list(passed)
    if failed:
        result["fail"] = failed
    if unchecked:
        result["unchecked"] = unchecked
    payload = {"quotes": list(quotes), "results": {label: result}}
    if complete is not None:
        payload["complete"] = complete
    return payload


def write(run: Run, seat, payload, *, code=0):
    return run.converge("review-check", "--input", "-", participant=seat,
                        body=json.dumps({"requirements": payload}), code=code)


def expanded(run: Run, actor=None):
    store = coordination.observe(coordination.Caller(run.root, "main-a", run.host, None))
    assert store is not None
    active = coordination.active_slate(store)
    assert active is not None
    slate = ledger.read(store.path / "slates" / f"{active['id']}.jsonl", active["id"], workflow=active["workflow"])
    return slate, review_evidence.report(slate, actor)


def find_actions(run: Run, work):
    return [{**value, **SEARCH} for value in run.inputs(work, "find-run")]


def file_action(run: Run, work, *, angle=None, marker="source"):
    options = run.inputs(work, "file")
    value = next(value for value in options if angle is None or value.get("angle") == angle)
    return {**value, **FINDING, "evidence": marker,
            **({"lens": "example", "angle": "gap-route"} if work["executor_seat"] == "gap-hunter" else {})}


def submit(run: Run, seat, work, payload=None, *, file=False, angle=None, marker="source", complete=True):
    actions = [file_action(run, work, angle=angle, marker=marker)] if file else []
    actions.extend(find_actions(run, work))
    if payload is not None:
        actions.append({**run.inputs(work, "review-check")[0], "requirements": payload})
    return run.act(seat, work, actions, complete=complete)


def compare(run: Run, *, missing=(), seat="r1"):
    return write(run, seat, {"comparison": {"missing": list(missing), "check": "Read request against every quote.",
                                           "result": "Compared all source requirements."}})


def settle_reader(run: Run):
    while (work := run.call("poll", participant="r1")).get("kind") == "assignment":
        actions = []
        for value in run.inputs(work, "no-refutation"):
            checks = [{**check, "angle": check["angle"] or "independent-route", "tell": "The route is reachable.",
                       "evidence": "The input reaches the return statement.", "searches": "Read the route.",
                       "positive_control": "The input value is present."} for check in value["checks"]]
            actions.append({**value, "checks": checks, **({"last": True} if value["batch"] == "fresh-eye" else {})})
        actions.extend({**value, "requirements": {"comparison": {"missing": [],
                        "check": "Read the source request and every quote.", "result": "All product duties are listed."}}}
                       for value in run.inputs(work, "review-check"))
        run.act("r1", work, actions)


def test_mixed_result_resolves_once_in_the_finder_batch(run: Run):
    opened(run)
    work = run.call("poll", participant="finder")
    payload = evidence(passed=["Q2", "Q3"], failed={"Q1": "actions[0]"}, complete=True, marker="shared-private")
    payload["results"]["C2"] = {"check": "Request preview.", "result": "Preview refused.",
                                "unchecked": {"Q4": {"mechanism": "preview", "diagnostic": "connection refused"}}}
    receipt = submit(run, "finder", work, payload, file=True)
    counts = next(event["requirements"] for event in receipt["events"] if "requirements" in event)
    assert counts["results"] == 2 and "checks" not in counts
    slate, report = expanded(run)
    assert [row["outcome"] for row in report["rows"]] == ["fail", "pass", "pass", "unchecked"]
    assert [row["ref"] for row in report["rows"]] == ["C1", "C1", "C1", "C2"]
    assert all(row["slate"] == slate.slate_id and row["reader"] == "finder" for row in report["rows"])
    assert report["rows"][0]["claim"] == "F001"
    assert report["rows"][3]["unavailable"]["diagnostic"] == "connection refused"
    comparison = run.call("poll", participant="r1")
    assert "shared-private" not in json.dumps(comparison)
    assert not run.inputs(comparison, "file")
    raw = run.call("review-check", "--show", participant="finder", route=CONVERGE)
    assert json.dumps(raw).count("Observed shared-private.") == 1


def test_empty_inventory_needs_r1_comparison(run: Run):
    opened(run, request="Read this note.")
    write(run, "finder", {"quotes": [], "results": {}, "complete": True})
    work = run.call("poll", participant="finder")
    submit(run, "finder", work)
    run.converge("cutoff")
    run.converge("finish", code=2)
    before = run.ledger(expanded(run)[0].slate_id)
    for seat in ("finder",):
        write(run, seat, {"comparison": {"missing": [], "check": "Read the note.", "result": "No product duties."}}, code=2)
    assert run.ledger(expanded(run)[0].slate_id) == before
    compare(run)
    run.converge("cutoff")
    assert run.call("finish", route=CONVERGE)["status"] == "finished"


def test_empty_comparison_cannot_precede_the_writer_record(run: Run):
    result = opened(run, request="Read this note.")
    before = run.ledger(result["slate"])
    write(run, "r1", {"comparison": {"missing": [], "check": "Read the note.", "result": "No product duties."}}, code=2)
    assert run.ledger(result["slate"]) == before
    write(run, "finder", {"quotes": [], "results": {}, "complete": True})
    assert not expanded(run)[1]["inventory_compared"]


@pytest.mark.parametrize("kind", ["unknown", "duplicate", "missing-check", "blank-result", "missing-diagnostic", "bare-pass", "old-checks"])
def test_invalid_result_refuses_without_writing(run: Run, kind):
    result = opened(run)
    payload = evidence(passed=["Q1"], complete=True)
    row = payload["results"]["C1"]
    if kind == "unknown":
        row["pass"] = ["Q5"]
    elif kind == "duplicate":
        payload["results"]["C2"] = copy.deepcopy(row)
    elif kind == "missing-check":
        del row["check"]
    elif kind == "blank-result":
        row["result"] = " "
    elif kind == "missing-diagnostic":
        row.pop("pass")
        row["unchecked"] = {"Q1": {"mechanism": "preview"}}
    elif kind == "bare-pass":
        row["pass"] = True
    else:
        payload = {"checks": [{"quote": QUOTES[0], "check": "probe", "result": "kept", "outcome": "pass"}]}
    before = run.ledger(result["slate"])
    write(run, "finder", payload, code=2)
    assert run.ledger(result["slate"]) == before


def test_writer_files_a_peer_product_failure_without_claiming_peer_coverage(run: Run):
    result = opened(run, finders=2)
    work = run.call("poll", participant="finder")
    extra = next(value for value in run.inputs(work, "file") if value["angle"] == "route-1")
    extra.update(FINDING, requirement=QUOTES[0])
    payload = evidence(passed=["Q2", "Q3", "Q4"], failed={"Q1": "actions[0]"}, complete=True)
    before = run.ledger(result["slate"])
    body = {"assignment_id": work["assignment_id"], "actions": [extra, *find_actions(run, work)]}
    run.converge("act", "--input", "-", participant="finder", body=json.dumps(body), code=2)
    assert run.ledger(result["slate"]) == before
    wrong = evidence(passed=["Q1", "Q3", "Q4"], failed={"Q2": "actions[0]"}, complete=True)
    body["actions"].append({**run.inputs(work, "review-check")[0], "requirements": wrong})
    run.converge("act", "--input", "-", participant="finder", body=json.dumps(body), code=2)
    assert run.ledger(result["slate"]) == before
    receipt = run.act("finder", work, [extra, *find_actions(run, work),
                       {**run.inputs(work, "review-check")[0], "requirements": payload}])
    assert receipt["assignment"]["status"] == "complete"
    peer = run.call("poll", participant="finder-2")
    assert run.inputs(peer, "find-run")[0]["angle"] == "route-1"
    slate, report = expanded(run)
    assert review_evidence.writer(slate) == "finder" and report["rows"][0]["claim"] == "F001"
    assert "route-1" in json.dumps(peer)


def test_two_independent_failure_links_reach_cutoff_and_gate(run: Run):
    opened(run, finders=2, gap=True)
    writer = run.call("poll", participant="finder")
    peer = run.call("poll", participant="finder-2")
    passed = evidence(passed=["Q1", "Q2", "Q3", "Q4"], complete=True)
    submit(run, "finder", writer, passed)
    submit(run, "finder-2", peer, evidence(QUOTES[:1], failed={"Q1": "actions[0]"}, marker="peer-one"), file=True)
    gap = run.call("poll", participant="gap-hunter")
    submit(run, "gap-hunter", gap, evidence(QUOTES[:1], failed={"Q1": "actions[0]"}, marker="peer-two"), file=True)
    write(run, "finder", passed)
    slate, report = expanded(run)
    assert report["failed"] == 1
    assert {row["claim"] for row in report["rows"][0]["failures"]} == {"F001", "F002"}
    assert review_evidence.problems(slate)
    run.converge("finish", code=2)
    settle_reader(run)
    run.converge("cutoff")
    assert {claim["id"]: claim["result"] for claim in run.call("status", route=CONVERGE)["claims"]} == {
        "F001": "finding", "F002": "finding"}
    assert run.call("gate", route=CONVERGE)["ok"]
    finished = run.call("finish", route=CONVERGE)
    assert finished["status"] == "finished"
    coverage = finished["requirements"]
    assert (coverage["passed"], coverage["failed"]) == (3, 1)
    assert {c["fail"]["Q1"] for c in coverage["results"].values() if "fail" in c} == {"F001", "F002"}


def test_secondary_checks_cannot_link_another_finders_claim(run: Run):
    result = opened(run, finders=2)
    writer = run.call("poll", participant="finder")
    submit(run, "finder", writer, evidence(passed=["Q1", "Q2", "Q3", "Q4"], complete=True), file=True)
    before = run.ledger(result["slate"])
    write(run, "finder-2", evidence(QUOTES[:1], failed={"Q1": "F001"}), code=2)
    assert run.ledger(result["slate"]) == before


def test_reused_check_labels_keep_distinct_provenance(run: Run):
    opened(run)
    write(run, "finder", evidence(QUOTES[:1], passed=["Q1"], complete=True, marker="first-source"))
    write(run, "finder", evidence(QUOTES[1:2], passed=["Q1"], marker="second-source"))
    report = expanded(run)[1]
    assert {row["ref"] for row in report["rows"]} == {"C1"}
    assert len({row["seq"] for row in report["rows"]}) == 2
    public = run.call("review-check", "--show", participant="finder", route=CONVERGE)["requirements"]
    assert len(public["results"]) == 2


def test_patch_keeps_unaffected_passes_and_rechecks_other_outcomes(run: Run):
    (run.project / "sample.py").write_text("value = 1\n")
    first = opened(run, snapshot=("--snapshot", "--pass", "2"))
    finder = run.call("poll", participant="finder")
    payload = evidence(passed=["Q1", "Q2"], failed={"Q4": "actions[0]"},
                       unchecked={"Q3": {"mechanism": "preview", "diagnostic": "connection refused"}}, complete=True)
    submit(run, "finder", finder, payload, file=True)
    settle_reader(run)
    run.converge("cutoff")
    run.converge("finish")
    (run.project / "sample.py").write_text("value = 2\n")
    second = run.open("--lenses", "example", "--snapshot", "--pass", "3", "--since", first["slate"])
    for member in second["participants"]:
        if member["seat"] in {"finder", "r1"}:
            run.call("join", member["invitation"], participant=member["seat"])
    report = expanded(run)[1]
    assert [row["outcome"] for row in report["rows"]] == ["pass", "pass", "open", "open"]
    write(run, "finder", {"complete": True})
    payload = evidence(QUOTES[1:], passed=["Q1", "Q2", "Q3"], complete=True)
    payload["affected"] = [QUOTES[1]]
    write(run, "finder", payload)
    report = expanded(run)[1]
    assert [row["quote"] for row in report["rows"]] == QUOTES
    assert [row["checked_pass"] for row in report["rows"]] == [2, 3, 3, 3]
    assert report["rows"][0]["slate"] == first["slate"]
    assert report["rows"][1]["slate"] == second["slate"]
    write(run, "finder", {"affected": [QUOTES[0]]})
    assert expanded(run, "finder")[1]["rows"][0]["outcome"] == "open"


@pytest.mark.parametrize("source", ["finder-2", "gap-hunter"])
@pytest.mark.parametrize("failure_first", [False, True])
def test_peer_failures_survive_either_writer_order(run: Run, source, failure_first):
    opened(run, finders=2, gap=source == "gap-hunter")
    writer = run.call("poll", participant="finder")
    peer = run.call("poll", participant="finder-2")
    passed = evidence(passed=["Q1", "Q2", "Q3", "Q4"], complete=True, marker="writer-private")
    failed = evidence(QUOTES[:1], failed={"Q1": "actions[0]"}, marker="peer-private")
    if source == "gap-hunter":
        submit(run, "finder", writer, None if failure_first else passed)
        submit(run, "finder-2", peer)
        peer = run.call("poll", participant=source)
    elif not failure_first:
        submit(run, "finder", writer, passed)
    submit(run, source, peer, failed, file=True)
    if failure_first:
        if source == "finder-2":
            submit(run, "finder", writer, passed)
        else:
            write(run, "finder", passed)
    slate, report = expanded(run)
    row = report["rows"][0]
    assert row["outcome"] == "fail" and report["failed"] == 1
    assert {item["claim"] for item in row["failures"]} == {"F001"}
    assert {item["reader"] for item in row["failures"]} == {source}
    assert "peer-private" not in json.dumps(expanded(run, "finder")[1])
    assert "writer-private" not in json.dumps(expanded(run, "r1")[1])
    before = run.ledger(slate.slate_id)
    write(run, source, passed, code=2)
    assert run.ledger(slate.slate_id) == before


def test_new_quote_invalidates_the_fixed_reader_comparison(run: Run):
    result = opened(run)
    write(run, "finder", evidence(QUOTES[:1], passed=["Q1"], complete=True))
    audit = run.call("poll", participant="r1")
    write(run, "finder", evidence(QUOTES[1:2], passed=["Q1"], complete=True))
    before = run.ledger(result["slate"])
    action = run.inputs(audit, "review-check")[0]
    action["requirements"] = {"comparison": {"missing": [], "check": "Read current quotes.", "result": "All listed."}}
    run.converge("act", "--input", "-", participant="r1", body=json.dumps({
        "assignment_id": audit["assignment_id"], "actions": [action]}), code=2)
    assert run.ledger(result["slate"]) == before
    write(run, "finder", {"complete": True})
    assert not expanded(run)[1]["inventory_compared"]
