"""Role input delivery through the public CLI."""

import hashlib
import json

import pytest

from .test_coordination import coordination, include_pi
from .test_coordination_act import CONVERGE, FILE, RUN, pick

__all__ = ["coordination"]


def open_review(fixture, *, stage="code", file_request=False, crlf=False, routing=None, mode="finding", workers=6, **scope):
    root, call, _ = fixture
    folder = root.parent
    artifact = folder / "sample.txt"
    artifact.write_text("Return the supplied value.\n")
    private = folder / "finder.txt"
    private.write_text("Prior public diff.\n")
    brief = folder / "scope.yaml"
    import yaml

    brief.write_text(yaml.safe_dump({"stage": stage, "paths": [str(artifact)],
                                     "limits": ["Read only."], "finder_paths": [str(private)], **scope}))
    config = folder / "config.yaml"
    config.write_text("steps: {cut: none, escalate: false, gap_hunt: false}\n"
                      f"parallelism: {{finder: 1, max_workers: {workers}}}\n"
                      + ("finder_routing: " + json.dumps(routing) + "\n" if routing else ""))
    angles = folder / "angles.yaml"
    angles.write_text("- {id: caller, tag: find, tell: caller, asks: caller}\n")
    request = folder / "request.txt"
    request.write_bytes(b"Return the supplied value.\r\nKeep zero." if crlf else b"Return the supplied value.")
    call("main-a", "init")
    opened = call("main-a", "init", "--lenses", "example", "--angles", str(angles),
                  "--config", str(config), "--artifact", str(artifact), "--advisor-brief", str(brief),
                  *( ("--request-file", str(request)) if file_request else ("--request", request.read_text()) ),
                  *(("--mode", mode) if mode != "finding" else ()), route=CONVERGE)
    seats = {row["seat"]: row for row in opened["participants"]}
    return call, opened, seats, artifact, private, request


@include_pi
def test_project_override_outside_converge_receives_only_its_handoff(coordination):
    _, call, _ = coordination
    call("main-a", "init")
    seat = call("main-a", "reserve", "project-review", "finder")
    joined = call("main-a", "join", seat["invitation"], participant="reviewer")
    assert "prompt" not in seat and "prompt" not in joined
    handoff = json.dumps({"request": "Keep zero.", "cases": ["count = 0"], "limits": ["Read only."]})
    call("main-a", "send", "project-review", handoff)
    message = call("main-a", "poll", participant="reviewer")
    assert message["message"] == handoff and "role_brief" not in message
    call("main-a", "lookup", "brief", "project-review", participant="reviewer", error=True)


@include_pi
def test_native_briefs_select_scope_and_deliver_inputs_once(coordination):
    call, _, seats, artifact, private, request = open_review(coordination)
    for row in seats.values():
        assert row["prompt"].splitlines()[0]
        assert "join_command" in row and row["invitation"] not in row["prompt"]
        assert str(artifact) in row["prompt"]
        assert (str(private) in row["prompt"]) == (row["role"] == "finder")
        assert request.read_text() not in row["prompt"]
    joined = call("main-a", "join", seats["finder"]["invitation"], participant="finder")
    assert "prompt" in joined
    first = call("main-a", "poll", participant="finder")
    assert first["work"]["request"]["text"] == request.read_text()
    assert "role_brief" not in first["work"]
    assert "rule" in first["work"]["templates"]["file"]["fields"]
    saved = call("main-a", "review-check", "--show", participant="finder", route=CONVERGE)
    assert request.read_text() not in json.dumps(saved)
    done = call("main-a", "act", "--input", "-", participant="finder", route=CONVERGE,
                body=json.dumps({"assignment_id": first["assignment_id"], "actions": [
                    {**pick(first, "file"), **FILE},
                    {**pick(first, "find-run"), **RUN, "result": ["actions[0]"]}], "reply": "Search complete."}))
    assert request.read_text() not in json.dumps(done)


@include_pi
def test_overdue_launch_and_recovery_keep_only_the_current_seats_brief(coordination):
    import time

    from bootgear_cli import coordination as api

    root, _, host = coordination
    call, _, seats, _, private, _ = open_review(coordination)
    finder = seats["finder"]
    call("main-a", "launched", finder["invitation"])
    with api.transaction(api.Caller(root, "main-a", host, None)) as store:
        store.state["seats"]["finder"]["launched_at"] = time.time() - 301
    retry = call("main-a", "poll")["joining"][0]
    assert retry.get("prompt") == finder["prompt"] and retry.get("join_command") == finder["join_command"], retry
    joined = call("main-a", "join", finder["invitation"], participant="owner")
    call("main-a", "join", seats["r1"]["invitation"], participant="other")
    call("main-a", "lookup", "brief", "finder", participant="other", error=True)
    recovered = json.loads(call("main-a", "lookup", "brief", "finder", participant="owner")["text"])
    assert recovered["opening"] == finder["prompt"] and str(private) in recovered["opening"]
    assert recovered["instructions"] in joined["prompt"]
    assert "role_brief" not in call("main-a", "poll", participant="owner")["work"]


@include_pi
@pytest.mark.parametrize("crlf", [False, True])
def test_request_file_digest_and_changed_source_refusal(coordination, crlf):
    call, _, seats, _, _, request = open_review(coordination, file_request=True, crlf=crlf)
    source = {"path": str(request), "sha256": hashlib.sha256(request.read_bytes()).hexdigest()}
    call("main-a", "join", seats["finder"]["invitation"], participant="finder")
    assignment = call("main-a", "poll", participant="finder")
    assert assignment["work"]["request"] == source
    if crlf:
        for quote in (request.read_text(), request.read_bytes().decode()):
            checks = {"quotes": [quote], "results": {"C1": {"check": "Try zero.", "result": "Zero.", "pass": ["Q1"]}}}
            call("main-a", "review-check", "--input", "-", participant="finder", route=CONVERGE,
                 body=json.dumps({"requirements": checks}))
        shown = call("main-a", "review-check", "--show", participant="finder", route=CONVERGE)
        assert shown["requirements"]["quotes"] == [request.read_text()]
    files = [*coordination[0].rglob("store.json"), *coordination[0].rglob("*.jsonl")]
    snapshot = {path: path.read_bytes() for path in files}
    request.write_text("A different request.")
    call("main-a", "poll", participant="finder", error="original request changed")
    assert snapshot == {path: path.read_bytes() for path in files}


@include_pi
def test_scope_refusals_leave_the_store_unchanged(coordination):
    root, call, _ = coordination
    call("main-a", "init")
    artifact = root.parent / "artifact.txt"
    artifact.write_text("Read the value.")
    brief = root.parent / "scope.yaml"
    import yaml

    record = root / "main-a" / "store.json"
    before = record.read_bytes()
    call("main-a", "init", "--mode", "claim", "--request", "Keep the input.", route=CONVERGE, error="--mode both")
    assert record.read_bytes() == before
    for scope, diagnostic in [({"stage": []}, "scope stage"),
                              ({"stage": "spec", "paths": "bad"}, "scope paths"),
                              ({"stage": "code", "limits": [False]}, "scope limits"),
                              ({"stage": "code", "paths": [brief.name]}, str(brief)),
                              ({"stage": "artefact", "finder_paths": [str(artifact)]}, "must be separate"),
                              ({"stage": "generic", "filing_paths": [str(root / "missing")]}, "does not exist")]:
        brief.write_text(yaml.safe_dump(scope))
        call("main-a", "init", "--lenses", "example", "--artifact", str(artifact),
             "--advisor-brief", str(brief), route=CONVERGE, error=diagnostic)
        assert record.read_bytes() == before
    brief.write_text(yaml.safe_dump({"stage": "code", "finder_paths": [artifact.name], "paths": ["missing"]}))
    error = call("main-a", "init", "--lenses", "example", "--artifact", str(artifact),
                 "--advisor-brief", str(brief), route=CONVERGE, error=True)
    assert len(json.loads(error)["error"]["problems"][0]["items"]) == 2
    assert str(artifact) in error
    assert record.read_bytes() == before


@include_pi
@pytest.mark.parametrize("stage", ["spec", "code", "artefact", "generic"])
def test_stages_share_scope_without_other_role_rules(coordination, stage):
    eligible = coordination[0].parent / "eligible.txt"
    eligible.write_text("Assertion scope.")
    shared = eligible.with_name("shared.txt")
    shared.write_text("Shared evidence.")
    call, _, seats, _, private, _ = open_review(coordination, stage=stage, paths=[shared.name],
                                               filing_paths=[eligible.name, shared.name])
    first_lines = {seat: row["prompt"].splitlines()[0] for seat, row in seats.items()}
    assert len(set(first_lines.values())) == len(first_lines)
    for seat, row in seats.items():
        assert (str(eligible) in row["prompt"]) == (row["role"] in {"finder", "gap-hunter"})
        assert row["prompt"].count(str(shared)) == 1
        joined = call("main-a", "join", row["invitation"], participant=seat)
        assert first_lines[seat] not in joined["prompt"]
        assert str(private) not in joined["prompt"]
        assert all(goal not in joined["prompt"] for other, goal in first_lines.items() if other != seat)


@include_pi
def test_inventory_instructions_go_only_to_the_product_writer(coordination):
    root, call, _ = coordination
    config = root.parent / "converge.yaml"
    config.write_text("parallelism: {finder: 2, r1: 1, r2: 1, max_workers: 6}\n")
    scope = root.parent / "scope.yaml"
    scope.write_text("stage: spec\n")
    angles = root.parent / "angles.yaml"
    angles.write_text("- {id: input, tag: find, tell: input, asks: input}\n"
                      "- {id: output, tag: find, tell: output, asks: output}\n")
    call("main-a", "init")
    opened = call("main-a", "init", "--lenses", "example", "--config", str(config), "--angles", str(angles),
                  "--artifact", str(config), "--advisor-brief", str(scope), "--request", "Keep it.", route=CONVERGE)
    members = [p for p in opened["participants"] if p["role"] == "finder"]
    assert len(members) == 2
    writer, peer = members
    assert writer["prompt"].splitlines()[0] == peer["prompt"].splitlines()[0]
    assert writer["prompt"] != peer["prompt"]
    rules = [call("main-a", "join", p["invitation"], participant=p["seat"])["prompt"] for p in members]
    assert rules[0] != rules[1]
    for p in members:
        incoming = call("main-a", "poll", participant=p["seat"])
        work = incoming["work"]
        assert ("template" in work["requirements"]) == (p == writer)
        specific = [rule["values"] for rule in work["templates"]["file"]["required_when"]
                    if "requirement" in rule["required"]]
        extra = [{"lens": row["lens"], "angle": row["angle"]} for row in work["coordinates"]
                 if set(row["actions"]) == {"file"}]
        assert specific == extra
        assert len(extra) == int(p == writer)


@include_pi
@pytest.mark.parametrize("command", ["reserve", "replace"])
def test_new_occupant_gets_rules_and_request_again(coordination, command):
    call, _, seats, _, _, request = open_review(coordination)
    opening = seats["finder"]["prompt"]
    original = call("main-a", "join", seats["finder"]["invitation"], participant="finder")
    initial = call("main-a", "poll", participant="finder")
    call("main-a", "release", "finder")
    replacement = call("main-a", command, "finder", *(("finder",) if command == "reserve" else ()))
    joined = call("main-a", "join", replacement["invitation"], participant="replacement")
    assert original["prompt"] in joined["prompt"]
    if command == "reserve":
        assert opening in joined["prompt"]
    else:
        assert replacement["prompt"] == opening and opening.splitlines()[0] not in joined["prompt"]
    incoming = call("main-a", "poll", participant="replacement")
    assert incoming["assignment_id"] == initial["assignment_id"]
    assert incoming["work"]["request"]["text"] == request.read_text()
    assert incoming["work"]["definitions"] == initial["work"]["definitions"]
    assert "request" not in call("main-a", "poll", participant="replacement")["work"]
    call("main-a", "lookup", "work", initial["assignment_id"], participant="finder", error="participant has no seat")


@include_pi
@pytest.mark.parametrize("stage", ["spec", "code"])
@pytest.mark.parametrize("mode", ["finding", "both"])
def test_stage_finder_profiles_are_selected_and_shown_on_each_pass(coordination, stage, mode):
    root, _, host = coordination
    names = {"claude": ("haiku", "opus", "sonnet"),
             "codex": ("gpt-5.6-luna", "gpt-6.3-astra", "gpt-6.2-sol"),
             "pi": ("fixture/default", "fixture/spec", "fixture/code")}[host]
    routing = {key: {"model": model, "effort": "medium" if key == "code" else "high"}
               for key, model in zip(("default", "spec", "code"), names, strict=True)}
    call, first, _, _, _, _ = open_review(coordination, stage=stage, mode=mode, routing=routing)
    expected = {key: {"host": host, **routing[key]} for key in ("spec", "code")}
    for visit in (1, 2):
        opened = first if visit == 1 else call(
            "main-a", "init", "--lenses", "example", "--mode", mode, "--pass", str(visit),
            "--angles", str(root.parent / "angles.yaml"), "--config", str(root.parent / "config.yaml"),
            "--artifact", str(root.parent / "sample.txt"), "--advisor-brief", str(root.parent / "scope.yaml"),
            "--request", "Return the supplied value.", route=CONVERGE)
        finders = [member for member in opened["participants"] if member["role"] == "finder"]
        assert len(finders) == 1
        assert finders[0]["profile"] == expected[stage]
        assert finders[0]["stage_profiles"] == expected
        initial = json.loads((root / "main-a" / "slates" / f"{opened['slate']}.jsonl").read_text().splitlines()[0])
        assert initial["config"]["finder_routing"] == {"default": routing[stage]}
        call("main-a", "join", finders[0]["invitation"], participant=f"finder-{visit}")
        work = call("main-a", "poll", participant=f"finder-{visit}")
        expected_lenses = {"example", "claims"} if mode == "both" else {"example"}
        assert {row["lens"] for row in work["work"]["coordinates"] if "find-run" in row["actions"]} == expected_lenses
        call("main-a", "abort", "--reason", "Start the next review pass.", route=CONVERGE)
    prose = call("main-a", "init", "--lenses", "example", "--mode", mode,
                 "--angles", str(root.parent / "angles.yaml"), "--config", str(root.parent / "config.yaml"),
                 "--artifact", str(root.parent / "sample.txt"), "--advisor-brief", str(root.parent / "scope.yaml"),
                 route=CONVERGE, prose=True)
    assert all(profile["model"] in prose for profile in expected.values())
