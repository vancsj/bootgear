"""Select each role's instructions and validate its bound sources."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from bootgear_cli import coordination_delivery

from . import ledger

REFERENCES = Path(__file__).resolve().parents[2] / "skills" / "converge" / "references"


def scope(artifact: Path | None, brief: Path | None) -> dict[str, Any]:
    """Read a stage and projectable source paths before any slate write."""
    if artifact is None and brief is None:
        return {"stage": "generic", "paths": [], "limits": [], "finder_paths": [], "filing_paths": []}
    if artifact is None or brief is None:
        raise ledger.LedgerError(["use --artifact and --advisor-brief together"])
    try:
        data = yaml.safe_load(brief.read_text())
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise ledger.LedgerError([f"cannot read role scope: {error}"]) from error
    if not isinstance(data, dict) or set(data) - {"stage", "paths", "limits", "finder_paths", "filing_paths"}:
        raise ledger.LedgerError(["role scope must contain stage, paths, limits and optional finder_paths or filing_paths"])
    problems = []
    if data.get("stage") not in ("spec", "code", "artefact", "generic"):
        problems.append("scope stage must be spec, code, artefact or generic")
    for name in ("paths", "limits", "finder_paths", "filing_paths"):
        value = data.setdefault(name, [])
        if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
            problems.append(f"scope {name} must be a list of nonempty strings")
            data[name] = []
            continue
        if name == "limits":
            continue
        resolved = [(brief.parent / path).resolve() for path in value]
        problems.extend(f"scope {name} file does not exist: {path}" for path in resolved if not path.is_file())
        data[name] = list(dict.fromkeys(map(str, resolved)))
    if not artifact.is_file():
        problems.append(f"artifact file does not exist: {artifact}")
    data["paths"] = list(dict.fromkeys([str(artifact.resolve()), *data["paths"]]))
    shared = {*data["paths"], *data["filing_paths"]}
    if str(brief.resolve()) in shared or str(brief.resolve()) in data["finder_paths"]:
        problems.append(f"the role scope is private and cannot be a source: {brief}")
    if overlap := shared.intersection(data["finder_paths"]):
        problems.append("finder_paths must be separate from common paths and filing_paths: " + ", ".join(sorted(overlap)))
    if problems:
        raise ledger.LedgerError(problems)
    return data


def _section(text: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    return match.group(1).strip() if match else ""


def _seat_section(text: str, role: str) -> str:
    if role not in {"r1", "r2"}:
        return text
    parts = re.split(r"^### (r1|r2)\s*\n", text, flags=re.MULTILINE)
    return "\n\n".join([parts[0].strip(), *(parts[i + 1].strip()
                         for i in range(1, len(parts), 2) if parts[i] == role)]).strip()


def brief(role: str, selected: dict[str, Any], mode: str, *, inventory: bool = False) -> dict[str, str]:
    """Render the goal, order, limits and matching role rules once."""
    name = "refuter" if role in {"r1", "r2"} else role
    try:
        text = (REFERENCES / f"{name}.md").read_text()
    except OSError as error:
        raise ledger.LedgerError([f"cannot read {name} role instructions: {error}"]) from error
    stage = _seat_section(_section(text, selected["stage"]), role)
    if not stage:
        raise ledger.LedgerError([f"{name}.md has no {selected['stage']} instructions for {role}"])
    goal, _, rules = stage.partition("\n\n")
    filing = selected["filing_paths"] if role in {"finder", "gap-hunter"} else []
    paths = [path for path in selected["paths"] if path not in filing]
    if role == "finder":
        paths.extend(selected["finder_paths"])
    parts = [goal.replace("{mode}", mode)]
    if role == "finder" and inventory:
        parts.append(_section(text, "order"))
    parts.append("After joining, poll. As a new participant or after context compaction, "
                 "read the named rules, request, artefact and evidence in full. "
                 "With context from earlier rounds, read only new or changed files in full. "
                 "For each claim, search and read the original sources yourself. Reopen cited passages as needed. "
                 "Skip skill files. Submit one act call per assignment.")
    if selected["limits"]:
        parts.append("Limits:\n" + "\n".join(selected["limits"]))
    if paths:
        parts.append("Sources:\n" + "\n".join(paths))
    if filing:
        label = ("File PR assertions only from the eligible quotes below. An empty list excludes all PR assertions."
                 if selected["stage"] == "code" else "Filing sources:")
        parts.append(label + "\n" + "\n".join(filing))
    opening = "\n\n".join(parts)
    parts = [("Keep artefacts read only. Write only assigned workflow records and permitted memory-ledger entries. "
             "Keep other roles' reasoning private. Read every work page before acting. "
             "Recover this brief with lookup brief <seat>. Recover definitions with lookup angle or lookup claim. "
             "For missing pages use lookup work or lookup result "
             "with the original assignment, presentation and first missing offset. Follow next_offset to the end. "
             "If recovery fails, stop and report the gap.")]
    parts.extend(part for part in (rules, _section(text, "common")) if part)
    if inventory:
        parts.append(_section(text, "inventory"))
    return {"opening": opening, "instructions": "\n\n".join(parts)}


def validate_request(slate, *, main=False) -> None:
    """Refuse changed sources before a coordinated worker uses the request."""
    source = slate.events[0].get("request_source") if slate.coordinated else None
    if source:
        coordination_delivery.validate_request(source, main=main)


def request_source(slate) -> dict[str, str] | None:
    """The bound source or inline text without reading historical files."""
    source = slate.events[0].get("request_source")
    return source or ({"text": slate.request} if slate.request else None)
