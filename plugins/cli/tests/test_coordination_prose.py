"""Public work pages and action receipts across hosts."""
from __future__ import annotations

import json
import re
import shlex

import pytest

from .gear_test_support import batch_body, recover_output
from .test_coordination import coordination, include_pi
from .test_coordination_act import CONVERGE, FILE, RUN, Slate, pick

__all__ = ["coordination"]


@include_pi
def test_long_evidence_returns_next_assignment_first_without_echo(coordination):
    review = Slate(coordination, steps="cut: none, escalate: true, gap_hunt: false")
    first = review.poll("finder")
    evidence = "Unique observation 界. " * 650
    filing = {**pick(first, "file"), **FILE, "evidence": evidence}
    run = {**pick(first, "find-run"), **RUN, "result": ["actions[0]"]}
    text = review.call("main-a", "act", "--input", "-", participant="finder", route=CONVERGE, prose=True,
                       body=batch_body(first, [filing, run]))
    assert "Unique observation" not in text
    assert FILE["claim"] not in text and FILE["trigger"] not in text
    assert text.index("escalate") < text.index("FILE seq=2 F001")
    assert "CLAIM claim=F001" in text and f"COMPLETE {first['assignment_id']}" in text
    assert "act --input" in text.split("next: ")[-1]
    assert len(text.encode()) <= 10500

    def fetch(kind, identifier, offset, presentation):
        page = review.call("main-a", "lookup", kind, identifier, "--offset", str(offset),
                           "--presentation", str(presentation), participant="finder")
        if page["next_offset"] is not None:
            assert "--json" in page["next"]
        return page

    result = review.act("finder", first, filing, run)
    assert "--json" in result["next"]
    retry = recover_output(result, fetch)
    assert retry["events"][0]["evidence"] == evidence
    assert retry["events"][0]["saved"]
    assert retry["next_work"]["assignment_id"] in text
    review.call("main-a", "release", "finder")
    seat = review.call("main-a", "replace", "finder")
    review.call("main-a", "join", seat["invitation"], participant="replacement")
    poll = review.call("main-a", "poll", participant="replacement", prose=True)
    work = "".join(pages(review.call, "replacement", poll))
    assert FILE["claim"] in work and FILE["trigger"] in work and evidence in work
    before = review.snapshot()
    review.call("main-a", "lookup", "work", first["assignment_id"], participant="finder", prose=True,
                error="participant has no seat")
    assert review.snapshot() == before


def pages(call, seat, text):
    """Use the exact continuation from each public page."""
    seen = set()
    while True:
        body, _, step = text.rpartition("next: ")
        yield body
        if " --offset " not in step:
            yield step
            return
        assert step not in seen
        seen.add(step)
        argv = shlex.split(step)
        assert argv[-1] == "--prose"
        start = argv.index("lookup") if "lookup" in argv else argv.index("review-check")
        route = ("cli", "coordination") if argv[start] == "lookup" else CONVERGE
        text = call("main-a", *argv[start:-1], route=route, participant=seat, prose=True)


@include_pi
def test_whole_claims_group_angles_and_accept_printed_indexes(coordination):
    review = Slate(coordination, join=("finder", "r1"))
    first = review.poll("finder")
    evidence = [f"Check {i} " + "界" * length for i, length in enumerate((1600, 4100, 1300))]
    files = [{**pick(first, "file"), **FILE, "loc": f"sample.py:{i}", "claim": f"Lost value {i}.", "evidence": text}
             for i, text in enumerate(evidence, 1)]
    review.act("finder", first, *files, {**pick(first, "find-run"), **RUN,
               "result": ["actions[0]", "actions[1]", "actions[2]"]})
    text = review.call("main-a", "poll", participant="r1", prose=True)
    *blocks, step = pages(review.call, "r1", text)
    assert "act --input" in step
    [assignment] = re.findall(r'"assignment_id":"(a\d+)"', step)
    combined = "".join(blocks)
    assert "work_page" not in combined and "{'" not in combined
    [owed] = re.findall(r"Owed by F001, F002, F003: (.*)", combined)
    angles = owed.split(", ")
    assert combined.count(", ".join(angles)) == 1
    angle = review.call("main-a", "lookup", "angle", angles[0], participant="r1")
    assert combined.count(json.loads(angle["text"])["asks"]) == 1
    actions = []
    for i, claim in enumerate(files, 1):
        [page] = [block for block in blocks if claim["evidence"] in block]
        assert claim["claim"] in page and claim["loc"] in page and claim["trigger"] in page
        if len(page.encode()) > 10500:
            assert i == 2 and page.startswith("F002 ")
        index = re.findall(r"no-refutation at=(\d+)", page.split(f"F{i:03} finding", 1)[1])[0]
        actions.append({"at": int(index), "checks": [{**RUN, "angles": angles[:i], "evidence": "Read the caller."}]})
    actions[0]["checks"][0]["evidence"] = "Read the caller. " * 700
    partial = review.act("r1", {"assignment_id": assignment}, *actions, complete=False)
    recovered = review.call("main-a", "lookup", "result", assignment, "--presentation", str(partial["presentation"]),
                            participant="r1", prose=True)
    assert recovered.rstrip().endswith("cli coordination poll")
    retry = review.call("main-a", "poll", participant="r1", prose=True)
    for i in range(1, 4):
        row = retry.split(f"F{i:03}", 1)[1].split("no-refutation at=", 1)[0]
        assert ", ".join(angles[i:]) in row and angles[i - 1] not in row


@include_pi
def test_embedded_work_and_large_receipts_recover_in_one_chain(coordination):
    review = Slate(coordination, steps="cut: none, escalate: true, gap_hunt: false")
    first = review.poll("finder")
    count = 135
    filings = [{**pick(first, "file"), **FILE, "loc": f"sample.py:{i + 1}"} for i in range(count)]
    run = {**pick(first, "find-run"), **RUN, "result": [f"actions[{i}]" for i in range(count)]}
    text = review.call("main-a", "act", "--input", "-", route=CONVERGE, participant="finder",
                       body=batch_body(first, [*filings, run]), prose=True)
    *blocks, step = pages(review.call, "finder", text)
    assert "escalate" in blocks[0] and "act --input" in step
    assert all(len(block.encode()) <= 10500 for block in blocks)
    combined = "".join(blocks)
    assert FILE["evidence"] not in combined
    assert combined.count("FILE seq=") == combined.count("CLAIM claim=") == count
    assert {int(index) for index in re.findall(r"escalate at=(\d+)", combined)} == set(range(0, 2 * count, 2))


@include_pi
def test_message_pages_return_ack_and_keep_utf8(coordination):
    review = Slate(coordination)
    message = "é界" * 4901
    sent = review.call("main-a", "send", "finder", message)
    text = review.call("main-a", "poll", participant="finder", prose=True)
    *blocks, step = pages(review.call, "finder", text)
    assert len(blocks) > 1 and all(len(block.encode()) <= 10500 for block in blocks)
    assert message in "".join(blocks).replace("\n", "")
    assert f"--ack {sent['message_id']}" in step


@include_pi
def test_brief_and_inventory_pages_keep_authorized_text(coordination):
    from .test_role_inputs import open_review

    limits = [f"Limit {i}. " + "紙" * 80 for i in range(60)]
    call, _, seats, _, private, request = open_review(coordination, limits=limits)
    call("main-a", "join", seats["finder"]["invitation"], participant="finder")
    text = call("main-a", "lookup", "brief", "finder", participant="finder", prose=True)
    *blocks, _ = pages(call, "finder", text)
    brief = "".join(blocks)
    assert len(blocks) > 1 and brief.startswith(seats["finder"]["prompt"].splitlines()[0])
    assert str(private) in brief and all(limit in brief for limit in limits)
    shown = call("main-a", "review-check", "--show", "--offset", "0", participant="finder", route=CONVERGE, prose=True)
    assert "source_seq=" in shown and "INVENTORY " in shown and request.read_text() not in shown


@include_pi
def test_reopened_cut_preserves_peer_evidence_and_omits_own_rating(coordination):
    review = Slate(coordination, steps="cut: before, escalate: false, gap_hunt: false",
                   join=("finder", "cutter"))
    first = review.poll("finder")
    review.act("finder", first, {**pick(first, "file"), **FILE},
               {**pick(first, "find-run"), **RUN, "result": ["actions[0]"]})
    rating = review.poll("cutter")
    cut = pick(rating, "cut")
    cut.update(impact="wrong-output", size="one", reach="normal",
               evidence=dict.fromkeys(cut["evidence"], "Cut observation."))
    review.act("cutter", rating, cut)
    reply = review.poll("finder")
    review.act("finder", reply, {**pick(reply, "rebut"), "evidence": "Finder checked another route."})
    text = review.call("main-a", "poll", participant="cutter", prose=True)
    work = "".join(pages(review.call, "cutter", text))
    assert "Finder checked another route." in work
    assert "Cut observation." not in work and "round=2" in work


@include_pi
def test_saved_checks_keep_peer_observations_without_record_metadata(coordination):
    review = Slate(coordination, join=("finder", "r1"))
    first = review.poll("finder")
    review.act("finder", first, {**pick(first, "file"), **FILE},
               {**pick(first, "find-run"), **RUN, "result": ["actions[0]"]})
    fixed = review.poll("r1")
    angles = fixed["work"]["items"][0]["angles"]
    grouped = [{**RUN, "angles": names, "evidence": f"Observation {n}."}
               for n, names in enumerate((angles[1:3], angles[3:]))]
    review.act("r1", fixed, {**pick(fixed, "attack"), **RUN, "angle": angles[0], "evidence": "Refuting check."},
               {**pick(fixed, "no-refutation"), "checks": grouped})
    fresh = review.poll("r1")
    review.act("r1", fresh, {**pick(fresh, "no-refutation"), "last": True, "checks": [
        {**RUN, "angle": "Independent control", "evidence": "The control holds."}]})
    prose = review.call("main-a", "poll", participant="finder", prose=True)
    raw = review.call("main-a", "lookup", "claim", "F001", participant="finder")
    attacks = json.loads(raw["text"])["attacks"]
    assert len(attacks) == 3 and attacks[1]["seq"] == attacks[2]["seq"]
    for check in attacks:
        assert {"ts", "action_id", "action_hash", "claim", "batch"} <= check.keys()
        names = ", ".join(check.get("angles", [check.get("angle", "")]))
        assert any(all(value in line for value in (str(check["seq"]), "r1", names, check["outcome"]))
                   for line in prose.splitlines())
        assert prose.count(check["evidence"]) == 1
    assert all(prose.count(value) == 3 for value in RUN.values())
    assert not any(key in prose for key in ("attacks ", "_refs", "action_id", "action_hash", " ts:", "positive_control"))
    reply = review.poll("finder")
    assert reply["work"]["items"][0]["attacks_refs"] == [check["seq"] for check in attacks]
    review.act("finder", reply, {**pick(reply, "reply"), "stance": "rebut", "evidence": "Read the alternate path."})
    verdict = review.call("main-a", "poll", participant="r1", prose=True)
    assert "Read the alternate path." in verdict and "rebut" in verdict
    assert not any(key in verdict for key in ("_refs", "sha256", "action_hash", "Refuting check."))


@pytest.mark.parametrize("prose", [True, False])
@pytest.mark.parametrize("staged", [True, False])
@include_pi
def test_paged_report_keeps_the_launch_command(coordination, staged, prose, monkeypatch):
    from .test_coordination import _coordination_event
    from .test_role_inputs import open_review

    root, _, host = coordination
    if host == "pi" and not prose:
        monkeypatch.setenv("BOOTGEAR_PI_MANAGED", "1")
    call, _, seats, _, _, _ = open_review(coordination, limits=["Read this rule. " * 900], workers=1)
    if staged:
        call("main-a", "join", seats["finder"]["invitation"], participant="finder")
        work = call("main-a", "poll", participant="finder")
        actions = [{**pick(work, "file"), **FILE}, {**pick(work, "find-run"), **RUN, "result": ["actions[0]"]}]
        call("main-a", "act", "--input", "-", route=CONVERGE, participant="finder", body=batch_body(work, actions))
        _coordination_event(root, host, "SubagentStop", agent_id="finder")
    result = call("main-a", *(("poll",) if staged else ("replace", "finder")), prose=prose)
    if prose:
        *blocks, step = pages(call, None, result)
        assert len(blocks) > 1
        [invitation] = re.findall(r"^invitation: (.+)$", "".join(blocks), re.MULTILINE)
    else:
        assert result["kind"] == "report" and result["next_offset"] is not None
        chunks = [result["text"]]
        page = result
        while page["next_offset"] is not None:
            assert "--json" in page["next"]
            page = call("main-a", "lookup", "report", result["id"], "--offset", str(page["next_offset"]))
            chunks.append(page["text"])
        data = json.loads("".join(chunks))
        invitation, step = data["invitation"], page["next"]
        assert invitation in data["join_command"] and "Read this rule." in data["prompt"]
        if staged:
            assert data["join_command"] in data["launch"] and step.startswith(data["launch"])
        else:
            assert "join_command" in step
        assert "acknowledge" not in result["next"] and "--ack" not in step
    assert step.strip().endswith(f" launched {invitation}")


@pytest.mark.parametrize("complete", [True, False])
@include_pi
def test_json_result_lookup_in_prose_recovers_the_offer_before_submit(coordination, complete):
    review = Slate(coordination, steps="cut: none, escalate: true, gap_hunt: false")
    first = review.poll("finder")
    filing = {**pick(first, "file"), **FILE, "evidence": "Private evidence. " * 800}
    run = {**pick(first, "find-run"), **RUN, "result": ["actions[0]"]}
    result = review.act("finder", first, filing, *([run] if complete else []), complete=complete)
    assert "result_page" in result
    review.poll("finder")
    text = review.call("main-a", "lookup", "result", first["assignment_id"],
                       "--presentation", str(result["presentation"]), participant="finder", prose=True)
    *blocks, step = pages(review.call, "finder", text)
    work = "".join(blocks)
    expected = "escalate at=0" if complete else f"find-run at={run['at']}"
    assert expected in work and "act --input" in step
    assert FILE["claim"] not in work and "Private evidence." not in work
