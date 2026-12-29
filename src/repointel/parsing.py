"""Parse source files with tree-sitter and extract the symbols they define."""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import PurePosixPath

import tree_sitter_go
import tree_sitter_java
import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

LANGUAGE_BY_SUFFIX = {
    ".py": "python", ".pyi": "python",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".mts": "typescript", ".cts": "typescript", ".tsx": "tsx",
    ".go": "go", ".java": "java",
}  # fmt: skip

_GRAMMARS: dict[str, Callable[[], object]] = {
    "python": tree_sitter_python.language,
    "javascript": tree_sitter_javascript.language,
    "typescript": tree_sitter_typescript.language_typescript,
    "tsx": tree_sitter_typescript.language_tsx,
    "go": tree_sitter_go.language,
    "java": tree_sitter_java.language,
}

FUNCTION_NODES = {
    "function_definition", "function_declaration", "generator_function_declaration",
    "method_definition", "method_declaration", "constructor_declaration",
    "compact_constructor_declaration",
    # Declared without a body, as in interfaces.
    "method_elem", "method_signature", "abstract_method_signature", "function_signature",
}  # fmt: skip
CLASS_NODES = {
    "class_definition": "class", "class_declaration": "class",
    "abstract_class_declaration": "class", "record_declaration": "class",
    "interface_declaration": "interface", "annotation_type_declaration": "interface",
    "enum_declaration": "enum", "type_alias_declaration": "type", "type_spec": "type",
    "type_alias": "type",
}  # fmt: skip
# Expressions that define something once they are given a name.
VALUE_KINDS = {
    "arrow_function": "function", "function_expression": "function",
    "generator_function": "function", "class": "class",
}  # fmt: skip
ASSIGNMENTS = {
    "variable_declarator", "public_field_definition", "field_definition", "assignment_expression",
}  # fmt: skip
_NAME_PATH = re.compile(r"#?[\w$]+(\.[\w$]+)*")
# Nodes that wrap a definition and belong to it: decorators, `export`, `const x = ...`.
WRAPPERS = {
    "decorated_definition", "export_statement", "lexical_declaration", "variable_declaration",
    "type_declaration", "expression_statement",
}  # fmt: skip


@dataclass(frozen=True)
class Symbol:
    """A named definition. Lines are 1-based and inclusive."""

    name: str
    qualname: str
    kind: str
    start: int
    end: int
    signature: str


def language_of(path: str) -> str | None:
    return LANGUAGE_BY_SUFFIX.get(PurePosixPath(path).suffix.lower())


@cache
def _language(name: str) -> Language:
    return Language(_GRAMMARS[name]())


def parse(language: str, source: bytes) -> Node:
    return Parser(_language(language)).parse(source).root_node


def node_text(node: Node | None) -> str:
    return (node.text or b"").decode("utf-8", "replace") if node else ""


def _definition(node: Node) -> tuple[str, str] | None:
    """(name, kind) if the node defines a symbol."""
    name = node_text(node.child_by_field_name("name"))
    if node.type in FUNCTION_NODES:
        return (name, "function") if name else None
    if node.type in CLASS_NODES:
        if node.type == "type_alias" and not name:
            name = node_text(node.child_by_field_name("left"))
        return (name, CLASS_NODES[node.type]) if name else None
    if node.type in {"variable_declarator", "public_field_definition", "field_definition"}:
        value = node.child_by_field_name("value")
        name = name or node_text(node.child_by_field_name("property"))
        return _named_value(name, value)
    if node.type == "assignment_expression":
        value = node.child_by_field_name("right")
        own = node_text(value.child_by_field_name("name")) if value else ""
        target = _assigned_name(node_text(node.child_by_field_name("left")))
        return _named_value(own if own and target == "module.exports" else target, value)
    if node.type in VALUE_KINDS and node.parent is not None:
        # A class or function expression that isn't assigned to anything.
        if node.parent.type == "export_statement":
            return name or "default", VALUE_KINDS[node.type]
        if node.type == "class" and name and node.parent.type not in ASSIGNMENTS:
            return name, "class"
    return None


def _named_value(name: str, value: Node | None) -> tuple[str, str] | None:
    if value is None or not _NAME_PATH.fullmatch(name):
        return None
    kind = VALUE_KINDS.get(value.type)
    return (name, kind) if kind else None


def _assigned_name(target: str) -> str:
    """`bar` for `exports.bar`, and `Foo.bar` for `Foo.prototype.bar`."""
    target = target.replace(".prototype.", ".")
    for prefix in ("module.exports.", "exports."):
        target = target.removeprefix(prefix)
    return target


def _go_receiver(node: Node) -> str:
    """`Cart` for `func (c *Cart) Total()`."""
    receiver = node.child_by_field_name("receiver")
    stack = [receiver] if receiver else []
    while stack:
        current = stack.pop()
        if current.type == "type_identifier":
            return node_text(current)
        stack.extend(reversed(current.named_children))
    return ""


def _outer(node: Node) -> Node:
    """Widen a definition to the wrapper that only exists for it."""
    while node.parent is not None and node.parent.type in WRAPPERS:
        parent = node.parent
        definitions = [c for c in parent.named_children if c.type in {node.type}]
        if len(definitions) != 1:
            break
        node = parent
    return node


def _leading_blocks(root: Node, source: bytes) -> dict[tuple[int, int], int]:
    """Comments and decorators that start their line: (last row, column) -> first row."""
    lines = source.split(b"\n")
    blocks = {}
    stack = [root]
    while stack:
        node = stack.pop()
        if "comment" in node.type or node.type == "decorator":
            start = node.start_point
            if not lines[start.row][: start.column].strip():
                blocks[_last_row(node), start.column] = start.row
        stack.extend(node.named_children)
    return blocks


def _first_row(outer: Node, blocks: dict[tuple[int, int], int]) -> int:
    """First row, including the comments and decorators directly above at the same indent."""
    row, column = outer.start_point.row, outer.start_point.column
    while (above := blocks.get((row - 1, column))) is not None:
        row = above
    return row


def _last_row(node: Node) -> int:
    end = node.end_point
    return end.row - 1 if end.column == 0 and end.row > node.start_point.row else end.row


def _signature(node: Node, source: bytes) -> str:
    body = node.child_by_field_name("body") or next(
        (b for c in node.named_children if (b := c.child_by_field_name("body"))), None
    )
    end = body.start_byte if body else node.end_byte
    for child in node.named_children:
        if "comment" in child.type:
            end = min(end, child.start_byte)
    text = source[node.start_byte : min(end, node.start_byte + 1000)].decode("utf-8", "replace")
    return " ".join(text.split())[:200].rstrip(" {:=")


def iter_definitions(root: Node, source: bytes) -> Iterator[tuple[Node, Symbol]]:
    """Every definition in source order, outer ones before the ones they contain."""
    blocks = _leading_blocks(root, source)
    # An explicit stack, because generated code can nest deeper than Python's recursion limit.
    stack: list[tuple[Node, str, bool]] = [(root, "", False)]
    while stack:
        node, scope, in_class = stack.pop()
        found = _definition(node)
        if found:
            name, kind = found
            owner = scope
            if node.type == "method_declaration" and node.child_by_field_name("receiver"):
                owner, in_class = _go_receiver(node), True
            if "." in name:  # assigned to a member, as in `Cart.prototype.total = ...`
                prefix, _, name = name.rpartition(".")
                owner = f"{owner}.{prefix}" if owner else prefix
                in_class = name != "exports"
            if kind == "function" and in_class:
                kind = "method"
            qualname = f"{owner}.{name}" if owner else name
            outer = _outer(node)
            yield (
                node,
                Symbol(
                    name=name,
                    qualname=qualname,
                    kind=kind,
                    start=_first_row(outer, blocks) + 1,
                    end=_last_row(outer) + 1,
                    signature=_signature(node, source),
                ),
            )
            scope, in_class = qualname, kind not in {"function", "method"}
        stack.extend((child, scope, in_class) for child in reversed(node.named_children))


def symbols_in(root: Node, source: bytes) -> list[Symbol]:
    return [symbol for _, symbol in iter_definitions(root, source)]
