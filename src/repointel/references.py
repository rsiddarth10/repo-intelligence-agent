"""Extract imports and uses of names from a syntax tree."""

from dataclasses import dataclass

from tree_sitter import Node

from repointel.parsing import Symbol, node_text


@dataclass(frozen=True)
class Import:
    """One imported module as written. `names` are the things taken from it."""

    line: int
    module: str
    names: tuple[str, ...] = ()


@dataclass(frozen=True)
class Use:
    """A name used somewhere other than its definition. `scope` is the enclosing symbol."""

    line: int
    name: str
    is_call: bool
    scope: str


IDENTIFIERS = {
    "identifier", "type_identifier", "property_identifier", "field_identifier",
    "shorthand_property_identifier",
}  # fmt: skip
CALLS = {"call", "call_expression", "new_expression", "method_invocation",
         "object_creation_expression"}  # fmt: skip
IMPORTS = {
    "import_statement", "import_from_statement", "future_import_statement", "import_declaration",
    "package_clause", "package_declaration",
}  # fmt: skip

# Where each kind of node holds the variables it introduces.
BINDINGS = {
    "default_parameter": "name", "typed_default_parameter": "name", "formal_parameter": "name",
    "parameter_declaration": "name", "variable_declarator": "name", "var_spec": "name",
    "required_parameter": "pattern", "optional_parameter": "pattern", "assignment": "left",
    "for_statement": "left", "for_in_clause": "left", "for_in_statement": "left",
    "short_var_declaration": "left", "range_clause": "left", "arrow_function": "parameter",
    "as_pattern": "alias", "named_expression": "name",
}  # fmt: skip
PARAMETER_LISTS = {"parameters", "formal_parameters", "lambda_parameters"}
PATTERNS = {
    "pattern_list", "tuple_pattern", "list_pattern", "list_splat_pattern", "expression_list",
    "dictionary_splat_pattern", "object_pattern", "array_pattern", "rest_pattern",
    "assignment_pattern", "as_pattern_target",
}  # fmt: skip
# Names that label a value instead of referring to something: `f(total=1)`, `{total: 1}`.
MEMBERS = {"attribute", "method_invocation"}
LABELS = {"keyword_argument": "name", "pair": "key"}


def _line(node: Node) -> int:
    return node.start_point.row + 1


def _string(node: Node | None) -> str:
    return node_text(node).strip("\"'`")


def _python_import(node: Node) -> list[Import]:
    if node.type == "import_from_statement":
        module_node = node.child_by_field_name("module_name")
        names = []
        for item in node.children_by_field_name("name"):
            target = item.child_by_field_name("name") if item.type == "aliased_import" else item
            names.append(node_text(target))
        return [Import(_line(node), node_text(module_node), tuple(names))]
    if node.type == "import_statement":
        found = []
        for item in node.children_by_field_name("name"):
            target = item.child_by_field_name("name") if item.type == "aliased_import" else item
            found.append(Import(_line(node), node_text(target)))
        return found
    return []


def _java_import(node: Node) -> list[Import]:
    path = next((c for c in node.named_children if "identifier" in c.type), None)
    if path is None:
        return []
    wildcard = any(c.type == "asterisk" for c in node.named_children)
    static = any(c.type == "static" for c in node.children)
    module = node_text(path)
    if static and not wildcard:
        module = module.rpartition(".")[0]  # drop the member, keep the class
    return [Import(_line(node), module, ("*",) if wildcard and not static else ())]


def _descendants(node: Node, kind: str) -> list[Node]:
    found, stack = [], [node]
    while stack:
        current = stack.pop()
        if current.type == kind:
            found.append(current)
        stack.extend(reversed(current.named_children))
    return found


def _imports_at(language: str, node: Node) -> list[Import]:
    if language == "python":
        return _python_import(node) if node.type in IMPORTS else []
    if language == "java":
        return _java_import(node) if node.type == "import_declaration" else []
    if language == "go":
        if node.type != "import_declaration":
            return []
        return [
            Import(_line(spec), _string(spec.child_by_field_name("path")))
            for spec in _descendants(node, "import_spec")
        ]
    if node.type in {"import_statement", "export_statement"}:
        source = node.child_by_field_name("source")
        return [Import(_line(node), _string(source))] if source else []
    if node.type == "call_expression":
        callee = node_text(node.child_by_field_name("function"))
        arguments = node.child_by_field_name("arguments")
        if callee in {"require", "import"} and arguments and arguments.named_child_count == 1:
            argument = arguments.named_children[0]
            if argument.type == "string":
                return [Import(_line(node), _string(argument))]
    return []


def _callee_name(call: Node) -> Node | None:
    """The identifier naming what is called: `total` in `cart.total()`."""
    target = (
        call.child_by_field_name("function")
        or call.child_by_field_name("constructor")
        or call.child_by_field_name("name")
        or call.child_by_field_name("type")
    )
    while target is not None and target.type not in IDENTIFIERS:
        target = (
            target.child_by_field_name("attribute")
            or target.child_by_field_name("property")
            or target.child_by_field_name("field")
            or target.child_by_field_name("function")
            or next((c for c in target.named_children if c.type in IDENTIFIERS), None)
        )
    return target


def _alias(node: Node) -> tuple[str, str] | None:
    """(local name, original name) for `import total as t` in any of its forms."""
    if node.type in {"aliased_import", "import_specifier"}:
        local, original = node.child_by_field_name("alias"), node.child_by_field_name("name")
        if local and original:
            return node_text(local), node_text(original).rpartition(".")[2]
    return None


def _plain_names(node: Node | None) -> list[Node]:
    """The variables bound by a target such as `a` or `a, (b, c)`, but not `a.b` or `a[0]`."""
    if node is None:
        return []
    if node.type in {"identifier", "shorthand_property_identifier_pattern"}:
        return [node]
    if node.type in PATTERNS:
        return [name for child in node.named_children for name in _plain_names(child)]
    return []


def _bound_names(node: Node) -> list[Node]:
    """Variables and parameters a node introduces."""
    if node.type in PARAMETER_LISTS:
        return [name for child in node.named_children for name in _plain_names(child)]
    if field := BINDINGS.get(node.type):
        return [n for target in node.children_by_field_name(field) for n in _plain_names(target)]
    if node.type == "typed_parameter":
        return _plain_names(node.named_children[0])
    return []


def extract(
    language: str, root: Node, definitions: list[tuple[Node, Symbol]]
) -> tuple[list[Import], list[Use]]:
    scopes: dict[int, str] = {}
    not_uses: set[int] = set()  # names being defined, and keys and labels
    for node, symbol in definitions:
        scopes[node.id] = symbol.qualname
        assigned = node.child_by_field_name("left")
        name = (
            node.child_by_field_name("name")
            or node.child_by_field_name("property")
            or node.child_by_field_name("key")
            or (assigned.child_by_field_name("property") or assigned if assigned else None)
        )
        if name is not None:
            not_uses.add(name.id)
    imports: list[Import] = []
    aliases: dict[str, str] = {}
    local: dict[str, set[str]] = {}  # variables of each function
    found: list[tuple[Node, str]] = []
    members: set[int] = set()  # `total` in `cart.total`
    called: set[int] = set()
    stack = [(root, "", False)]
    while stack:
        node, scope, in_import = stack.pop()
        scope = scopes.get(node.id, scope)
        imports.extend(_imports_at(language, node))
        in_import = in_import or node.type in IMPORTS
        if in_import:  # names in an import are not uses
            if alias := _alias(node):
                aliases[alias[0]] = alias[1]
        else:
            if scope and node.id not in scopes:
                bound = _bound_names(node)
                local.setdefault(scope, set()).update(node_text(name) for name in bound)
            for member_field in ("attribute", "name") if node.type in MEMBERS else ():
                if member := node.child_by_field_name(member_field):
                    members.add(member.id)
            if label := node.child_by_field_name(LABELS.get(node.type, "")):
                not_uses.add(label.id)
            if node.type in CALLS and (callee := _callee_name(node)) is not None:
                called.add(callee.id)
            elif node.type in IDENTIFIERS and node.id not in not_uses:
                found.append((node, scope))
        stack.extend((child, scope, in_import) for child in reversed(node.named_children))

    uses: dict[tuple[int, str, str], bool] = {}
    for node, scope in found:
        name_text = node_text(node)
        if node.type == "identifier" and node.id not in members:
            enclosing = scope.split(".")
            chain = (".".join(enclosing[:n]) for n in range(1, len(enclosing) + 1))
            if any(name_text in local.get(outer, ()) for outer in chain):
                continue  # a variable that happens to share the name
            name_text = aliases.get(name_text, name_text)
        key = (_line(node), name_text, scope)
        uses[key] = uses.get(key, False) or node.id in called
    return imports, [Use(line, name, call, scope) for (line, name, scope), call in uses.items()]
