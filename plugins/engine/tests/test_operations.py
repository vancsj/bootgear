"""Operation expansion checks for custom flows and common input errors."""

from copy import deepcopy

import pytest
from engine.operations import expand, fields


def test_extra_checks_run_after_defaults_and_replacements_remove_defaults():
    source = {"start": "audit", "nodes": {"audit": {
        "uses": "review", "input": "change", "next": {"pass": "succeeded"},
        "exit_checks": {"pass": [{"argv": ["lint"]}, {"argv": ["check"]}]},
    }}}
    before = deepcopy(source)
    checks = expand(source)["nodes"]["audit"]["reminder"]["exit_checks"]["succeeded"]
    assert [item["argv"] for item in checks] == [
        ["converge", "gate", "{slate}", "--dir", "{converge_dir}"], ["lint"], ["check"],
    ]
    assert source == before
    source["nodes"]["audit"]["replace_checks"] = {"pass": []}
    checks = expand(source)["nodes"]["audit"]["reminder"]["exit_checks"]["succeeded"]
    assert [item["argv"] for item in checks] == [["lint"], ["check"]]


def test_rounds_use_actual_names_and_keep_fallback_in_exit_order():
    source = {"start": "draft", "nodes": {
        "draft": {"uses": "author", "input": "design", "next": {"done": "audit"}},
        "audit": {"uses": "review", "input": "design",
                  "rounds": {"limit": 2, "since": "draft", "exits": ["revise", "choice"], "on_refuse": "cap"},
                  "next": {"revise": "draft", "choice": "choose", "pass": "succeeded"}},
        "choose": {"uses": "decide", "next": {"done": "draft"}},
        "cap": {"uses": "decide", "next": {"done": "succeeded", "retry": "draft"}},
    }}
    nodes = expand(source)["nodes"]
    argv = ["task", "state", "rounds", "--node", "audit", "--limit", "2",
            "--entry-node", "draft", "--dir", "{session_dir}"]
    assert nodes["audit"]["next"] == ["draft", "choose", "cap", "succeeded"]
    checks = nodes["audit"]["reminder"]["exit_checks"]
    assert checks["draft"] == checks["choose"] == {"argv": argv, "on_refuse": "cap"}
    assert nodes["cap"]["reminder"]["exit_checks"] == {
        "succeeded": {"argv": [*argv, "--at-limit"]}, "draft": {"argv": argv},
    }


@pytest.mark.parametrize(("node", "expected"), [
    ({"uses": "review", "input": "change"}, {"review_skill", "task_folder"}),
    ({"uses": "author", "input": "design"}, {"spec_skill", "work_dir"}),
    ({"uses": "author", "input": "spec"}, {"spec_skill", "task_folder"}),
    ({"uses": "author", "input": "diagnosis"}, {"test_skill", "triage_cutoff"}),
    ({"uses": "review", "input": "diagnosis"}, {"triage_cutoff"}),
    ({"uses": "test", "input": "change"}, {"test_skill", "task_folder"}),
    ({"uses": "test", "input": "reproduction"}, {"test_skill"}),
    ({"uses": "fix", "input": "change"}, {"task_folder"}),
    ({"uses": "author", "input": "ticket"}, set()),
    ({"uses": "review", "input": "artefact.assess"}, {"artefact_review", "task_folder"}),
])
def test_fields_follow_operation_and_input_with_any_node_name(node, expected):
    assert fields({"nodes": {"renamed": node}}) == expected


@pytest.mark.parametrize("change, message", [
    ({"uses": "unknown"}, "uses"),
    ({"uses": ["review"]}, "uses"),
    ({"input": ["change"]}, "input"),
    ({"exit_checks": {"missing": {"argv": ["lint"]}}}, "missing"),
    ({"replace_checks": {"pass": {"argv": []}}}, "argv"),
    ({"rounds": {"limit": 0, "since": "audit", "exits": ["pass"], "on_refuse": "cap"}}, "limit"),
    ({"input": "artefact.unknown"}, "artefact.unknown"),
])
def test_invalid_operation_inputs_fail_without_changing_source(change, message):
    node = {"uses": "review", "input": "change", "next": {"pass": "succeeded"}, **change}
    source = {"start": "audit", "nodes": {"audit": node}}
    before = deepcopy(source)
    with pytest.raises(ValueError, match=message):
        expand(source)
    assert source == before


def test_legacy_machine_is_an_unchanged_copy():
    source = {"nodes": {
        "clarify": {"reminder": {"leave": "Confirmed."}, "next": ["succeeded"]},
        "succeeded": {"terminal": True}, "failed": {"terminal": True},
    }}
    result = expand(source)
    assert result == source
    assert result is not source


@pytest.mark.parametrize("invalid", [{"uses": "bad"}, {"uses": "inspect", "reminder": "bad"}])
def test_errors_name_all_nodes_with_invalid_operations(invalid):
    with pytest.raises(ValueError) as error:
        expand({"start": "one", "nodes": {
            "one": {**invalid, "next": {"done": "two"}},
            "two": {**invalid, "next": {"done": "succeeded"}},
        }})
    assert "one" in str(error.value) and "two" in str(error.value)
