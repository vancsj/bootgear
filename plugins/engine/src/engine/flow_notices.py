"""Report changes to workflow controls without refusing a valid machine."""
from collections import deque
from copy import deepcopy

from .operations import expand


def _identity(machine: dict, name: str) -> tuple:
    operation = machine.get("operations", {}).get(name, {})
    if operation.get("uses"):
        return operation.get("uses"), operation.get("input")
    node = machine["nodes"][name]
    reminder = node.get("reminder", {})
    return None, reminder.get("do"), reminder.get("leave"), node.get("terminal", False)


def _matches(old: dict, new: dict) -> dict:
    before, after = old["nodes"], new["nodes"]
    matches = {name: name for name in before if name in after}
    unmatched = set(after) - set(matches.values())
    for name in before:
        if name in matches:
            continue
        identity = _identity(old, name)
        candidates = [candidate for candidate in unmatched if _identity(new, candidate) == identity]
        peers = [peer for peer in before if peer not in matches and _identity(old, peer) == identity]
        if len(candidates) == len(peers) == 1:
            matches[name] = candidates[0]
            unmatched.remove(candidates[0])
    return matches


def _checks(node: dict, destination: str) -> list[dict]:
    reminder = node.get("reminder", {})
    checks = reminder.get("exit_checks", {}).get(destination, [])
    result = [checks] if isinstance(checks, dict) else list(checks)
    if reminder.get("leave_check"):
        result = [{"argv": reminder["leave_check"]}, *result]
    return result


def _label(machine: dict, name: str, destination: str) -> str:
    results = machine.get("operations", {}).get(name, {}).get("next", {})
    if isinstance(results, dict):
        names = [result for result, target in results.items() if target == destination]
        if names:
            return f"{name}.{','.join(names)}"
    return f"{name} -> {destination}"


def _arcs(machine: dict, name: str) -> list[tuple[str, bool]]:
    node = machine["nodes"][name]
    result = [(destination, False) for destination in node.get("next", [])]
    for destination in node.get("next", []):
        for check in _checks(node, destination):
            if check.get("on_refuse"):
                result.append((check["on_refuse"], True))
    return result


def _path(machine: dict, start: str, guard: tuple | None = None) -> list[tuple]:
    queue = deque([(start, [])])
    seen = {start}
    while queue:
        name, route = queue.popleft()
        operation = machine.get("operations", {}).get(name, {})
        if name == "succeeded" or operation.get("uses") == "deliver" or name == "delivery":
            return route
        for destination, refused in _arcs(machine, name):
            if destination in seen or destination not in machine["nodes"]:
                continue
            if guard is not None and not refused:
                guarded_name, identity, commands = guard
                same_input = _identity(machine, name) == identity if identity[0] else name == guarded_name
                present = [check.get("argv") for check in _checks(machine["nodes"][name], destination)]
                if same_input and all(command in present for command in commands):
                    continue
            seen.add(destination)
            queue.append((destination, [*route, (name, destination, refused)]))
    return []


def _route(machine: dict, route: list[tuple], start: str) -> str:
    if not route:
        return start
    steps = []
    for name, destination, refused in route:
        label = _label(machine, name, destination)
        steps.append((name if label == f"{name} -> {destination}" else label) + (" [refusal]" if refused else ""))
    return " -> ".join([*steps, route[-1][1]])


def _renamed_checks(checks: list[dict], mapping: dict) -> list[dict]:
    result = deepcopy(checks)
    for check in result:
        if "on_refuse" in check:
            check["on_refuse"] = mapping.get(check["on_refuse"], check["on_refuse"])
        argv = check.get("argv", [])
        if argv[:3] == ["task", "state", "rounds"]:
            for index, argument in enumerate(argv[:-1]):
                if argument in {"--node", "--entry-node"}:
                    argv[index + 1] = mapping.get(argv[index + 1], argv[index + 1])
    return result


def _ancestors(machine: dict, name: str) -> set[str]:
    ancestors = {name}
    pending = [name]
    while pending:
        target = pending.pop()
        for candidate in machine["nodes"]:
            if candidate not in ancestors and any(destination == target for destination, _ in _arcs(machine, candidate)):
                ancestors.add(candidate)
                pending.append(candidate)
    return ancestors


def _compare(old: dict, new: dict, *, defaults: bool = False) -> list[str]:
    messages: list[str] = []
    mapping = _matches(old, new)
    added_edges = {
        name: [dest for dest in new["nodes"][target].get("next", [])
               if dest not in {mapping.get(step, step) for step in old["nodes"][name].get("next", [])}]
        for name, target in mapping.items()
    }
    origin = "operation defaults" if defaults else "baseline"
    for name, node in old["nodes"].items():
        target = mapping.get(name)
        if target is None:
            checks = {destination: _checks(node, destination) for destination in node.get("next", [])
                      if _checks(node, destination)}
            others = [candidate for candidate in new["nodes"] if candidate not in mapping.values()]
            messages.append(f"{name}: removed or unmatched node; old checks {checks!r}; "
                            f"old visit limit {node.get('max_visits')!r}; new nodes {others!r}; "
                            f"old path {_route(old, _path(old, name), name)}; source {origin}.")
            continue
        current = new["nodes"][target]
        route = _route(new, _path(new, target), target)
        old_operation = old.get("operations", {}).get(name, {})
        new_operation = new.get("operations", {}).get(target, {})
        before_binding = old_operation.get("uses"), old_operation.get("input")
        after_binding = new_operation.get("uses"), new_operation.get("input")
        if not defaults and before_binding != after_binding:
            messages.append(f"{target}: operation input changed: {before_binding!r} -> {after_binding!r}; "
                            f"effects need review; path {route}; source {origin}.")
        if not defaults and node.get("max_visits") != current.get("max_visits"):
            messages.append(f"{target}: visit limit changed: {node.get('max_visits')!r} -> "
                            f"{current.get('max_visits')!r}; path {route}; source {origin}.")
        before_reminder, after_reminder = node.get("reminder", {}), current.get("reminder", {})
        if not defaults and before_reminder.get("leave") != after_reminder.get("leave"):
            messages.append(f"{target}: leave text changed: {before_reminder.get('leave')!r} -> "
                            f"{after_reminder.get('leave')!r}; text runs no command; path {route}; source {origin}.")
        old_results = old.get("operations", {}).get(name, {}).get("next", {})
        new_results = new.get("operations", {}).get(target, {}).get("next", {})
        if not defaults and isinstance(old_results, dict) and isinstance(new_results, dict):
            for result, destination in old_results.items():
                replacement = new_results.get(result)
                if mapping.get(destination, destination) != replacement:
                    messages.append(f"{target}.{result}: destination changed: {destination!r} -> {replacement!r}; "
                                    f"path {route}; source {origin}.")
        for destination in node.get("next", []):
            label = _label(old, name, destination)
            expected = _renamed_checks(_checks(node, destination), mapping)
            actual_destination = mapping.get(destination, destination)
            if isinstance(old_results, dict) and isinstance(new_results, dict):
                result = next((key for key, value in old_results.items() if value == destination), None)
                if result is not None:
                    actual_destination = new_results.get(result, actual_destination)
            actual = _checks(current, actual_destination)
            changed = expected != actual
            if defaults:
                changed = any(check not in actual for check in expected)
            if changed:
                messages.append(f"{label}: command checks changed: {expected!r} -> {actual!r}; "
                                f"path {target} -> {actual_destination}; source {origin}.")
            for check in actual:
                fallback = check.get("on_refuse")
                if fallback and check not in expected:
                    failure = f"{target} [refusal] -> " + _route(new, _path(new, fallback), fallback)
                    messages.append(f"{label}: refusal path {failure}; command {check.get('argv')!r}; source {origin}.")
            if not defaults and expected and any(added_edges.values()):
                commands = [check["argv"] for check in expected]
                guard = (target, _identity(old, name), commands)
                ancestors = _ancestors(old, name)
                for anchor, additions in added_edges.items():
                    if anchor not in ancestors:
                        continue
                    start = mapping[anchor]
                    for dest in additions:
                        present = _checks(new["nodes"][start], dest)
                        if start == target and all(check in present for check in expected):
                            continue
                        tail = _path(new, dest, guard)
                        if not tail and dest != "succeeded" and new.get("operations", {}).get(dest, {}).get("uses") != "deliver":
                            continue
                        route = _route(new, [(start, dest, False), *tail], start)
                        messages.append(f"{label}: new route may bypass {commands!r}: {route}; source {origin}.")
        if not defaults and node.get("next") != current.get("next"):
            expected_destinations = [mapping.get(destination, destination) for destination in node.get("next", [])]
            if expected_destinations != current.get("next", []):
                messages.append(f"{target}: destinations changed: {node.get('next')!r} -> "
                                f"{current.get('next')!r}; path {route}; source {origin}.")
    return messages


def notices(old: dict | None, new: dict) -> list[str]:
    """Return control changes and bypass paths. Never mutate or refuse a machine."""
    if old is not None:
        return _compare(old, new)
    messages = ["No comparison baseline is available. Unknown requirements remain unverified."]
    operations = new.get("operations", {})
    if operations:
        source = {"nodes": {name: deepcopy(operations.get(name, node)) for name, node in new["nodes"].items()}}
        default = expand(source)
        default["operations"] = operations
        messages.extend(_compare(default, new, defaults=True))
    return messages
