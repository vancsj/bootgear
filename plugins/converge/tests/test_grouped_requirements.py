"""Grouped product evidence through public commands."""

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
    shown = run.call("review-check", "--show", participant="r1", route=CONVERGE)["requirements"]
    return write(run, seat, {"comparison": {"inventory": shown["inventory"], "missing": list(missing), "check": "Read request against every quote.",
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
    for command in ("render", "status"):
        prose = run.converge(command, prose=True).stdout
        assert "Q1 Keep zero." in prose and "Q1 fail F001" in prose
        assert "Q4 Keep three." in prose and "Q4 unchecked preview: connection refused" in prose
        assert "passed=2" in prose and "Keep one." not in prose and "Keep two." not in prose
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


@pytest.mark.parametrize("quote", ["Keep\nzero.", "Keep\r\nzero."])
def test_writer_links_a_multiline_peer_failure(run: Run, quote):
    opened(run, finders=2, request="Keep\r\nzero.")
    work = run.call("poll", participant="finder")
    extra = {**file_action(run, work, angle="route-1"), "requirement": quote}
    payload = evidence([quote], failed={"Q1": "actions[0]"}, complete=True)
    run.act("finder", work, [extra, *find_actions(run, work), {**run.inputs(work, "review-check")[0], "requirements": payload}])
    assert expanded(run)[1]["rows"][0]["claim"] == "F001"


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
    for command in ("render", "status"):
        prose = run.converge(command, prose=True).stdout
        assert "Q3 Keep two." in prose and "Q4 Keep three." in prose and "OPEN Q3, Q4" in prose
    write(run, "finder", {"complete": True})
    payload = evidence(QUOTES[1:], passed=["Q1", "Q2", "Q3"], complete=True)
    payload["affected"] = [QUOTES[1]]
    write(run, "finder", payload)
    report = expanded(run)[1]
    assert [row["quote"] for row in report["rows"]] == QUOTES
    assert [row["checked_pass"] for row in report["rows"]] == [2, 3, 3, 3]
    assert report["rows"][0]["slate"] == first["slate"]
    assert report["rows"][1]["slate"] == second["slate"]
    prose = run.converge("render", "--full", prose=True).stdout
    assert "[finder pass 2]" in prose and "[finder pass 3]" in prose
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


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
@pytest.mark.parametrize("command", ["review-check", "act"])
def test_direct_comparison_binds_the_shown_inventory(cv, host, command):
    cv.init("s1", "example", "orch", "--request", "Keep zero. Keep one.")
    path = cv.root / "evidence.json"
    def record(value, actor="finder", code=0):
        action = {"requirements": value}
        verb = command if actor == "r1" else "review-check"
        if verb == "act":
            action = {"actions": [{**action, "slate": "s1", "source_seq": len(cv.events()),
                                    "role": actor, "action": "review-check"}]}
        path.write_text(json.dumps(action))
        return cv(*cv.with_dir(verb, "s1", "--as", actor, "--input", str(path)), code=code,
                  env={"BOOTGEAR_HOST": host})
    record(evidence(QUOTES[:1], passed=["Q1"], complete=True))
    shown = json.loads(cv(*cv.with_dir("review-check", "s1", "--as", "r1", "--show", "--json"),
                          env={"BOOTGEAR_HOST": host}).stdout)["requirements"]
    assert shown.get("inventory")
    record(evidence(QUOTES[1:2], passed=["Q1"], complete=True))
    audit = {"missing": [], "check": "Read shown inventory.", "result": "All duties listed."}
    before = cv.path().read_bytes()
    record({"comparison": audit}, "r1", code=2)
    assert cv.path().read_bytes() == before
    audit["inventory"] = shown["inventory"]
    record({"comparison": audit}, "r1", code=2)
    assert cv.path().read_bytes() == before
    shown = json.loads(cv(*cv.with_dir("review-check", "s1", "--as", "r1", "--show", "--json"),
                          env={"BOOTGEAR_HOST": host}).stdout)["requirements"]
    audit["inventory"] = shown["inventory"]
    record({"comparison": audit}, "r1")


def test_distinct_failure_checks_share_one_quote_in_one_act(run: Run):
    opened_slate = opened(run, finders=2)
    work = run.call("poll", participant="finder")
    extra = file_action(run, work, angle="route-1")
    extra["requirement"] = QUOTES[0]
    other = {**extra, "loc": "sample.py:2", "trigger": "Call the second route."}
    payload = evidence(failed={"Q1": "actions[0]"}, complete=True)
    payload["results"]["C2"] = {"check": "Read second route.", "result": "Second value lost.", "fail": {"Q1": "actions[1]"}}
    payload["results"]["C3"] = {"check": "Read other routes.", "result": "Other values kept.", "pass": ["Q2", "Q3", "Q4"]}
    before = run.ledger(opened_slate["slate"])
    for conflict in ({"pass": ["Q1"]}, {"unchecked": {"Q1": {"mechanism": "preview", "diagnostic": "refused"}}}):
        invalid = copy.deepcopy(payload)
        invalid["results"]["C4"] = {"check": "Read route again.", "result": "Conflicting result.", **conflict}
        run.converge("act", "--input", "-", participant="finder", code=2, body=json.dumps({
            "assignment_id": work["assignment_id"], "actions": [extra, other, *find_actions(run, work),
                {**run.inputs(work, "review-check")[0], "requirements": invalid}]}))
        assert run.ledger(opened_slate["slate"]) == before
    run.act("finder", work, [extra, other, *find_actions(run, work),
                             {**run.inputs(work, "review-check")[0], "requirements": payload}])
    assert {row["claim"] for row in expanded(run)[1]["rows"][0]["failures"]} == {"F001", "F002"}


def test_explicit_inventory_keeps_authorized_pass_details_and_comparison(run: Run):
    opened(run)
    write(run, "finder", evidence(passed=["Q1", "Q2", "Q3", "Q4"], complete=True, marker="detailed-check-marker"))
    prose = run.converge("review-check", "--show", participant="finder", prose=True).stdout
    assert "C1" in prose and "Q1" in prose
    assert "finder" in prose and "Execute detailed-check-marker." in prose and "Observed detailed-check-marker." in prose
    compare(run)
    main = run.converge("review-check", "--show", prose=True).stdout
    assert "Read request against every quote." in main and "Compared all source requirements." in main
    reader = run.converge("review-check", "--show", participant="r1", prose=True).stdout
    assert "detailed-check-marker" not in reader
    full = run.call("review-check", "--show", participant="finder", route=CONVERGE)
    assert "detailed-check-marker" in json.dumps(full)


@pytest.mark.parametrize("context", ["current", "inherited", "live-link"])
@pytest.mark.parametrize("outcome", ["pass", "unchecked"])
def test_peer_withdrawal_needs_a_fresh_writer_pass(run: Run, context, outcome):
    passed = evidence(passed=["Q1", "Q2", "Q3", "Q4"], complete=True)
    first = opened(run, finders=2, snapshot=("--snapshot", "--pass", "2"))
    if context == "inherited":
        submit(run, "finder", run.call("poll", participant="finder"), passed)
        submit(run, "finder-2", run.call("poll", participant="finder-2"))
        settle_reader(run)
        run.converge("cutoff")
        run.converge("finish")
        second = run.open("--lenses", "example", "--snapshot", "--pass", "3", "--since", first["slate"])
        for member in second["participants"]:
            if member["seat"] in {"finder", "finder-2", "r1"}:
                run.call("join", member["invitation"], participant=member["seat"])
    writer_work = run.call("poll", participant="finder")
    peer = run.call("poll", participant="finder-2")
    submit(run, "finder", writer_work, {"complete": True, "affected": []} if context == "inherited" else passed)
    peer_evidence = evidence(QUOTES[:1], failed={"Q1": "actions[0]"}, marker="private-peer-evidence")
    filings = [file_action(run, peer)]
    if context == "live-link":
        filings.append({**filings[0], "loc": "sample.py:2", "trigger": "Call second route."})
        peer_evidence["results"]["C2"] = {"check": "Read second route.", "result": "Second value lost.",
                                           "fail": {"Q1": "actions[1]"}}
    run.act("finder-2", peer, [*filings, *find_actions(run, peer),
        {**run.inputs(peer, "review-check")[0], "requirements": peer_evidence}])
    fixed = run.call("poll", participant="r1")
    checks = run.inputs(fixed, "no-refutation")[0]
    attack = {**run.inputs(fixed, "attack")[0], **{k: v for k, v in SEARCH.items() if k != "result"},
              "angle": checks["checks"][0]["angle"], "evidence": "The cited route keeps its value."}
    rest = [{**check, **{k: v for k, v in SEARCH.items() if k != "result"}, "evidence": "Read route."}
            for check in checks["checks"][1:]]
    remaining = [{**value, "checks": [{**check, **{k: v for k, v in SEARCH.items() if k != "result"},
                  "evidence": "Read route."} for check in value["checks"]]}
                 for value in run.inputs(fixed, "no-refutation")[1:]]
    run.act("r1", fixed, [attack, *([{**checks, "checks": rest}] if rest else []), *remaining])
    fresh = run.call("poll", participant="r1")
    run.act("r1", fresh, [*[{**value, "last": True, "checks": [{**check, "angle": "another-source", "tell": "Route exists.",
        "searches": "Read route.", "positive_control": "Input exists.", "evidence": "Value remains."} for check in value["checks"]]}
        for value in run.inputs(fresh, "no-refutation")],
        *[{**action, "requirements": {"comparison": {"missing": [], "check": "Read source request.",
            "result": "All duties listed."}}} for action in run.inputs(fresh, "review-check")]])
    reply = run.call("poll", participant="finder-2")
    old_page = run.call("review-check", "--show", "--offset", "0", route=CONVERGE)
    run.act("finder-2", reply, [{**run.inputs(reply, "reply")[0], "stance": "withdraw"}])
    new_page = run.call("review-check", "--show", "--offset", "0", route=CONVERGE)
    assert expanded(run)[1]["rows"][0]["outcome"] == ("fail" if context == "live-link" else "open")
    private = run.call("review-check", "--show", participant="finder", route=CONVERGE)["requirements"]
    assert "Q1" in private["pending"]
    assert "private-peer-evidence" not in json.dumps(private)
    fresh_check = passed if outcome == "pass" else evidence(passed=["Q2", "Q3", "Q4"],
        unchecked={"Q1": {"mechanism": "preview", "diagnostic": "fresh access denied"}}, complete=True)
    write(run, "finder", fresh_check)
    slate, report = expanded(run)
    row = report["rows"][0]
    if context == "live-link":
        assert {link["claim"] for link in row["failures"]} == {"F002"}
    else:
        assert row["outcome"] == outcome and row["slate"] == slate.slate_id
    if outcome == "unchecked":
        public = run.call("review-check", "--show", participant="finder", route=CONVERGE)["requirements"]
        assert "fresh access denied" in json.dumps(public)
        assert "fresh access denied" in run.converge("render", prose=True).stdout
    assert old_page["source_seq"] != new_page["source_seq"]
    settle_reader(run)
    run.converge("cutoff")
    assert run.call("gate", route=CONVERGE)["ok"]
