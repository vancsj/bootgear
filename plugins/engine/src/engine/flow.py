"""Bind operation descriptions to an executable graph once, before storage."""
from functools import cache
from pathlib import Path

import yaml

from .operations import expand, fields, is_definition, skill_field

BUILTINS = Path(__file__).resolve().parents[2] / "state-machines"


@cache
def builtin_sources() -> dict:
    return {path.stem: yaml.safe_load(path.read_text()) for path in BUILTINS.glob("*.yaml")}


def bind(source: dict) -> dict:
    """Keep only the operation identity and result names beside the complete graph."""
    nodes = source.get("nodes")
    if not isinstance(nodes, dict) or not nodes:
        raise ValueError("expected a non-empty nodes mapping")
    if any(not isinstance(name, str) or not name for name in nodes):
        raise ValueError("node names must be nonempty strings")
    if not is_definition(source):
        mixed = [name for name, node in nodes.items() if isinstance(node, dict)
                 and ("test_record" in node or "test_commands" in node)]
        if mixed and "operations" not in source:
            raise ValueError(f"{', '.join(mixed)}: use test_record with uses: test and a pass or no_suite result")
        if "operations" in source:
            records = source["operations"]
            if not isinstance(records, dict) or any(
                name not in nodes or not isinstance(record, dict) for name, record in records.items()
            ):
                raise ValueError("operations must map node names to their bindings")
        return source
    machine = expand(source)
    machine["operations"] = {
        name: {key: node[key] for key in ("uses", "input", "next", "rounds", "test_record", "test_commands") if key in node}
        for name, node in nodes.items() if not node.get("terminal")
    }
    for name, record in machine["operations"].items():
        if "exit_checks" in nodes[name] or "replace_checks" in nodes[name]:
            record["project_checks"] = True
    return machine


@cache
def _legacy_fields():
    """Complete graphs predate operation labels. Derive their conventions from the fixed flows."""
    skills, contracts = {}, {}
    for label, source in builtin_sources().items():
        contracts[label] = {key for key in requirements(source["nodes"]) if not key.endswith("_skill")}
        for name, node in source["nodes"].items():
            skills.setdefault(name, set()).update(
                key for key in fields({"nodes": {name: node}}) if key.endswith("_skill"))
    return skills, contracts


def reminder_skills(machine: dict) -> dict[str, str]:
    """Keep shipped reminders intact. Use the same bindings as settlement for other graphs."""
    nodes = machine["nodes"]
    original = builtin_sources().get(str(machine.get("name")))
    if original and nodes.keys() == original["nodes"].keys() and nodes == expand(original)["nodes"]:
        return {}
    skills, _ = _legacy_fields()
    result = {}
    for name in nodes:
        step = machine.get("operations", {}).get(name, {})
        if "uses" in step:
            if field := skill_field(step):
                result[name] = field
        elif skills.get(name):
            result[name] = next(iter(skills[name]))
    return result


def requirements(operations: dict) -> set[str]:
    required = fields({"nodes": operations})
    if any(node.get("uses") == "author" and node.get("input") == "ticket" for node in operations.values()):
        required.add("ticket_path")
    return required


def bindings(data: dict, machine: dict | None = None) -> set[str]:
    if machine is None:
        machine = yaml.safe_load(data["state_machine"])
    if not isinstance(machine, dict):
        raise TypeError("expected a machine mapping")
    if "operations" in machine:
        return requirements(machine["operations"])
    skills, contracts = _legacy_fields()
    label = str(data.get("task_type"))
    if label not in contracts:
        label = str(machine.get("name"))
    required = set(contracts.get(label, ()))
    for node in machine.get("nodes", {}).values():
        reminder = node.get("reminder") if isinstance(node, dict) else None
        if isinstance(reminder, dict) and any(
            "{task_folder}" in str(reminder.get(key)) for key in ("leave_check", "exit_checks")
        ):
            required.add("task_folder")
    for name in machine.get("nodes", {}):
        required.update(skills.get(name, ()))
    return required


def review_routes(machine: dict) -> tuple[list[str], list[str]]:
    """Find an unreviewed path from each edit. A later edit starts its own search."""
    from collections import deque

    operations = machine.get("operations", {})
    nodes = machine["nodes"]
    errors: list[str] = []
    warnings: list[str] = []
    reason = machine.get("review_reason")
    if "review_reason" in machine and (not isinstance(reason, str) or not reason.strip() or len(reason.splitlines()) != 1):
        return ["review_reason must be one nonempty line"], []
    for name, edit in operations.items():
        item = edit.get("input")
        if edit.get("uses") not in {"author", "fix"} or item not in {
            "implementation", "change", "spec", "design", "document",
        }:
            continue
        target = "change" if item == "implementation" else item
        pending = deque([[name]])
        seen = set()
        while pending:
            route = pending.popleft()
            here = route[-1]
            if here in seen or here == "failed":
                continue
            seen.add(here)
            step = operations.get(here, {})
            if here == "succeeded" or step.get("uses") == "deliver":
                issue = f"{' -> '.join(route)}: missing independent review of {target}"
                if reason or target == "document":
                    warnings.append(f"{issue} ({reason})" if reason else issue)
                else:
                    errors.append(f"{issue}. Add review or set review_reason on the machine.")
                break
            if step.get("uses") == "review" and step.get("input") == target:
                continue
            for dest in nodes[here].get("next", []):
                if here == name and _approved_inline(name, edit, dest, machine):
                    continue
                pending.append([*route, dest])
    return errors, warnings


def _approved_inline(name: str, edit: dict, dest: str, machine: dict) -> bool:
    """The fixed spec loops apply independently reviewed inline patches on the author exit."""
    exits = edit.get("next", {})
    if edit.get("input") not in {"design", "spec"} or exits.get("inline") != dest:
        return False
    reviewer = machine["operations"].get(exits.get("done"), {})
    return (reviewer.get("uses") == "review" and reviewer.get("input") == edit["input"]
            and reviewer["next"].get("pass") == dest and reviewer["next"].get("revise") == name)
