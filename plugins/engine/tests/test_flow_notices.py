"""Gate comparisons report changed controls and paths without changing machines."""
from copy import deepcopy

import pytest
from engine.flow import bind, builtin_sources
from engine.flow_notices import notices


def source():
    return {"start": "audit", "nodes": {
        "audit": {"uses": "review", "input": "change",
                  "next": {"pass": "succeeded", "choice": "choose"},
                  "exit_checks": {"pass": {"argv": ["npm", "run", "lint"]}}},
        "choose": {"uses": "decide", "max_visits": 3, "next": {"done": "audit"}},
    }}


@pytest.mark.parametrize("case, expected", [
    ("drop", ["audit.pass", "npm", "succeeded"]),
    ("text", ["npm", "I ran checks."]),
    ("limit", ["choose", "3", "30", "audit"]),
    ("argv", ["npm", "--quiet"]),
    ("fallback", ["skip", "succeeded", "npm"]),
    ("destination", ["choose.done", "audit", "finish"]),
    ("edge", ["bypass", "audit", "choose", "finish", "succeeded", "npm"]),
])
def test_changes_report_the_values_and_affected_paths(case, expected):
    old = bind(source())
    raw = source()
    audit = raw["nodes"]["audit"]
    if case in {"drop", "text"}:
        audit.pop("exit_checks")
        if case == "text":
            audit["leave"] = "I ran checks."
    elif case == "limit":
        raw["nodes"]["choose"]["max_visits"] = 30
    elif case == "argv":
        audit["exit_checks"]["pass"]["argv"].extend(["--", "--quiet"])
    elif case == "fallback":
        audit["next"]["choice"] = "skip"
        audit["exit_checks"]["pass"]["on_refuse"] = "skip"
        raw["nodes"].pop("choose")
        raw["nodes"]["skip"] = {"uses": "decide", "next": {"done": "succeeded"}}
    else:
        raw["nodes"]["choose"]["next"]["done"] = "finish"
        raw["nodes"]["finish"] = {"do": "Check the decision.", "leave": "Decision recorded.",
                                 "next": {"done": "audit", **({"revise": "succeeded"} if case == "edge" else {})}}
    new = bind(raw)
    before = deepcopy((old, new))
    result = "\n".join(notices(old, new))
    assert all(value in result for value in expected), result
    assert (old, new) == before


def test_pure_rename_and_unchanged_graph_have_no_notices():
    old = bind(source())
    renamed = source()
    renamed["start"] = "peer"
    renamed["nodes"]["peer"] = renamed["nodes"].pop("audit")
    renamed["nodes"]["choose"]["next"]["done"] = "peer"
    assert notices(old, bind(renamed)) == notices(old, old) == []


def test_replacement_without_baseline_reports_removed_operation_default():
    raw = source()
    raw["nodes"]["audit"]["replace_checks"] = {"pass": []}
    result = "\n".join(notices(None, bind(raw)))
    assert "baseline" in result and "converge" in result and "audit.pass" in result


def test_complete_graph_leave_checks_and_refusal_paths_are_compared():
    old = {"nodes": {
        "clarify": {"next": ["work"]},
        "work": {"reminder": {"leave": "Checked.", "leave_check": ["check", "--strict"]}, "next": ["succeeded"]},
        "succeeded": {"terminal": True}, "failed": {"terminal": True},
    }}
    new = deepcopy(old)
    new["nodes"]["work"]["reminder"].pop("leave_check")
    result = "\n".join(notices(old, new))
    assert "check" in result and "--strict" in result and "work" in result and "succeeded" in result


def test_removed_node_keeps_its_check_and_limit_in_the_notice():
    old = bind(source())
    raw = source()
    raw["nodes"].pop("choose")
    raw["nodes"]["audit"]["next"].pop("choice")
    result = "\n".join(notices(old, bind(raw)))
    assert "choose" in result and "3" in result


def test_an_added_edge_before_a_checked_node_reports_its_bypass():
    old = bind(source())
    new = deepcopy(old)
    new["nodes"]["clarify"]["next"].append("succeeded")
    result = "\n".join(notices(old, new))
    assert "bypass" in result and "npm" in result and "clarify" in result and "succeeded" in result


def test_round_commands_track_renamed_nodes_without_changing_protocol_values():
    raw = source()
    raw["nodes"]["audit"]["exit_checks"]["pass"]["argv"] = [
        "task", "state", "rounds", "--node", "audit", "--entry-node", "choose", "--limit", "2",
    ]
    old = bind(raw)
    raw["start"] = "peer"
    raw["nodes"]["peer"] = raw["nodes"].pop("audit")
    raw["nodes"]["peer"]["exit_checks"]["pass"]["argv"][4] = "peer"
    raw["nodes"]["choose"]["next"]["done"] = "peer"
    assert notices(old, bind(raw)) == []


def test_equal_commands_do_not_hide_a_changed_review_input():
    old = bind(source())
    new = deepcopy(old)
    new["operations"]["audit"]["input"] = "document"
    result = "\n".join(notices(old, new))
    assert "audit" in result and "change" in result and "document" in result


def test_removed_intake_limit_flag_is_reported_against_the_fixed_flow():
    raw = deepcopy(builtin_sources()["ticket-to-pr"])
    old = bind(raw)
    argv = old["nodes"]["impl"]["reminder"]["exit_checks"]["spec-review"]["argv"]
    raw["nodes"]["impl"]["replace_checks"] = {"gap": [argv[:-1]]}
    result = "\n".join(notices(old, bind(raw)))
    assert "impl.gap" in result and "--store-limit-reached" in result


def test_added_edge_reports_bypass_when_another_unguarded_route_exists():
    raw = deepcopy(builtin_sources()["change-review"])
    old = bind(raw)
    raw["nodes"]["inspect"]["next"]["skip"] = "succeeded"
    raw["nodes"]["inspect"]["reminder"]["branches"]["succeeded"] = "Skip review."
    result = "\n".join(notices(old, bind(raw)))
    assert "inspect" in result and "succeeded" in result and "converge" in result
