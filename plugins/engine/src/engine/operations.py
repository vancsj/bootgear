"""Expand operation definitions into complete, executable state machines."""

from __future__ import annotations

from copy import deepcopy

OPERATIONS = {
    "clarify": ("Settle the run with the clarify skill.",
                "The settlement is written to the run ledger and the goal is confirmed."),
    "inspect": ("Inspect the inputs and record the evidence.", "The evidence and open unknowns are recorded."),
    "author": ("Write the permitted artifact from the inputs and evidence.", "The artifact and author checks are complete."),
    "test": ("Use {test_skill} to run the relevant tests and read their output.", "The test output and result are recorded."),
    "review": ("Independently review the inputs against the request and standards.", "The review and its evidence are recorded."),
    "decide": ("Settle the choices within the permitted scope.", "The decision and its evidence are recorded."),
    "fix": ("Apply the accepted corrections and run the affected checks.", "The corrections and check results are recorded."),
    "deliver": ("Perform the permitted delivery actions.", "The delivery scope and actual results are recorded."),
}
INPUTS = {"change", "design", "diagnosis", "document", "evidence", "implementation", "reproduction", "spec", "ticket"}
ARTEFACT_OPERATIONS = {
    "inspect": "inspect", "criteria": "inspect", "assess": "review", "challenge": "review",
    "verify-facts": "review", "judge": "decide", "coverage": "review", "report": "author",
}
INPUT_FIELDS = {
    "change": {"task_folder"}, "implementation": {"task_folder"}, "spec": {"task_folder"},
    "design": {"work_dir"}, "diagnosis": {"triage_cutoff"},
}
OPERATION_SKILLS = {
    ("author", "spec"): "spec_skill", ("author", "design"): "spec_skill",
    ("author", "diagnosis"): "test_skill", ("review", "change"): "review_skill",
}
SKILL_DEFAULTS = {"spec_skill": "spec", "test_skill": "test", "review_skill": "review",
                  "spec_review_skill": "spec-review"}
_ACTIONS = {
    ("author", "spec"): "Use {spec_skill} to write the spec.",
    ("author", "design"): "Use {spec_skill} to write the design.",
    ("author", "diagnosis"): "Use {test_skill} to reproduce the problem and record the diagnosis.",
    **{("review", item): "Use {review_skill} to independently review the " + item + " against the request and standards."
       for item in ("change", "document", "evidence")},
    ("review", "diagnosis"): "Use converge to check the diagnosis against the evidence.",
    **{("review", item): "Use {spec_review_skill} to independently review the " + item + "."
       for item in ("spec", "design", "ticket")},
}
_SPEC_GATE = ["spec-feedback", "gate", "--task-folder", "{task_folder}", "--slate", "{slate}",
              "--converge-dir", "{converge_dir}", "--observations", "{observations}", "--checks", "{checks}"]
_CONVERGE_GATE = ["converge", "gate", "{slate}", "--dir", "{converge_dir}"]
_INTAKE = ["spec-feedback", "intake", "--task-folder", "{task_folder}", "--observations", "{observations}", "--destination"]
DEFAULT_CHECKS = {
    ("author", "design", "done"): ["test", "!", "-e", "{output_dir}/task.md"],
    ("author", "design", "inline"): ["test", "!", "-e", "{output_dir}/task.md"],
    ("author", "spec", "inline"): _SPEC_GATE,
    ("review", "spec", "pass"): _SPEC_GATE,
    ("author", "implementation", "done"): ["spec-feedback", "impl-gate", "--task-folder", "{task_folder}"],
    ("author", "implementation", "gap"): [*_INTAKE, "spec-review", "--store-limit-reached"],
    ("fix", "change", "gap"): [*_INTAKE, "spec-review"],
    ("fix", "change", "missing"): [*_INTAKE, "spec"],
    **{("review", item, "pass"): _CONVERGE_GATE for item in
       ("change", "design", "ticket", "document", "evidence")},
    ("review", "diagnosis", "pass"): [*_CONVERGE_GATE, "--kind", "triage", "--base-slate", "{base_slate}", "--report", "{report}"],
}
_SOURCE_KEYS = {"uses", "input", "rounds", "exit_checks", "replace_checks", "do", "leave", "branches", "test_record"}


def skill_field(operation: dict) -> str | None:
    """The domain skill for a step, including optional independent spec review."""
    uses, item = operation.get("uses"), operation.get("input")
    if uses == "test":
        return "test_skill"
    if not isinstance(uses, str) or not isinstance(item, str):
        return None
    if uses == "review" and item in ("spec", "design", "ticket"):
        return "spec_review_skill"
    if uses == "review" and item in ("document", "evidence"):
        return "review_skill"
    return OPERATION_SKILLS.get((uses, item))


def fields(source: dict) -> set[str]:
    """Return settlement fields required by the operations and their inputs."""
    required: set[str] = set()
    for node in source.get("nodes", {}).values():
        if not isinstance(node, dict) or node.get("uses") not in OPERATIONS:
            continue
        item = node.get("input")
        if isinstance(item, str):
            required.update(INPUT_FIELDS.get(item, set()))
            if skill := OPERATION_SKILLS.get((node["uses"], item)):
                required.add(skill)
        if node["uses"] == "test":
            required.add("test_skill")
        if isinstance(item, str) and item.startswith("artefact."):
            required.update({"task_folder", "artefact_review"})
    return required


def _checks(value: object, label: str, errors: list[str], *, allow_empty: bool = False) -> list[dict]:
    if value == [] and allow_empty:
        return []
    values = [value] if isinstance(value, dict) else value
    if not isinstance(values, list) or not values:
        errors.append(f"{label}: checks must contain a non-empty argv list")
        return []
    result = []
    for entry in values:
        check = {"argv": entry} if isinstance(entry, list) else entry
        if not isinstance(check, dict):
            errors.append(f"{label}: each check must contain an argv list")
            continue
        argv = check.get("argv")
        if (not isinstance(argv, list) or not argv
                or any(not isinstance(part, str) or not part.strip() for part in argv)):
            errors.append(f"{label}: argv must be a non-empty list of strings")
            continue
        if set(check) - {"argv", "on_refuse"}:
            errors.append(f"{label}: unknown check keys: {', '.join(sorted(set(check) - {'argv', 'on_refuse'}))}")
        result.append(deepcopy(check))
    return result


def _append(checks: dict, destination: str, additions: list[dict]) -> None:
    if not additions:
        return
    existing = checks.setdefault(destination, [])
    for check in additions:
        if check not in existing:
            existing.append(deepcopy(check))


def _node(name: str, source: dict, errors: list[str]) -> tuple[dict, dict, dict]:
    operation, item = source.get("uses"), source.get("input")
    valid_operation = isinstance(operation, str) and operation in OPERATIONS
    if "uses" in source and not valid_operation:
        errors.append(f"node '{name}': unknown uses '{operation}'")
    if item is not None and (not isinstance(item, str) or item not in INPUTS):
        record = item.removeprefix("artefact.") if isinstance(item, str) else None
        if record not in ARTEFACT_OPERATIONS or operation != ARTEFACT_OPERATIONS[record]:
            errors.append(f"node '{name}': invalid input '{item}' for uses '{operation}'")
    if valid_operation and operation in {"author", "review", "fix", "test"} and item is None:
        errors.append(f"node '{name}': uses '{operation}' requires input")
    edges = source.get("next", {})
    if not isinstance(edges, (list, dict)):
        errors.append(f"node '{name}': next must be a result mapping or destination list")
        edges = {}
    results = edges if isinstance(edges, dict) else {}
    if isinstance(edges, list) and any(not isinstance(dest, str) for dest in edges):
        errors.append(f"node '{name}': destinations must be strings")
    if operation is not None and not results and not source.get("terminal"):
        errors.append(f"node '{name}': uses requires a non-empty next result mapping")
    for result, destination in results.items():
        if not isinstance(result, str) or not isinstance(destination, str) or not result.strip() or not destination.strip():
            errors.append(f"node '{name}': next results and destinations must be non-empty strings")
    if errors:
        return {}, {}, {}
    checks: dict[str, list[dict]] = {}
    for result, destination in results.items():
        argv = (DEFAULT_CHECKS.get((operation, item, result))
                if isinstance(operation, str) and isinstance(item, str) else None)
        check = {"argv": deepcopy(argv)} if argv else {}
        if operation == "review" and item == "diagnosis" and result == "pass":
            if "revise" not in results:
                errors.append(f"node '{name}': review diagnosis pass requires a revise result")
            else:
                check["on_refuse"] = results["revise"]
        if isinstance(item, str) and item.startswith("artefact.") and result == "pass":
            check = {"argv": ["task", "artefact", "gate", "--task-folder", "{task_folder}", "--stage", item[9:]]}
        if check:
            _append(checks, destination, [check])
    node = {key: deepcopy(value) for key, value in source.items()
            if key not in _SOURCE_KEYS | {"next", "reminder"}}
    if "test_record" in source:
        if operation != "test" or not isinstance(source["test_record"], bool):
            errors.append(f"node '{name}': test_record requires a boolean on a test operation")
        elif source["test_record"]:
            node["test_record"] = True
            for result in ("pass", "no_suite"):
                if result in results:
                    _append(checks, results[result], [{"argv": ["task", "test", "gate", "--expect", "passed"]}])
    if "test_commands" in source:
        commands = source["test_commands"]
        if (not node.get("test_record") or not isinstance(commands, list) or not commands
                or any(not isinstance(argv, list) or not argv or
                       any(not isinstance(part, str) or not part.strip() for part in argv) for argv in commands)):
            errors.append(f"node '{name}': test_commands needs test_record and a list of command arrays")
    reminder = deepcopy(source.get("reminder", {}))
    if not isinstance(reminder, dict):
        errors.append(f"node '{name}': reminder must be a mapping")
        reminder = {}
    if isinstance(operation, str) and operation in OPERATIONS:
        defaults = OPERATIONS[operation]
        action = _ACTIONS.get((operation, item), defaults[0]) if isinstance(item, str) else defaults[0]
        if node.get("test_record"):
            action = "Use {test_skill} with task test run -- PROGRAM [ARG ...] for each test and read the output."
        reminder.setdefault("do", action)
        reminder.setdefault("leave", defaults[1])
    for key in ("do", "leave", "branches"):
        if key in source:
            reminder[key] = deepcopy(source[key])
    if reminder:
        node["reminder"] = reminder
    if "next" in source:
        node["next"] = list(dict.fromkeys(edges.values() if isinstance(edges, dict) else edges))
    return node, results, checks


def _rounds(name: str, source: dict, nodes: dict, results: dict, checks: dict,
            all_results: dict, all_checks: dict, errors: list[str]) -> None:
    rounds = source.get("rounds")
    if rounds is None:
        return
    if not isinstance(rounds, dict):
        errors.append(f"node '{name}': rounds must be a mapping")
        return
    limit, since, exits, fallback = (rounds.get(key) for key in ("limit", "since", "exits", "on_refuse"))
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        errors.append(f"node '{name}': rounds limit must be a positive integer")
    if not isinstance(since, str) or since == name or since not in nodes:
        errors.append(f"node '{name}': rounds since '{since}' must name a different node")
    if not isinstance(exits, list) or not exits or any(not isinstance(result, str) or result not in results for result in exits):
        errors.append(f"node '{name}': rounds exits must name defined results")
    if not isinstance(fallback, str) or fallback not in nodes:
        errors.append(f"node '{name}': rounds on_refuse '{fallback}' is not a defined node")
    if errors or not isinstance(exits, list):
        return
    argv = ["task", "state", "rounds", "--node", name, "--limit", str(limit),
            "--entry-node", since, "--dir", "{session_dir}"]
    destinations = nodes[name]["next"]
    if fallback not in destinations:
        index = max(destinations.index(results[result]) for result in exits) + 1
        destinations.insert(index, fallback)
    for result in exits:
        _append(checks, results[result], [{"argv": argv, "on_refuse": fallback}])
    cap_results = all_results[fallback]
    if "done" not in cap_results or "retry" not in cap_results:
        errors.append(f"node '{fallback}': rounds fallback requires done and retry results")
        return
    for result, extra in (("done", ["--at-limit"]), ("retry", [])):
        _append(all_checks[fallback], cap_results[result], [{"argv": [*argv, *extra]}])


def is_definition(source: dict) -> bool:
    return "start" in source or any(
        isinstance(node, dict) and (set(node) & (_SOURCE_KEYS - {"test_record"}) or isinstance(node.get("next"), dict))
        for node in source["nodes"].values()
    )


def expand(source: dict) -> dict:
    """Return a complete machine without operation syntax. Raise ValueError for invalid operation definitions."""
    if not isinstance(source, dict) or not isinstance(source.get("nodes"), dict) or not source["nodes"]:
        raise ValueError("machine requires a non-empty nodes mapping")
    data = deepcopy(source)
    errors: list[str] = []
    raw_nodes = data["nodes"]
    if not is_definition(source):
        return data
    nodes, all_results, all_checks = {}, {}, {}
    for name, raw in raw_nodes.items():
        if not isinstance(raw, dict):
            errors.append(f"node '{name}': must be a mapping")
            continue
        node_errors: list[str] = []
        nodes[name], all_results[name], all_checks[name] = _node(name, raw, node_errors)
        errors.extend(node_errors)
    if errors:
        raise ValueError("\n".join(errors))
    for name, raw in raw_nodes.items():
        node_errors = []
        _rounds(name, raw, nodes, all_results[name], all_checks[name], all_results, all_checks, node_errors)
        errors.extend(node_errors)
    for name, raw in raw_nodes.items():
        results, checks = all_results[name], all_checks[name]
        for key in ("replace_checks", "exit_checks"):
            declared = raw.get(key, {})
            if not isinstance(declared, dict):
                errors.append(f"node '{name}': {key} must map results to checks")
                continue
            for result, value in declared.items():
                if result not in results:
                    errors.append(f"node '{name}': {key} names undefined result '{result}'")
                    continue
                additions = _checks(value, f"node '{name}' {key}.{result}", errors, allow_empty=key == "replace_checks")
                if key == "replace_checks":
                    checks[results[result]] = additions
                else:
                    _append(checks, results[result], additions)
        reminder = nodes[name].get("reminder", {})
        if not isinstance(reminder.get("exit_checks", {}), dict):
            errors.append(f"node '{name}': reminder.exit_checks must map destinations to checks")
            continue
        for destination, check in reminder.get("exit_checks", {}).items():
            _append(checks, destination, _checks(check, f"node '{name}' exit_checks.{destination}", errors))
        checks = {destination: values[0] if len(values) == 1 else values
                  for destination, values in checks.items() if values}
        reminder.pop("exit_checks", None)
        if checks:
            before_branches = ((raw.get("uses") == "review" and raw.get("input") not in {"diagnosis"}
                                and not str(raw.get("input", "")).startswith("artefact."))
                               or (raw.get("uses"), raw.get("input")) == ("author", "design")
                               or any(isinstance(other.get("rounds"), dict)
                                      and other["rounds"].get("on_refuse") == name for other in raw_nodes.values()))
            branches = reminder.pop("branches", None) if before_branches else None
            reminder["exit_checks"] = checks
            if branches is not None:
                reminder["branches"] = branches
            nodes[name]["reminder"] = reminder
    if errors:
        raise ValueError("\n".join(errors))
    start = data.pop("start", None)
    if start is not None:
        if not isinstance(start, str) or start not in nodes or start in {"clarify", "succeeded", "failed"}:
            raise ValueError(f"start '{start}' must name a work node")
        if "clarify" not in nodes:
            do, leave = OPERATIONS["clarify"]
            nodes = {"clarify": {"reminder": {"do": do, "leave": leave}, "next": [start]}, **nodes}
        for terminal in ("succeeded", "failed"):
            nodes.setdefault(terminal, {"terminal": True})
    data["nodes"] = nodes
    return data
