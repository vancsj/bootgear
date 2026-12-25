"""Bind operation descriptions to an executable graph once, before storage."""
from functools import cache
from pathlib import Path

import yaml

from .operations import expand, fields

BUILTINS = Path(__file__).resolve().parents[2] / "state-machines"


@cache
def builtin_sources() -> dict:
    return {path.stem: yaml.safe_load(path.read_text()) for path in BUILTINS.glob("*.yaml")}


def bind(source: dict) -> dict:
    """Keep only the operation identity and result names beside the complete graph."""
    nodes = source.get("nodes")
    if not isinstance(nodes, dict) or not nodes:
        raise ValueError("expected a non-empty nodes mapping")
    if "start" not in source and not any(
        isinstance(node, dict) and ("uses" in node or isinstance(node.get("next"), dict))
        for node in nodes.values()
    ):
        return source
    machine = expand(source)
    machine["operations"] = {
        name: {key: node[key] for key in ("uses", "input", "next") if key in node}
        for name, node in nodes.items() if not node.get("terminal")
    }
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
    required = set(contracts.get(str(data.get("task_type")), ()))
    for name in machine.get("nodes", {}):
        required.update(skills.get(name, ()))
    return required
