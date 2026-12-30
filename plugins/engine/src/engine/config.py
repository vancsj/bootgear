"""Resolve layered YAML configuration and optional model reports."""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path
from typing import Any, NoReturn

import yaml
from bootgear_cli.clikit import caller_cwd, caller_path, emit, host
from bootgear_cli.hook_loader import profile_root

from engine import seats

NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]*\Z")
LAYER_NAMES = ("user", "project", "task")


def _fail(message: str) -> NoReturn:
    sys.exit(f"invalid configuration: {message}")


def _load(path: Path, label: str) -> tuple[Any, bool]:
    if not path.exists():
        return {}, False
    if not path.is_file():
        _fail(f"{label} config is not a file: {path}")
    try:
        value = yaml.safe_load(path.read_text())
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        _fail(f"cannot read {label} config {path}: {exc}")
    return {} if value is None else value, True


def _merge(base: Any, override: Any) -> Any:
    if isinstance(base, dict) and isinstance(override, dict):
        result = copy.deepcopy(base)
        for key, value in override.items():
            result[key] = _merge(result[key], value) if key in result else copy.deepcopy(value)
        return result
    return copy.deepcopy(override)


def _model_report(value: Any, path: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    if not isinstance(value, dict):
        return []
    report = []
    if {"model", "effort", "profile"} & value.keys():
        report.append({
            "path": ".".join(path) or "<root>",
            "model": value.get("model"),
            "effort": value.get("effort"),
            "profile": value.get("profile"),
        })
    for key, child in value.items():
        if isinstance(key, str):
            report.extend(_model_report(child, (*path, key)))
    return report


SETTLE_NEXT = ("write `debate_party_config` and any `native_profiles` into settlement verbatim. "
               "Only native workers use model and effort. Profile labels are informational.")
SEATS_NEXT = ("write `converge_seats` into settlement verbatim together with `advisor_roles`; "
              "do not add an inherited seat; "
              "`refuter` in `advisor_roles.roles` needs `r2: advisor`, `gap-hunter` needs an advisor "
              "`gap-hunter` seat; only `r2` and `gap-hunter` may be `advisor`")


def _debate_party_config(effective: Any) -> dict[str, Any]:
    """Keep native dispatch settings and leave advisor launch settings with the launcher."""
    parties = effective.get("parties") if isinstance(effective, dict) else None
    if parties is None:
        return {}
    saved = copy.deepcopy(parties)
    if isinstance(saved, dict):
        for party_id, config in saved.items():
            if isinstance(config, dict):
                config.pop("profile", None)
                if party_id == "main-agent" or config.get("mechanism") == "advisor":
                    config.pop("model", None)
                    config.pop("effort", None)
    return {"parties": saved}


def native_launch(settlement: dict) -> dict[str, dict]:
    """Native tool arguments for configured roles in this run."""
    current = host()
    roles = dict(settlement.get("native_profiles", {}))
    parties = (settlement.get("debate_party_config") or {}).get("parties", {})
    custom = {item["id"]: item["mechanism"] for item in settlement.get("debate_parties") or []}
    for name, party in parties.items():
        mechanism = party.get("mechanism", custom.get(name))
        if name != "main-agent" and party.get("enabled", True) and mechanism != "advisor":
            roles[f"parties.{name}"] = party
    launches = {}
    for role, profile in roles.items():
        args = {key: profile[key] for key in ("model", "effort") if key in profile}
        if not args:
            continue
        if current == "codex":
            args["fork_turns"] = "none"
            if "effort" in args:
                args["reasoning_effort"] = args.pop("effort")
        elif current == "pi":
            args["role"] = {"spec-author": "writer", "impl": "impl"}.get(role, "debate")
        launches[role] = args
    return launches


def _converge_seats(effective: Any) -> tuple[Any, dict[str, str]]:
    """Every converge seat with its mechanism, native_subagent by default, and the
    inherited seats, which the settlement omits. A non-mapping `seats` is returned
    verbatim so settlement validation refuses it."""
    value = effective.get("seats") if isinstance(effective, dict) else None
    if value is None:
        return seats.resolved({}), {}
    if not isinstance(value, dict):
        return value, {}
    inherited = seats.inherited(value)
    return {seat: mechanism for seat, mechanism in seats.resolved(value).items()
            if seat not in inherited}, inherited


def resolve(name: str, project_root: Path, user_path: Path | None,
            project_path: Path | None, task_path: Path | None,
            report_models: bool) -> dict[str, Any]:
    if not NAME_RE.match(name):
        _fail(f"config name must match {NAME_RE.pattern}: {name!r}")
    project_root = project_root.resolve()
    if not project_root.is_dir():
        _fail(f"project root is not a directory: {project_root}")

    paths = {
        "user": (user_path or (profile_root(host() or "claude") / f"{name}.yaml")).expanduser(),
        "project": project_path or (project_root / ".bootgear" / "config" / f"{name}.yaml"),
        "task": task_path,
    }
    effective: Any = {}
    sources = []
    for layer in LAYER_NAMES:
        path = paths[layer]
        if path is None:
            value, present = {}, False
            display_path = "<none>"
        else:
            value, present = _load(path, layer)
            display_path = str(path)
        effective = _merge(effective, value)
        sources.append({"layer": layer, "path": display_path, "present": present})

    result: dict[str, Any] = {
        "name": name,
        "project_root": str(project_root),
        "sources": sources,
        "effective": effective,
    }
    if name == "debate-parties":
        result["debate_party_config"] = _debate_party_config(effective)
        if isinstance(effective, dict) and "native_profiles" in effective:
            result["native_profiles"] = effective["native_profiles"]
        result["next"] = SETTLE_NEXT
    if name == "converge-seats":
        result["converge_seats"], inherited = _converge_seats(effective)
        if inherited:
            result["inherited_seats"] = inherited
        result["next"] = SEATS_NEXT
    if report_models:
        result["model_report"] = _model_report(effective)
    return result


def cmd_resolve(args: argparse.Namespace) -> None:
    result = resolve(
        args.name,
        args.project_root,
        args.user_config,
        args.project_config,
        args.task_config_file,
        args.report == "models",
    )
    prose = [f"CONFIG    {result['name']} project={result['project_root']}"]
    for source in result["sources"]:
        state = "present" if source["present"] else "missing"
        prose.append(f"SOURCE    {source['layer']} {state} {source['path']}")
    for model in result.get("model_report", []):
        prose.append(f"MODEL     {model['path']} model={model['model'] or '<native default>'} "
                     f"effort={model['effort'] or '<native default>'} profile={model['profile'] or '<none>'}")
    if "debate_party_config" in result:
        prose.append(f"next: {SETTLE_NEXT}")
    if "converge_seats" in result:
        configured = result["converge_seats"]
        if isinstance(configured, dict):
            prose.extend(f"SEAT      {seat} {mechanism}" for seat, mechanism in configured.items())
        else:
            prose.append(f"SEAT      <invalid> {configured!r}")
        prose.extend(f"SEAT      {seat} advisor (inherited from {source})"
                     for seat, source in result.get("inherited_seats", {}).items())
        prose.append(f"next: {SEATS_NEXT}")
    # `--json` predates the output modes and keeps its indented shape.
    emit("json" if args.json else "prose", result, prose,
         json_text=json.dumps(result, indent=2, sort_keys=True))


def add_subparsers(sub: argparse._SubParsersAction) -> None:
    resolve_parser = sub.add_parser("resolve", help="resolve user/project/task configuration")
    resolve_parser.add_argument("--name", required=True, help="configuration name")
    resolve_parser.add_argument("--project-root", type=caller_path, default=caller_cwd(), help="project root for layered configuration")
    resolve_parser.add_argument("--user-config", type=caller_path, help="explicit user configuration YAML")
    resolve_parser.add_argument("--project-config", type=caller_path, help="explicit project configuration YAML")
    resolve_parser.add_argument("--task-config-file", type=caller_path, help="task configuration YAML; overrides lower layers")
    resolve_parser.add_argument("--report", choices=("none", "models"), default="none", help="optional resolved-model report (default: none)")
    resolve_parser.add_argument("--json", action="store_true", help="print resolved configuration as JSON")
    resolve_parser.set_defaults(func=cmd_resolve)
