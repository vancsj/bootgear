"""Preview the commands and bindings that a flow asks the user to approve."""
from pathlib import Path

from bootgear_cli.clikit import caller_cwd

from .flow import BUILTINS, bind, builtin_sources, requirements, review_routes
from .state_leave_checks import RESERVED_PLACEHOLDERS, _resolve_program
from .state_machine import LEAVE_CHECK_PLACEHOLDER_RE, check_list


def changes(machine: dict, baseline: dict | None) -> list[str]:
    from .flow_notices import notices

    warnings = review_routes(machine)[1]
    for name, operation in machine.get("operations", {}).items():
        exits = operation.get("next", {})
        if operation.get("test_record") and not {"pass", "no_suite"}.intersection(exits):
            warnings.append(f"{name}: test_record has no pass or no_suite result. No default test gate runs.")
        if operation.get("uses") == "review" and "pass" not in exits:
            warnings.append(f"{name}: review has no pass result. No default review gate runs.")
    if baseline is None:
        source = builtin_sources().get(machine.get("name"))
        if source:
            baseline = bind(source)
    return warnings + notices(baseline, machine)


def commands(machine: dict) -> list[str]:
    lines = []
    for name, node in machine["nodes"].items():
        project = machine.get("operations", {}).get(name, {}).get("project_checks", False)
        reminder = node.get("reminder") or {}
        checks = reminder.get("exit_checks", {})
        if "leave_check" in reminder:
            checks = {node["next"][0]: {"argv": reminder["leave_check"]}}
        for dest, group in checks.items():
            for check in check_list(group):
                argv = check["argv"]
                prefix = _resolve_program(argv[0], project)
                fallback = check.get("on_refuse", "stop")
                keys = sorted(set(LEAVE_CHECK_PLACEHOLDER_RE.findall(" ".join(argv))))
                sources = [f"{key}={'run' if key in RESERVED_PLACEHOLDERS else '--leave-arg'}" for key in keys]
                lines.append(f"{name} -> {dest}: {argv!r}, prefix={prefix or 'unresolved'}, "
                             f"cwd={caller_cwd() if project else Path.cwd()}, on_refuse={fallback} {' '.join(sources)}".rstrip())
    if lines:
        lines.insert(0, "Check command side effects before approval.")
    return lines


def preview(path: Path, machine: dict, against: dict | None, details: bool) -> dict:
    result = {}
    if details:
        required = requirements(machine.get("operations", {})) - {"ticket_path"}
        result.update(required=sorted(required), commands=commands(machine))
    if against or ("operations" in machine and path.parent != BUILTINS):
        result["notices"] = changes(machine, against)
    return result
