"""Classify investigation attempts and visible memory-ledger operations."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .shell_activity import Command, commands

OPERATIONS = {"read", "get", "search", "find", "fetch", "download", "query", "list", "extract"}
CONTROL_WORDS = {"coordination", "lifecycle", "statusline", "discovery", "ledger"}
AGENT_TOOLS = {"agent", "spawn_agent", "wait_agent", "list_agents", "send_message", "followup_task", "interrupt_agent"}
READERS = {"cat", "sed", "head", "tail", "awk", "jq", "nl", "less", "more", "bat", "strings", "xxd", "hexdump", "wc"}
OWN_OUTPUT = re.compile(r"/tool-results(?:/|\Z)|/tasks/[^/]+\.output\Z")
NATIVE_READERS = {"Read", "Grep", "grep", "Glob", "WebSearch", "WebFetch"}
MUTATORS = {"rm", "mv", "cp", "touch", "mkdir", "tee", "apply_patch", "pytest", "gradle", "gradlew", "npm", "pnpm", "make"}
GH_VALUES = {"-X", "--method", "-f", "-F", "--field", "--raw-field", "--input", "-H", "--header",
             "--hostname", "--cache", "-q", "--jq", "-t", "--template", "-p", "--preview"}
CURL_VALUES = {"-" + flag for flag in "AbcCdDeEFhHKmoPQrtTuUwxXyYz"} | {
    "--request", "--form", "--form-string", "--upload-file", "--data", "--data-ascii", "--data-binary",
    "--data-raw", "--data-urlencode", "--json", "--header", "--output", "--user", "--user-agent", "--cookie",
    "--cookie-jar", "--config", "--url", "--url-query", "--proxy", "--max-time", "--connect-timeout", "--retry"}


@dataclass(frozen=True)
class Activity:
    investigation: bool = False
    ledger: bool = False
    lookup: bool = False


def _words(name: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name).lower()))


def _ledger(argv: tuple[str | None, ...]) -> tuple[bool, bool]:
    args = list(argv)
    if not args or args[0] is None:
        return False, False
    executable = args.pop(0).rsplit("/", 1)[-1]
    if executable in {"uv", "python", "python3", "python3.12", "python3.13", "python3.14"}:
        if executable == "uv" and args and args[0] == "run":
            args.pop(0)
        while args and args[0] in {"-B", "-u", "--script", "--no-project", "--locked"}:
            args.pop(0)
        executable = (args.pop(0) or "").rsplit("/", 1)[-1] if args else ""
    if executable == "gear":
        index = 0
        while index < len(args) and args[index] and args[index].startswith("-"):
            option = args[index]
            index += 1 if "=" in option or option in {"--json", "--prose"} else 2
        args = args[index:]
        if args[:2] != ["memory-ledger", "ledger"]:
            return False, False
        args = args[2:]
    elif executable != "ledger.py":
        return False, False
    before_separator = args[:args.index("--")] if "--" in args else args
    if "--help" in before_separator or "-h" in before_separator:
        return True, False
    index = 0
    while index < len(args) and args[index] and args[index].startswith("-"):
        option = args[index]
        index += 1 if "=" in option or option in {"--json", "--prose"} else 2
    return True, index < len(args) and args[index] in {"resolve", "show"}


def _operands(args: list[str | None], takes_value: set[str]) -> list[str | None]:
    result = []
    index = 0
    while index < len(args):
        argument = args[index]
        if argument == "--":
            result.extend(args[index + 1:])
            break
        if argument is not None and argument.startswith("-") and argument != "-":
            index += 2 if argument in takes_value else 1
        else:
            result.append(argument)
            index += 1
    return result


def _option_values(args: list[str | None], options: set[str], takes_value: set[str]) -> list[str | None]:
    values = []
    index = 0
    while index < len(args):
        argument = args[index]
        if argument == "--":
            break
        if argument is not None and argument.startswith("--"):
            option, separator, value = argument.partition("=")
            if option in takes_value and not separator:
                index += 1
                value = args[index] if index < len(args) else None
            if option in options:
                values.append(value if option in takes_value else None)
        elif argument is not None and argument.startswith("-"):
            for offset, flag in enumerate(argument[1:], 1):
                option = "-" + flag
                value = None
                if option in takes_value:
                    if offset < len(argument) - 1:
                        value = argument[offset + 1:]
                    else:
                        index += 1
                        value = args[index] if index < len(args) else None
                if option in options:
                    values.append(value)
                if option in takes_value:
                    break
        index += 1
    return values


def _gh_read(args: list[str | None]) -> bool:
    if not args:
        return False
    if args[0] == "search":
        return True
    if args[0] != "api":
        return len(args) > 1 and args[1] in {"view", "list", "diff", "search"}
    methods = _option_values(args, {"-X", "--method"}, GH_VALUES)
    fields = _option_values(args, {"-f", "-F", "--field", "--raw-field"}, GH_VALUES)
    inputs = _option_values(args, {"--input"}, GH_VALUES)
    operands = _operands(args[1:], GH_VALUES)
    if operands and operands[0] == "graphql":
        method = methods[-1] if methods else "POST"
        queries = [field[6:] for field in fields if field is not None and field.startswith("query=")]
        return (method in {"GET", "HEAD", "POST"} and bool(queries)
                and re.match(r"\s*(?:query\b|\{)", queries[-1]) is not None)
    method = methods[-1] if methods else ("POST" if fields or inputs else "GET")
    return method in {"GET", "HEAD"}


def _curl_read(args: list[str | None]) -> bool:
    methods = _option_values(args, {"-X", "--request"}, CURL_VALUES)
    if methods:
        return methods[-1] in {"GET", "HEAD"}
    uploads = _option_values(args, {"-F", "--form", "--form-string", "-T", "--upload-file"}, CURL_VALUES)
    if uploads:
        return False
    data = _option_values(args, {"-d", "--data", "--data-ascii", "--data-binary", "--data-raw", "--data-urlencode", "--json"}, CURL_VALUES)
    return not data or bool(_option_values(args, {"-G", "--get"}, CURL_VALUES))


def _recursive_grep(args: list[str | None]) -> bool:
    index = 0
    while index < len(args):
        argument = args[index]
        if argument == "--":
            break
        if argument in {"--recursive", "--dereference-recursive"}:
            return True
        if argument in {"--regexp", "--file", "--after-context", "--before-context", "--context", "--max-count"}:
            index += 1
        elif argument is not None and argument.startswith("-") and not argument.startswith("--"):
            for offset, flag in enumerate(argument[1:], 1):
                if flag in "rR":
                    return True
                if flag in "efABCDdm":
                    index += offset == len(argument) - 1
                    break
        index += 1
    return False


def _own_output(path: object) -> bool:
    return isinstance(path, str) and OWN_OUTPUT.search(path) is not None


def _shell_read(command: Command, saved_control: set[str], skipped: list[str]) -> bool:
    """Whether `command` reads; `skipped` collects own-output paths that were not counted as reads."""
    if not command.words or command.words[0] is None:
        return False
    name = command.words[0].rsplit("/", 1)[-1]
    args = list(command.words[1:])
    known = [arg for arg in args if arg is not None]
    if name in READERS or name in {"rg", "grep", "egrep", "fgrep"}:
        if name == "rg" and "--files" in known:
            return True
        if name == "sed" and any(arg.startswith(("-i", "--in-place")) for arg in known):
            return False
        takes_value = {"-n", "--lines", "-c", "--bytes"} if name in {"head", "tail"} else set()
        if name == "sed":
            takes_value = {"-e", "--expression", "-f", "--file"}
        if name in {"rg", "grep", "egrep", "fgrep"}:
            takes_value = {"-e", "-f", "-g", "--glob", "-t", "--type", "-A", "-B", "-C", "--max-count"}
        operands = _operands(args, takes_value)
        if name in {"sed", "awk", "jq", "rg", "grep", "egrep", "fgrep"}:
            has_expression = name in {"sed", "rg", "grep", "egrep", "fgrep"} and any(arg in {"-e", "-f", "--expression", "--file"} for arg in known)
            if not has_expression:
                operands = operands[1:]
        paths = [*operands, *command.inputs]
        if name == "rg" and not paths and not command.stdin_data:
            return True
        if name in {"grep", "egrep", "fgrep"} and not paths and not command.stdin_data and _recursive_grep(args):
            return True
        remaining = [path for path in paths if path != "-" and path not in saved_control]
        foreign = [path for path in remaining if not _own_output(path)]
        if not foreign:
            skipped.extend(remaining)
        return bool(foreign)
    if name == "find":
        return not any(arg in {"-delete", "-exec", "-execdir"} for arg in known)
    if name == "git":
        while args and args[0] and args[0].startswith("-"):
            args = args[2:] if args[0] in {"-C", "-c", "--git-dir", "--work-tree"} else args[1:]
        return bool(args and args[0] in {"show", "log", "blame", "grep", "diff"}
                    and not any(arg in {"--stat", "--check", "--quiet", "--exit-code"} for arg in args))
    if name == "gh":
        return _gh_read(args)
    if name == "curl":
        return _curl_read(args)
    if name == "wget":
        return not any(arg in {"POST", "PUT", "PATCH", "DELETE", "--data", "--data-raw", "--json", "-d", "-F", "--form", "--upload-file", "-T", "--post-data", "--post-file"}
                       or arg.startswith(("--data=", "--post-data=", "--upload-file=")) for arg in known)
    if name in {"psql", "mysql", "sqlite3"}:
        return any(re.match(r"\s*(?:SELECT|WITH|EXPLAIN|SHOW)\b", arg, re.IGNORECASE) for arg in known)
    if name == "aws":
        return any(re.match(r"^(?:get|list|describe|head)-", arg) for arg in known)
    if name not in MUTATORS and name != "gear":
        helper = name
        if name.startswith("python") or name in {"uv", "bash", "sh"}:
            helper = next((arg.rsplit("/", 1)[-1] for arg in known if not arg.startswith("-")), "")
        return bool(_words(helper) & OPERATIONS) and not (_words(helper) & {"test", "tests", "write", "edit"})
    return False


def classify(tool_name: str, tool_input: dict) -> Activity:
    native = tool_name.rsplit("__", 1)[-1].rsplit(".", 1)[-1]
    if native == "bootgear_gear":
        argv = tool_input.get("argv")
        if isinstance(argv, list) and all(isinstance(word, str) for word in argv):
            ledger, lookup = _ledger(("gear", *argv))
            return Activity(ledger=ledger, lookup=lookup)
        return Activity()
    if native.lower() in {"bash", "exec_command"}:
        source = tool_input.get("command") if native.lower() == "bash" else tool_input.get("cmd")
        if not isinstance(source, str):
            return Activity()
        parsed = commands(source)
        ledger = [_ledger(command.words) for command in parsed]
        if any(is_ledger for is_ledger, _ in ledger):
            return Activity(ledger=True, lookup=any(lookup for _, lookup in ledger))
        saved_control = set()
        skipped: list[str] = []
        investigation = False
        blocked_description = False
        for command in parsed:
            name = (command.words[0] or "").rsplit("/", 1)[-1] if command.words else ""
            control = name == "gear" or name in MUTATORS or name in {"echo", "printf", "jq", "sed", "gh", "curl", "wget"}
            if name == "gear":
                saved_control.update(command.outputs)
            investigation |= _shell_read(command, saved_control, skipped)
            blocked_description |= control
        description = tool_input.get("description", "")
        if not investigation and not blocked_description and not skipped and isinstance(description, str):
            investigation = bool(_words(description) & {"read", "search", "fetch", "query"})
        return Activity(investigation=investigation)
    words = _words(tool_name)
    if (words & CONTROL_WORDS or native == "ToolSearch"
            or not tool_name.startswith("mcp__") and native.lower() in AGENT_TOOLS
            or {"tool", "tools"} & words and {"search", "list", "get", "discover"} & words):
        return Activity(ledger="ledger" in words)
    if not tool_name.startswith("mcp__") and any(_own_output(tool_input.get(key)) for key in ("file_path", "path")):
        return Activity()
    return Activity(investigation=native in NATIVE_READERS or bool(words & OPERATIONS))
