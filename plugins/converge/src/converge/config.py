"""Layered `converge.yaml`: built-in defaults < caller < user < project < task.

Layers merge key by key; a list replaces the inherited list. A layer can instead give
`{append: [rule, ...]}` at `attack_if`, `report_if` or `choice_if` under `cutoff.lenses.<lens>`.
The merge adds those rules after the inherited ones (an empty list when no lower layer sets the
list), so the effective config and a slate snapshot hold plain lists only. The caller layer is
the file a skill passes to `init --defaults`. The user layer is `~/.claude/converge.yaml`, or
`~/.codex/converge.yaml` when `BOOTGEAR_HOST=codex`.
"""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml
from bootgear_cli.hook_loader import profile_root

from . import finder_routing, model

NAME = "converge"
LAYER_NAMES = ("caller", "user", "project", "task")

DEFAULTS: dict[str, Any] = {
    "cutoff": {
        "difficulty_basis": "artifact",
        "report_rules": [],
        "lenses": {"default": {
            "attack_if": [
                {"reach": ["normal", "crafted"], "impact": ["security", "data-loss", "wrong-output"]},
            ],
            "report_if": [
                {"status": ["survived", "disputed"], "reach": ["normal", "crafted"],
                 "impact": ["security", "data-loss", "wrong-output"]},
            ],
            "choice_if": [],
        }},
        "rereview": {"lenses": {}},
        "cheap": {"enabled": True, "files": 1, "lines": 10, "trivial_lines": 3, "tests": 1,
                  "test_globs": ["**/test_*", "**/*_test.*", "**/tests/**", "**/*.test.*",
                                 "**/*.spec.*"]},
    },
    "caps": {"cut_rounds": 5, "per_lens": {"default": 50}, "agents": model.MAX_AGENTS,
             "checks_per_batch": 225, "fresh_eye": 5, "batch_items": 30, "claims": 20},
    "angles": {"files": [], "disable": []},
    "steps": {"escalate": True, "gap_hunt": True, "cut": "both"},
    "parallelism": model.DEFAULT_PARALLELISM.copy(),
}
# Higher layers override these profiles; `null` removes a profile.
CLAUDE_NATIVE_PROFILES = {seat: {"model": "opus", "effort": "high"}
                          for seat in (model.GAP_HUNTER, "cutter")}
SCHEMA = {
    "cutoff": ("report_rules", "lenses", "rereview", "cheap", "difficulty_basis"),
    "caps": ("cut_rounds", "per_lens", "agents", "checks_per_batch", "fresh_eye", "batch_items", "claims"),
    "angles": ("files", "disable"),
    "steps": ("escalate", "gap_hunt", "cut"),
    "parallelism": tuple(model.DEFAULT_PARALLELISM),
    "finder_routing": ("default", "groups", *finder_routing.STAGES),
    "native_profiles": finder_routing.NATIVE_SEATS,
}
# When the cutter rates: before the attack, after it, both, or never.
CUT_MODES = ("before", "after", "both", "none")
# The rule lists one `cutoff.lenses.<lens>` table may hold.
LENS_KEYS = ("attack_if", "report_if", "choice_if")
CHEAP_KEYS = ("enabled", "files", "lines", "trivial_lines", "tests", "test_globs")


class ConfigError(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


def user_path() -> Path:
    return profile_root(os.environ.get("BOOTGEAR_HOST", "claude")) / f"{NAME}.yaml"


def _load(path: Path, label: str) -> tuple[Any, bool]:
    if not path.exists():
        return {}, False
    if not path.is_file():
        raise ConfigError([f"{label} config is not a file: {path}"])
    try:
        value = yaml.safe_load(path.read_text())
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ConfigError([f"cannot read {label} config {path}: {exc}"]) from exc
    return {} if value is None else value, True


def _is_append_shape(value: Any) -> bool:
    """A mapping whose only key is `append`; the validator checks its value."""
    return isinstance(value, dict) and set(value) == {"append"}


def _is_append(value: Any) -> bool:
    return _is_append_shape(value) and isinstance(value["append"], list)


def _merge(base: Any, override: Any) -> Any:
    """`override` over `base`; an append form becomes `base` plus its rules, even when `base` is absent."""
    if _is_append(override):
        inherited = base if isinstance(base, list) else []
        return copy.deepcopy(inherited) + copy.deepcopy(override["append"])
    if isinstance(override, dict):
        result = copy.deepcopy(base) if isinstance(base, dict) else {}
        for key, value in override.items():
            result[key] = _merge(result.get(key), value)
        return result
    return copy.deepcopy(override)


def _rules(value: Any, where: str, problems: list[str]) -> None:
    if not isinstance(value, list):
        problems.append(f"{where} must be a list of rules")
        return
    for i, rule in enumerate(value):
        at = f"{where}[{i}]"
        if not isinstance(rule, dict) or not rule:
            problems.append(f"{at} must be a non-empty mapping field -> allowed values")
            continue
        for name, allowed in rule.items():
            if name not in model.RULE_FIELDS:
                problems.append(f"{at}: unknown field {name!r} (allowed: {', '.join(model.RULE_FIELDS)})")
                continue
            if name in model.RULE_MINIMUMS:
                if not isinstance(allowed, int) or isinstance(allowed, bool) or allowed < 0:
                    problems.append(f"{at}.{name} must be a non-negative integer; got {allowed!r}")
                continue
            if not isinstance(allowed, list) or not allowed:
                problems.append(f"{at}.{name} must be a non-empty list")
                continue
            enum = model.RULE_FIELDS[name]
            for item in allowed:
                if not isinstance(item, str) or (enum is not None and item not in enum):
                    choices = ", ".join(enum) if enum else "a lens id"
                    problems.append(f"{at}.{name}: bad value {item!r} (allowed: {choices})")


def _per_lens(item: Any, where: str, complete: bool, problems: list[str]) -> None:
    if not isinstance(item, dict):
        problems.append(f"{where} must be a map; use per_lens: {{default: <n>}}")
        return
    for lens, cap in item.items():
        if not isinstance(lens, str) or not lens:
            problems.append(f"{where} keys must be non-empty strings; got {lens!r}")
        elif not isinstance(cap, int) or isinstance(cap, bool) or cap < 1:
            problems.append(f"{where}.{lens} must be a positive integer; got {cap!r}")
    if complete and "default" not in item:
        problems.append(f"{where} needs a `default` key")


def _lens_tables(item: Any, where: str, complete: bool, problems: list[str],
                 allow_append: bool = False) -> None:
    """A map of lens -> {attack_if, report_if, choice_if}; `complete` needs `default`.
    `allow_append` accepts `{append: [rule, ...]}` for a rule list."""
    if not isinstance(item, dict):
        problems.append(f"{where} must be a map of lens -> {', '.join(LENS_KEYS)}")
        return
    for lens, table in item.items():
        if not isinstance(lens, str) or not lens:
            problems.append(f"{where} keys must be non-empty strings; got {lens!r}")
            continue
        if not isinstance(table, dict):
            problems.append(f"{where}.{lens} must be a map of {', '.join(LENS_KEYS)}")
            continue
        for key, rules in table.items():
            if key not in LENS_KEYS:
                problems.append(f"{where}.{lens}: unknown key {key!r} "
                                f"(allowed: {', '.join(LENS_KEYS)})")
            elif allow_append and isinstance(rules, dict) and "append" in rules:
                if not _is_append_shape(rules):
                    problems.extend(f"{where}.{lens}.{key}: unknown key {extra!r} "
                                    "(allowed: append)" for extra in rules if extra != "append")
                _rules(rules["append"], f"{where}.{lens}.{key}.append", problems)
            else:
                _rules(rules, f"{where}.{lens}.{key}", problems)
    if complete and "default" not in item:
        problems.append(f"{where} needs a `default` key")


def _rereview(item: Any, where: str, complete: bool, problems: list[str]) -> None:
    if not isinstance(item, dict):
        problems.append(f"{where} must be a map with key `lenses`")
        return
    for key in item:
        if key != "lenses":
            problems.append(f"{where}: unknown key {key!r} (allowed: lenses)")
    if "lenses" in item:
        _lens_tables(item["lenses"], f"{where}.lenses", False, problems)
    elif complete:
        problems.append(f"{where}.lenses is missing")


def _cheap(item: Any, where: str, complete: bool, problems: list[str]) -> None:
    if not isinstance(item, dict):
        problems.append(f"{where} must be a map of {', '.join(CHEAP_KEYS)}")
        return
    for key in item:
        if key not in CHEAP_KEYS:
            problems.append(f"{where}: unknown key {key!r} (allowed: {', '.join(CHEAP_KEYS)})")
    for key in CHEAP_KEYS:
        if key not in item:
            if complete:
                problems.append(f"{where}.{key} is missing")
            continue
        value = item[key]
        if key == "enabled":
            if not isinstance(value, bool):
                problems.append(f"{where}.{key} must be true or false; got {value!r}")
        elif key == "test_globs":
            if not isinstance(value, list) or not all(isinstance(x, str) and x for x in value):
                problems.append(f"{where}.{key} must be a list of non-empty strings")
        elif not isinstance(value, int) or isinstance(value, bool) or value < 0:
            problems.append(f"{where}.{key} must be a non-negative integer; got {value!r}")


def validate_config(value: Any, label: str, complete: bool = False, *,
                    native_host: str | None = None) -> list[str]:
    """Problems in one layer, or with `complete` in the effective config or a snapshot."""
    problems: list[str] = []
    if not isinstance(value, dict):
        return [f"{label}: top level must be a mapping"]
    for key in value:
        if key not in SCHEMA:
            problems.append(f"{label}: unknown key {key!r} (allowed: {', '.join(SCHEMA)})")
    for section, keys in SCHEMA.items():
        if section not in value:
            if complete and section not in ("parallelism", "finder_routing", "native_profiles"):
                problems.append(f"{label}: missing section {section!r}")
            continue
        body = value[section]
        if section in ("finder_routing", "native_profiles"):
            host = os.environ.get("BOOTGEAR_HOST", "claude") if native_host is None else native_host
            validator = finder_routing.validate if section == "finder_routing" else finder_routing.validate_native
            problems.extend(validator(body, host, f"{label}: {section}", complete=complete))
            continue
        if not isinstance(body, dict):
            problems.append(f"{label}: {section} must be a mapping")
            continue
        for key in body:
            if key not in keys:
                problems.append(f"{label}: unknown key {section}.{key} (allowed: {', '.join(keys)})")
        for key in keys:
            where = f"{label}: {section}.{key}"
            if key not in body:
                if complete:
                    problems.append(f"{where} is missing")
                continue
            item = body[key]
            if section == "cutoff" and key == "difficulty_basis":
                if item not in ("artifact", "implementation"):
                    problems.append(f"{where} must be one of artifact, implementation; got {item!r}")
            elif section == "cutoff" and key == "lenses":
                _lens_tables(item, where, complete, problems, allow_append=not complete)
            elif section == "cutoff" and key == "rereview":
                _rereview(item, where, complete, problems)
            elif section == "cutoff" and key == "cheap":
                _cheap(item, where, complete, problems)
            elif section == "caps" and key == "per_lens":
                _per_lens(item, where, complete, problems)
            elif section == "caps":
                if not isinstance(item, int) or isinstance(item, bool) or item < 1:
                    problems.append(f"{where} must be a positive integer; got {item!r}")
                elif key == "agents" and item > model.MAX_AGENTS:
                    problems.append(f"{where} must be at most {model.MAX_AGENTS} "
                                    f"(agents per task, main included); got {item!r}")
            elif section == "steps" and key == "cut":
                if item not in CUT_MODES:
                    problems.append(f"{where} must be one of {', '.join(CUT_MODES)}; got {item!r}")
            elif section == "steps":
                if not isinstance(item, bool):
                    problems.append(f"{where} must be true or false; got {item!r}")
            elif section == "parallelism":
                if not isinstance(item, int) or isinstance(item, bool) or item < 1:
                    problems.append(f"{where} must be a positive integer; got {item!r}")
            elif not isinstance(item, list) or not all(isinstance(x, str) and x for x in item):
                problems.append(f"{where} must be a list of non-empty strings")
    cutoff = value.get("cutoff")
    if (complete and isinstance(cutoff, dict) and cutoff.get("difficulty_basis") == "implementation"
            and isinstance(cutoff.get("cheap"), dict) and cutoff["cheap"].get("enabled") is not False):
        problems.append(f"{label}: implementation requires cutoff.cheap.enabled false")
    parallelism = value.get("parallelism")
    if complete and isinstance(parallelism, dict):
        ceiling = parallelism.get("max_workers")
        if type(ceiling) is int and ceiling >= 1:
            for seat in model.WORKER_SEATS:
                count = parallelism.get(seat)
                if type(count) is int and count > ceiling:
                    problems.append(f"{label}: parallelism.{seat} is {count}, above max_workers {ceiling}")
    return problems


def resolve(project_root: Path, task_path: Path | None,
            caller_path: Path | None = None) -> dict[str, Any]:
    """Merge the layers onto the defaults; raise ConfigError listing every problem."""
    project_root = project_root.expanduser().resolve()
    paths: dict[str, Path | None] = {
        "caller": caller_path.expanduser() if caller_path else None,
        "user": user_path(),
        "project": project_root / ".bootgear" / "config" / f"{NAME}.yaml",
        "task": task_path.expanduser() if task_path else None,
    }
    problems: list[str] = []
    effective: Any = copy.deepcopy(DEFAULTS)
    if os.environ.get("BOOTGEAR_HOST", "claude") == "claude":
        effective["native_profiles"] = copy.deepcopy(CLAUDE_NATIVE_PROFILES)
    sources = []
    routing_paths: list[str] = []
    layers_read = True
    for layer in LAYER_NAMES:
        path = paths[layer]
        if path is None:
            sources.append({"layer": layer, "path": "<none>", "present": False})
            continue
        if layer in ("caller", "task") and not path.is_file():
            layers_read = False
            problems.append(f"{layer} config does not exist: {path}")
            sources.append({"layer": layer, "path": str(path), "present": False})
            continue
        try:
            value, present = _load(path, layer)
        except ConfigError as exc:
            layers_read = False
            problems.extend(exc.problems)
            continue
        layer_problems = validate_config(value, f"{layer} {path}")
        problems.extend(layer_problems)
        if isinstance(value, dict) and "finder_routing" in value:
            routing_paths.append(str(path))
            if layer_problems:
                value = {"finder_routing": value["finder_routing"]}
        elif layer_problems:
            continue
        effective = _merge(effective, value)
        sources.append({"layer": layer, "path": str(path), "present": present})
    routing = effective.get("finder_routing")
    staged = isinstance(routing, dict) and any(stage in routing for stage in finder_routing.STAGES)
    if not problems:
        problems.extend(validate_config(effective, "effective", complete=True))
    elif staged and layers_read:
        problems.extend(finder_routing.missing_profiles(routing, "effective: finder_routing"))
    if staged and layers_read and routing.get("groups"):
        files = ", ".join(dict.fromkeys(routing_paths))
        problems.append(f"finder_routing.groups conflicts with stage profiles. Check {files}. "
                        "Set groups: [] or remove the stage profiles.")
    if problems:
        raise ConfigError(problems)
    if staged:
        for stage in finder_routing.STAGES:
            routing.setdefault(stage, copy.deepcopy(routing["default"]))
    return {"project_root": str(project_root), "sources": sources, "effective": effective}


def rereview(effective: dict[str, Any]) -> dict[str, Any]:
    """`effective` with `cutoff.rereview.lenses` laid over `cutoff.lenses`: for each lens it
    names, the rule lists it gives replace that lens's, and the lens keeps its other lists. A
    lens with no table of its own starts from `default`."""
    cutoff = effective["cutoff"]
    lenses = copy.deepcopy(cutoff["lenses"])
    for lens, overlay in cutoff["rereview"]["lenses"].items():
        base = cutoff["lenses"].get(lens, cutoff["lenses"]["default"])
        lenses[lens] = {**copy.deepcopy(base), **copy.deepcopy(overlay)}
    return {**effective, "cutoff": {**cutoff, "lenses": lenses}}
