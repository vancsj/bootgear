"""Advisor seats: the init event records each seat's mechanism and the advisor's roles."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from converge import ledger, seats

from conftest import PLUGIN_DIR, Converge

# ---------------------------------------------------------------------------
# converge init --settlement / --refuters and status (through the CLI)

PIPE = {"BOOTGEAR_OUTPUT": ""}
ADVISOR_SETTLEMENT = ("converge_seats:\n  r2: advisor\n"
                      "advisor_roles:\n  roles: [refuter, gap-hunter]\n  brief: Act only as r2.\n  startup: direct\n")


def _settlement(cv: Converge, text: str) -> Path:
    path = cv.root / "settlement.yaml"
    path.write_text(text)
    return path


def _init_args(cv: Converge, *extra: str) -> list[str]:
    return ["init", "s1", "--dir", str(cv.dir), "--as", "orch", "--lenses", "correctness",
            "--angles", str(cv.angles), "--project-root", str(cv.project), *extra]


def test_settled_conflicts_reach_every_role_and_later_slates(cv: Converge) -> None:
    import yaml

    context = {"conflicts": [{"id": "conflict-1", "quotes": ["Keep every message.", "Hide private messages."],
                              "input": "A private message arrives.", "chosen": "Hide private messages."}],
               "reduction_returned": False}
    path = _settlement(cv, yaml.safe_dump({"review_context": context}))
    for slate_id in ("s1", "s2"):
        cv.init(slate_id, "correctness", "orch", "--settlement", str(path))
        assert json.loads(cv.ok("status", slate_id, "--full", "--json").stdout)["review_context"] == context
        from converge import work

        for role in ("orch", "finder", "r1", "r2", "cutter", "gap-hunter"):
            public = work.package(ledger.read(cv.path(slate_id), slate_id), role, "claude", requested="main" if role == "orch" else role)
            assert public["review_context"] == context
        assert cv.file(slate=slate_id, lens="correctness", claim="An ordinary message is lost.") == "F001"
    path.write_text(yaml.safe_dump({"review_context": {**context, "conflicts": [{}, {}]}}))
    refused = cv.ok("init", "s3", "--as", "orch", "--lenses", "correctness", "--angles", str(cv.angles),
                    "--project-root", str(cv.project), "--settlement", str(path), code=2)
    assert "conflicts[0]" in refused.stderr and "conflicts[1]" in refused.stderr
    assert not cv.path("s3").exists()


NEXT_FIX = ("next: correct converge_seats or advisor_roles in {path} so they agree, then rerun "
            "init; in an engine run the settlement is fixed: stop blocked and report this refusal")


@pytest.mark.parametrize(("chosen", "role", "seat"), [
    pytest.param({}, "gap-hunter", "gap-hunter", id="gap-role-without-seat"),
    pytest.param({"r2": "native_subagent"}, "refuter", "r2", id="refuter-without-seat"),
    pytest.param({"r2": "advisor", "gap-hunter": "native_subagent"}, "gap-hunter", "gap-hunter", id="explicit-native-gap"),
    pytest.param({"gap-hunter": "advisor"}, "refuter", "r2", id="explicit-native-refuter"),
])
def test_init_refusal_json_carries_example_and_next(cv: Converge, chosen: dict[str, str], role: str, seat: str) -> None:
    import yaml
    settlement = _settlement(cv, yaml.safe_dump({"converge_seats": chosen,
        "advisor_roles": {"roles": [role], "brief": "Act only as this seat.", "startup": "direct"}}))
    result = cv(*_init_args(cv, "--settlement", str(settlement), "--json"), code=2, env=PIPE)
    error = json.loads(result.stderr)["error"]
    assert error["message"] == "converge: settlement seats do not match its advisor roles:"
    assert f"names {role} but converge_seats.{seat} is native_subagent" in result.stderr
    assert error["example"].endswith("--settlement <file>")
    assert error["next"] == NEXT_FIX.format(path=settlement)[len("next: "):]
    assert not cv.path().exists()


@pytest.mark.parametrize(("text", "flags", "fragments"), [
    pytest.param("converge_seats: {r9: advisor, r1: robot, main: advisor, finder: advisor, r2: advisor}\n"
                 "advisor_roles: {roles: [bogus], brief: ''}\n", (),
                 ("unknown seat 'r9'", "unknown mechanism 'robot'", "converge_seats.main", "converge_seats.finder",
                  "only r2 and gap-hunter may be advisor", "unknown role 'bogus'", "advisor_roles.brief"), id="grouped-seat-errors"),
    pytest.param("converge_seats: {r1: advisor}\n", (), ("converge_seats.r1", "only r2 and gap-hunter may be advisor"), id="restricted-refuter"),
    pytest.param("- r2\n- advisor\n", (), ("--settlement must be a YAML mapping",), id="nonmapping-settlement"),
    pytest.param("{}\n", ("--refuters", "3"), ("--refuters", "invalid choice"), id="refuter-count"),
])
def test_init_refuses_every_seat_shape_problem(cv: Converge, text: str, flags: tuple[str, ...], fragments: tuple[str, ...]) -> None:
    settlement = _settlement(cv, text)
    result = cv(*_init_args(cv, "--settlement", str(settlement), *flags), code=2)
    assert all(fragment in result.stderr for fragment in fragments)
    assert not cv.path().exists()
    if not flags:
        assert result.stderr.splitlines()[-1] == NEXT_FIX.format(path=settlement)


STOCK = "Act only as this seat on this slate; do not extend the role."
INHERITS = "NOTE gap-hunter has no converge_seats entry; it inherits advisor and the launcher from r2"


def _record(role: str, brief: str = STOCK, startup: str = "direct") -> dict[str, Any]:
    return {"roles": [role], "brief": brief, "startup": startup}


@pytest.mark.parametrize("with_settlement", [pytest.param(False, id="plain-init"), pytest.param(True, id="unrelated-settlement-fields")])
def test_init_without_a_seat_config_seats_native_participants(cv: Converge, with_settlement: bool) -> None:
    extra = ("--settlement", str(_settlement(cv, 'codex_role: "adversarial reviewer"\ngoal: x\n'))) if with_settlement else ()
    cv(*_init_args(cv, *extra))
    event = cv.events()[0]
    slate = ledger.read(cv.path(), "s1")
    assert slate.advisor is None
    assert all(slate.mechanism(seat) == "native_subagent" for seat in seats.resolved({}))
    assert seats.inherited({}) == {}
    assert " advisor=-" in cv.ok("status", "s1").stdout.splitlines()[0]
    if with_settlement:
        assert event["seats"] == dict.fromkeys(("main", "finder", "r1", "r2", "gap-hunter", "cutter"), "native_subagent")
    else:
        assert "seats" not in event and "advisor" not in event
        assert cv.status(full=True)["seats"] == {}


@pytest.mark.parametrize(("chosen", "refuters", "gap", "legacy", "expected"), [
    pytest.param({"r2": "advisor"}, 2, True, False, {"r2", "gap-hunter"}, id="inherited-gap"),
    pytest.param({"gap-hunter": "advisor"}, 2, True, False, {"gap-hunter"}, id="gap-only"),
    pytest.param({"r2": "advisor"}, 1, True, True, {"gap-hunter"}, id="single-refuter"),
    pytest.param({"r2": "advisor"}, 2, False, False, {"r2"}, id="disabled-gap"),
    pytest.param({"r2": "advisor", "gap-hunter": "native_subagent"}, 2, True, False, {"r2"}, id="explicit-native-gap"),
    pytest.param({"r2": "advisor", "gap-hunter": "advisor"}, 2, True, False, {"r2", "gap-hunter"}, id="explicit-advisor-gap"),
    pytest.param({"r2": "advisor"}, 2, True, True, {"r2", "gap-hunter"}, id="named-roles"),
])
def test_init_r2_advisor_alone_gives_the_gap_hunter_the_same_mechanism(
        cv: Converge, chosen: dict[str, str], refuters: int, gap: bool, legacy: bool, expected: set[str]) -> None:
    import yaml
    value: dict[str, Any] = {"converge_seats": chosen}
    if legacy:
        value["advisor_roles"] = {"roles": ["refuter", "gap-hunter"], "brief": STOCK, "startup": "direct"}
    settlement = _settlement(cv, yaml.safe_dump(value))
    flags = () if gap else ("--no-gap-hunt",)
    cv(*_init_args(cv, "--settlement", str(settlement), "--refuters", str(refuters), *flags))
    event = cv.events()[0]
    assert set(event["advisor"]) == expected
    for seat in expected:
        assert event["seats"][seat] == "advisor"
        assert event["advisor"][seat] == _record("refuter" if seat == "r2" else "gap-hunter")
    if not gap:
        assert "gap-hunter" not in event["seats"]
    if refuters == 1:
        assert "r2" not in event["seats"]
    elif "r2" not in expected:
        assert event["seats"]["r2"] == "native_subagent"
    assert ledger.read(cv.path(), "s1").advisor == event["advisor"]


@pytest.mark.parametrize("stock", [pytest.param(False, id="named-roles"), pytest.param(True, id="stock-roles")])
def test_init_two_explicit_advisor_seats_record_their_own_launchers(cv: Converge, stock: bool) -> None:
    roles = "[]" if stock else "[refuter, gap-hunter]"
    settlement = _settlement(cv, "converge_seats: {r2: advisor, gap-hunter: advisor}\n"
        f"advisor_roles:\n  roles: {roles}\n  brief: Act as this seat.\n  startup: deferred\n"
        "  launcher: start-shared\n  launchers: {gap-hunter: start-strong}\n")
    cv(*_init_args(cv, "--settlement", str(settlement)))
    brief = STOCK if stock else "Act as this seat."
    assert cv.events()[0]["advisor"] == {
        "r2": {**_record("refuter", brief, "deferred"), "launcher": "start-shared"},
        "gap-hunter": {**_record("gap-hunter", brief, "deferred"), "launcher": "start-strong"}}


def test_status_reprints_seat_mechanisms(cv: Converge) -> None:
    settlement = _settlement(cv, ADVISOR_SETTLEMENT)
    cv(*_init_args(cv, "--settlement", str(settlement)))
    data = json.loads(cv.ok("status", "s1", "--full", "--json").stdout)
    assert data["seats"]["r2"] == "advisor"
    head = cv.ok("status", "s1").stdout.splitlines()[0]
    assert head.startswith("SLATE s1 lenses=correctness ") and " advisor=r2" in head

    slate = ledger.read(cv.path(), "s1")
    assert slate.mechanism("r2") == "advisor"
    assert slate.mechanism("r1") == "native_subagent"
    assert slate.advisor == cv.events()[0]["advisor"]


def test_manifest_declares_advisor_dependency() -> None:
    manifest = json.loads((PLUGIN_DIR / ".claude-plugin" / "plugin.json").read_text())
    assert manifest["dependencies"] == ["memory-ledger", "advisor", "deputy", "cli"]


def test_deferred_advisor_stays_unstarted_when_no_task_needs_it(cv: Converge) -> None:
    settlement = _settlement(cv, ADVISOR_SETTLEMENT.replace("  startup: direct\n", "")
                             + "  startup: deferred\n  launcher: start-advisor\n")
    cv.init("s1", "correctness", "orch", "--settlement", str(settlement),
            config={"steps": {"gap_hunt": False, "escalate": False, "cut": "none"}})
    cv.cover(lenses=("correctness",))
    state = json.loads(cv.ok("status", "s1", "--json").stdout)
    assert state["phase"] == "cutoff"
    assert "start-advisor" not in state["next"] and "reclaim" not in state["next"]


@pytest.mark.parametrize(("options", "fragments"), [
    pytest.param("  startup: later\n", ("advisor_roles.startup",), id="unknown-startup"),
    pytest.param("  startup: deferred\n", ("advisor_roles.launcher",), id="missing-shared-launcher"),
    pytest.param("  startup: deferred\n  launchers: {r2: start, gap-hunter: start}\n", ("advisor_roles.launcher",), id="overrides-still-need-shared"),
    pytest.param("  startup: deferred\n  launcher: start\n  launchers: {r1: start, r2: '', gap-hunter: 'start {model}'}\n",
                 ("advisor_roles.launchers", "advisor_roles.launchers.r2", "advisor_roles.launchers.gap-hunter"), id="invalid-seat-launchers"),
    pytest.param("  startup: direct\n  launchers: {r2: start}\n", ("advisor_roles.launchers", "requires deferred startup"), id="direct-launcher-override"),
    pytest.param("  startup: deferred\n  launcher: start\n  launchers: [start]\n", ("advisor_roles.launchers",), id="nonmapping-launchers"),
])
def test_invalid_startup_refuses_without_writing_a_slate(cv: Converge, options: str, fragments: tuple[str, ...]) -> None:
    settlement = _settlement(cv, ADVISOR_SETTLEMENT.replace("  startup: direct\n", "") + options)
    result = cv(*_init_args(cv, "--settlement", str(settlement)), code=2)
    assert all(fragment in result.stderr for fragment in fragments)
    assert not cv.path().exists()


# ---------------------------------------------------------------------------
# seat rules: the gap hunter seat


DEFERRED = {"roles": ["refuter", "gap-hunter"], "brief": "Act only as this seat.",
            "startup": "deferred", "launcher": "start-shared {invitation}"}


def test_an_inherited_gap_hunter_uses_the_r2_launcher() -> None:
    roles = {**DEFERRED, "launchers": {"r2": "start-r2 {invitation}"}}
    assert seats.seat_launcher(roles, {"r2": "advisor"}, "gap-hunter") == "start-r2 {invitation}"
    explicit = {"r2": "advisor", "gap-hunter": "advisor"}
    assert seats.seat_launcher(roles, explicit, "gap-hunter") == "start-shared {invitation}"
    own = {**DEFERRED, "launchers": {"r2": "start-r2", "gap-hunter": "start-gap"}}
    assert seats.seat_launcher(own, {"r2": "advisor"}, "gap-hunter") == "start-gap"
