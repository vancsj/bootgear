"""Read visible Bash commands without executing text or opening script paths."""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from itertools import pairwise

import tree_sitter_bash
from tree_sitter import Language, Node, Parser

LANGUAGE = Language(tree_sitter_bash.language())
MAX_DEPTH = 16


@dataclass(frozen=True)
class Command:
    words: tuple[str | None, ...]
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    stdin_data: bool = False


def _text(node: Node) -> str:
    return (node.text or b"").decode("utf-8", errors="replace")


def _piped(node: Node) -> bool:
    while node.parent is not None and node.parent.type in {"redirected_statement", "negated_command"}:
        node = node.parent
    parent = node.parent
    return parent is not None and parent.type == "pipeline" and parent.named_children[0] != node


def _nodes(node: Node):
    yield node
    for child in node.named_children:
        yield from _nodes(child)


def _parse(source: str) -> Node:
    data = source.encode()
    parser = Parser(LANGUAGE)
    root = parser.parse(data).root_node
    inserts = set()
    for command in _nodes(root):
        if command.type != "command":
            continue
        words = [child for index, child in enumerate(command.children)
                 if command.field_name_for_child(index) in {"name", "argument"}]
        for left, right in pairwise(words):
            gap = data[left.end_byte:right.start_byte]
            if b"\n" in gap and b"\\\n" not in gap:
                inserts.add(left.end_byte)
    for position in sorted(inserts, reverse=True):
        data = data[:position] + b";" + data[position:]
    return parser.parse(data).root_node if inserts else root


def _literal(node: Node, variables: dict[str, str | None], positional: tuple[str | None, ...]) -> str | None:
    kind = node.type
    text = _text(node)
    if kind in {"command_name", "concatenation", "string"}:
        parts = [_literal(child, variables, positional) for child in node.named_children]
        return "".join(parts) if all(part is not None for part in parts) else None
    if kind in {"simple_expansion", "expansion"}:
        match = re.fullmatch(r"\$(?:\{([A-Za-z_][A-Za-z_0-9]*|[0-9]+)\}|([A-Za-z_][A-Za-z_0-9]*|[0-9]+))", text)
        if not match:
            return None
        name = match[1] or match[2]
        if name.isdigit():
            index = int(name) - 1
            return positional[index] if 0 <= index < len(positional) else None
        return variables.get(name)
    if kind == "string_content":
        return re.sub(r'\\([\\$`"\n])', lambda match: "" if match[1] == "\n" else match[1], text)
    if kind == "raw_string":
        return text[1:-1]
    if kind in {"word", "number"}:
        try:
            parts = shlex.split(text)
            return parts[0] if len(parts) == 1 else None
        except ValueError:
            return None
    return None


class _Walker:
    def __init__(self):
        self.commands: list[Command] = []
        self.functions: dict[str, Node] = {}

    def assignment(self, node, variables, positional):
        name = node.child_by_field_name("name")
        value = node.child_by_field_name("value")
        if name is not None:
            variables[_text(name)] = (_literal(value, variables, positional)
                                     if value is not None and "+=" not in _text(node) else None)

    def substitutions(self, node, variables, exported, positional, depth):
        for child in node.named_children:
            if child.type in {"command_substitution", "process_substitution"}:
                self.walk(child, dict(variables), set(exported), positional, depth + 1)
            elif child.type not in {"raw_string", "heredoc_body", "function_definition"}:
                self.substitutions(child, variables, exported, positional, depth)
            elif child.type == "heredoc_body":
                for nested in child.named_children:
                    if nested.type == "command_substitution":
                        self.walk(nested, dict(variables), set(exported), positional, depth + 1)

    def command(self, node, redirects, variables, exported, positional, depth):
        self.substitutions(node, variables, exported, positional, depth)
        parts = [child for index, child in enumerate(node.children)
                 if node.field_name_for_child(index) in {"name", "argument"}]
        redirects = [*redirects, *[child for child in node.named_children if child.type.endswith("redirect")]]
        for redirect in redirects:
            parts.extend(redirect.children_by_field_name("destination")[1:])
        parts.sort(key=lambda child: child.start_byte)
        words: list[str | None] = []
        for part in parts:
            if _text(part) in {'"$@"', "$@", '"${@}"'}:
                words.extend(positional or (None,))
            else:
                words.append(_literal(part, variables, positional))
        if not words:
            return
        inputs, outputs = [], []
        stdin_data = _piped(node) or any(redirect.type in {"heredoc_redirect", "herestring_redirect"} for redirect in redirects)
        for redirect in redirects:
            self.substitutions(redirect, variables, exported, positional, depth)
            destinations = redirect.children_by_field_name("destination")
            if destinations:
                value = _literal(destinations[0], variables, positional)
                if value is not None:
                    (inputs if re.match(r"(?:\d+)?<", _text(redirect)) else outputs).append(value)
        child_variables = {name: variables.get(name) for name in exported}
        for child in node.named_children:
            if child.type == "variable_assignment":
                self.assignment(child, child_variables, positional)
        while words and words[0] in {"command", "builtin", "nohup"}:
            words.pop(0)
        if words and words[0] == "env":
            words.pop(0)
            while words and words[0] and ("=" in words[0] or words[0].startswith("-")):
                value = words.pop(0)
                if value and "=" in value:
                    name, binding = value.split("=", 1)
                    child_variables[name] = binding
        name = (words[0] or "").rsplit("/", 1)[-1] if words else ""
        if name in self.functions and depth < MAX_DEPTH:
            self.walk(self.functions[name], dict(variables), set(exported), tuple(words[1:]), depth + 1)
        elif name in {"bash", "sh", "zsh"}:
            command_index = next((index for index, word in enumerate(words[1:], 1)
                                  if word and word.startswith("-") and "c" in word[1:]), None)
            if command_index is not None and command_index + 1 < len(words):
                script = words[command_index + 1]
                if script is not None and depth < MAX_DEPTH:
                    self.walk(_parse(script), child_variables, set(child_variables),
                              tuple(words[command_index + 3:]), depth + 1)
            else:
                self.commands.append(Command(tuple(words), tuple(inputs), tuple(outputs), stdin_data))
        else:
            self.commands.append(Command(tuple(words), tuple(inputs), tuple(outputs), stdin_data))

    def walk(self, node, variables, exported, positional=(), depth=0):
        if depth > MAX_DEPTH or len(self.commands) >= 2048:
            return
        kind = node.type
        if kind == "function_definition":
            name, body = node.child_by_field_name("name"), node.child_by_field_name("body")
            if name is not None and body is not None:
                self.functions[_text(name)] = body
        elif kind == "variable_assignment":
            self.substitutions(node, variables, exported, positional, depth)
            self.assignment(node, variables, positional)
        elif kind == "declaration_command":
            self.substitutions(node, variables, exported, positional, depth)
            for child in node.named_children:
                if child.type == "variable_assignment":
                    self.assignment(child, variables, positional)
                    name = child.child_by_field_name("name")
                    if name is not None and _text(node).startswith("export "):
                        exported.add(_text(name))
                elif _text(node).startswith("export "):
                    exported.add(_text(child))
        elif kind == "redirected_statement":
            body = node.child_by_field_name("body")
            redirects = node.children_by_field_name("redirect")
            if body is not None and body.type == "command":
                self.command(body, redirects, variables, exported, positional, depth)
            elif body is not None:
                self.walk(body, variables, exported, positional, depth + 1)
        elif kind == "command":
            self.command(node, [], variables, exported, positional, depth)
        elif kind not in {"raw_string", "string", "heredoc_body", "comment"}:
            scoped = kind in {"subshell", "if_statement", "case_statement", "while_statement", "for_statement"}
            local = dict(variables) if scoped else variables
            local_exports = set(exported) if scoped else exported
            for child in node.named_children:
                self.walk(child, local, local_exports, positional, depth + 1)


def commands(source: str) -> list[Command]:
    if len(source) > 262144:
        return []
    walker = _Walker()
    walker.walk(_parse(source), {}, set())
    return walker.commands
