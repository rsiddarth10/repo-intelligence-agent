"""Parse source files with tree-sitter and extract the symbols they define."""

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
}  # fmt: skip
CLASS_NODES = {
    "class_definition": "class", "class_declaration": "class",
    "abstract_class_declaration": "class", "record_declaration": "class",
    "interface_declaration": "interface", "annotation_type_declaration": "interface",
    "enum_declaration": "enum", "type_alias_declaration": "type", "type_spec": "type",
    "type_alias": "type",
}  # fmt: skip
FUNCTION_VALUES = {"arrow_function", "function_expression", "generator_function"}
# Nodes that wrap a definition and belong to it: decorators, `export`, `const x = ...`.
WRAPPERS = {
    "decorated_definition", "export_statement", "lexical_declaration", "variable_declaration",
    "type_declaration",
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
        if value is not None and value.type in FUNCTION_VALUES:
            name = name or node_text(node.child_by_field_name("property"))
            return (name, "function") if name else None
    return None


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


def _first_line(outer: Node) -> int:
    """First row (0-based), including the comment block directly above."""
    row = outer.start_point.row
    sibling = outer.prev_sibling
    while (
        sibling is not None
        and "comment" in sibling.type
        and _last_row(sibling) == row - 1
        and (
            sibling.prev_sibling is None
            or _last_row(sibling.prev_sibling) < sibling.start_point.row
        )
    ):
        row = sibling.start_point.row
        sibling = sibling.prev_sibling
    return row


def _last_row(node: Node) -> int:
    end = node.end_point
    return end.row - 1 if end.column == 0 and end.row > node.start_point.row else end.row


def _signature(node: Node) -> str:
    body = node.child_by_field_name("body")
    source = node.text or b""
    if body is not None:
        source = source[: body.start_byte - node.start_byte]
    return " ".join(source.decode("utf-8", "replace").split())[:200].rstrip(" {:=")


def iter_definitions(root: Node) -> Iterator[tuple[Node, Symbol]]:
    """Every definition in source order, outer ones before the ones they contain."""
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
                    start=_first_line(outer) + 1,
                    end=_last_row(outer) + 1,
                    signature=_signature(node),
                ),
            )
            scope, in_class = qualname, kind not in {"function", "method"}
        stack.extend((child, scope, in_class) for child in reversed(node.named_children))


def symbols_in(root: Node) -> list[Symbol]:
    return [symbol for _, symbol in iter_definitions(root)]
