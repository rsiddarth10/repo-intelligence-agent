"""Extract imports and uses of names from a syntax tree."""

from dataclasses import dataclass, replace

from tree_sitter import Node

from repointel.parsing import Symbol, node_text


@dataclass(frozen=True)
class Import:
    """One imported module as written. `names` are the things taken from it.

    `default` is the name the file gives to a JavaScript module's default export.
    """

    line: int
    module: str
    names: tuple[str, ...] = ()
    default: str = ""


@dataclass(frozen=True)
class Use:
    """A name used somewhere other than its definition. `scope` is the enclosing symbol."""

    line: int
    name: str
    is_call: bool
    scope: str
    access: str  # BARE, MEMBER or OWN


BARE = "bare"  # total
MEMBER = "member"  # cart.total
OWN = "own"  # self.total, this.total, or a method called without an object in Java

IDENTIFIERS = {
    "identifier", "type_identifier", "property_identifier", "field_identifier",
    "shorthand_property_identifier", "private_property_identifier",
}  # fmt: skip
CALLS = {"call", "call_expression", "new_expression", "method_invocation",
         "object_creation_expression", "type_conversion_expression"}  # fmt: skip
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
    "as_pattern": "alias", "named_expression": "name", "enhanced_for_statement": "name",
    "lambda_expression": "parameters", "catch_clause": "parameter",
    "catch_formal_parameter": "name", "resource": "name", "instanceof_expression": "name",
    "type_switch_statement": "alias",
}  # fmt: skip
PARAMETER_LISTS = {"parameters", "formal_parameters", "lambda_parameters"}
PATTERNS = {
    "pattern_list", "tuple_pattern", "list_pattern", "list_splat_pattern", "expression_list",
    "dictionary_splat_pattern", "object_pattern", "array_pattern", "rest_pattern",
    "as_pattern_target", "inferred_parameters",
}  # fmt: skip
# Patterns where only one part is a variable: `total = 1` and `key: total`.
PARTIAL_PATTERNS = {
    "assignment_pattern": "left", "object_assignment_pattern": "left", "pair_pattern": "value",
}  # fmt: skip

# Nodes that limit how far a variable declared inside them reaches.
BLOCKS = {
    "block", "statement_block", "class_body", "switch_block", "switch_body", "expression_case",
    "type_case", "default_case", "communication_case", "for_statement", "for_in_statement",
    "enhanced_for_statement", "if_statement", "type_switch_statement",
    "expression_switch_statement", "catch_clause", "try_with_resources_statement",
    "function_declaration", "function_expression", "generator_function",
    "generator_function_declaration", "arrow_function", "method_definition", "method_declaration",
    "constructor_declaration", "func_literal", "lambda_expression",
}  # fmt: skip
# In Python only these do; everything else lasts for the whole function.
PYTHON_BLOCKS = {
    "lambda", "list_comprehension", "set_comprehension", "dictionary_comprehension",
    "generator_expression",
}  # fmt: skip

# Names that label or declare a member instead of using one: `f(total=1)`, `{total: 1}`.
LABELS = {
    "keyword_argument": "name", "pair": "key", "property_signature": "name",
    "method_signature": "name", "abstract_method_signature": "name",
    "public_field_definition": "name", "field_definition": "property",
    "field_declaration": "name", "method_elem": "name", "enum_body": "name",
    "enum_assignment": "name", "enum_constant": "name",
}  # fmt: skip
# The object and the member of each kind of member access.
MEMBERS = {
    "attribute": ("object", "attribute"), "method_invocation": ("object", "name"),
    "field_access": ("object", "field"), "member_expression": ("object", "property"),
    "selector_expression": ("operand", "field"), "qualified_type": ("package", "name"),
    "nested_type_identifier": ("module", "name"),
}  # fmt: skip
SELF = {"self", "cls", "this"}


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
    if node.type in {"import_statement", "export_statement", "import_require_clause"}:
        source = node.child_by_field_name("source")
        return [Import(_line(node), _string(source), (), _default_import(node))] if source else []
    if node.type == "call_expression":
        callee = node_text(node.child_by_field_name("function"))
        arguments = node.child_by_field_name("arguments")
        if callee in {"require", "import"} and arguments and arguments.named_child_count == 1:
            argument = arguments.named_children[0]
            if argument.type == "string":
                return [Import(_line(node), _string(argument))]
    return []


def _default_import(node: Node) -> str:
    """`paint` in `import paint from "./d"` and `import { default as paint } from "./d"`."""
    for clause in node.named_children:
        if clause.type == "identifier":  # import paint = require("./d")
            return node_text(clause)
        for child in clause.named_children if clause.type == "import_clause" else ():
            if child.type == "identifier":
                return node_text(child)
            for item in child.named_children if child.type == "named_imports" else ():
                alias = item.child_by_field_name("alias")
                original = item.child_by_field_name("name")
                if alias and (original is None or node_text(original) == "default"):
                    return node_text(alias)
    return ""


def default_export(language: str, root: Node) -> str:
    """The name of what a JavaScript module exports by default, if it has one."""
    if language not in {"javascript", "typescript", "tsx"}:
        return ""
    for node in root.named_children:
        exported = None
        if node.type == "export_statement" and any(c.type == "default" for c in node.children):
            exported = node.child_by_field_name("declaration") or node.child_by_field_name("value")
        elif node.type == "expression_statement" and node.named_children:
            assignment = node.named_children[0]
            if node_text(assignment.child_by_field_name("left")) == "module.exports":
                exported = assignment.child_by_field_name("right")
        if exported is not None:
            if exported.type == "identifier":
                return node_text(exported)
            return node_text(exported.child_by_field_name("name"))
    return ""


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
            or _creates(target)
            or next((c for c in target.named_children if c.type in IDENTIFIERS), None)
            or target.child_by_field_name("type")
            or target.child_by_field_name("name")
        )
    return target


def _creates(node: Node) -> Node | None:
    """`Inner` in `new Outer.Inner()`."""
    return node.named_children[-1] if node.type == "scoped_type_identifier" else None


def enclosing(scope: str) -> list[str]:
    """`Cart.total` and `Cart`: the scope itself and everything around it, innermost first."""
    parts = scope.split(".") if scope else []
    return [".".join(parts[:n]) for n in range(len(parts), 0, -1)]


def _alias(node: Node) -> tuple[str, str] | None:
    """(local name, original name) for `import total as t` in any of its forms."""
    if node.type in {"aliased_import", "import_specifier"}:
        local, original = node.child_by_field_name("alias"), node.child_by_field_name("name")
        if local and original and node_text(original) != "default":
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
    if field := PARTIAL_PATTERNS.get(node.type):
        return _plain_names(node.child_by_field_name(field))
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


def _member_access(language: str, node: Node) -> tuple[Node, str] | None:
    """The member a node refers to, and whether it is on the object the code belongs to."""
    if node.type == "scoped_type_identifier":
        return node.named_children[-1], MEMBER
    if node.type == "literal_element" and node.named_children:  # `Cart{Total: 1}` in Go
        key = node.named_children[0]
        return (key, MEMBER) if key.type == "identifier" else None
    if node.type not in MEMBERS:
        return None
    holder, member = (node.child_by_field_name(field) for field in MEMBERS[node.type])
    if member is None:
        return None
    if holder is None:
        return member, OWN
    in_own_object = language != "go" and node_text(holder) in SELF
    return member, OWN if in_own_object else MEMBER


def _required(language: str, node: Node) -> tuple[Node, list[Import]] | None:
    """What `const paint = require("./d")` or `const { total } = await import("./d")` binds."""
    if node.type != "variable_declarator":
        return None
    pattern, value = node.child_by_field_name("name"), node.child_by_field_name("value")
    if value is not None and value.type == "await_expression":
        value = value.named_children[0]
    if pattern is None or value is None or pattern.type not in {"identifier", "object_pattern"}:
        return None
    found = _imports_at(language, value)
    return (pattern, found) if found else None


def _imported_members(pattern: Node) -> list[tuple[Node, Node]]:
    """(local, original) for each name in `{ total: t }`."""
    found = []
    for item in pattern.named_children:
        names = _plain_names(item)
        key = item.child_by_field_name("key") or (names[0] if names else None)
        found += [(name, key) for name in names[:1] if key is not None]
    return found


def extract(
    language: str, root: Node, definitions: list[tuple[Node, Symbol]]
) -> tuple[list[Import], list[Use]]:
    scopes: dict[int, str] = {}
    # Python's methods don't see the names in the body of their class.
    hidden = {s.qualname for _, s in definitions if language == "python" and s.kind == "class"}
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
    # Variables of each function, with the part of the file (in bytes) where each one applies.
    local: dict[str, dict[str, list[tuple[int, int]]]] = {}
    found: list[tuple[Node, str]] = []
    members: dict[int, str] = {}  # how `total` is reached in `cart.total`
    called: set[int] = set()
    everywhere = (0, root.end_byte + 1)
    blocks = PYTHON_BLOCKS if language == "python" else BLOCKS
    stack = [(root, "", False, everywhere)]
    while stack:
        node, scope, in_import, block = stack.pop()
        scope = scopes.get(node.id, scope)
        if node.type in blocks:
            block = (node.start_byte, node.end_byte)
        elif node.type in {"variable_declaration", "function_definition"}:
            block = everywhere  # `var` ignores blocks, and so does a Python function
        imports.extend(i for i in _imports_at(language, node) if i.module)
        required = _required(language, node)
        in_import = in_import or node.type in IMPORTS
        if in_import:  # names in an import are not uses
            if alias := _alias(node):
                aliases[alias[0]] = alias[1]
        else:
            if required:
                pattern, (module, *_) = required
                if pattern.type == "identifier":
                    not_uses.add(pattern.id)
                    imports.append(replace(module, default=node_text(pattern)))
                for name_node, original in _imported_members(pattern):
                    aliases[node_text(name_node)] = node_text(original)
                    not_uses.update((name_node.id, original.id))
            elif (scope or block != everywhere) and node.id not in scopes:
                begin, end = block
                if node.type in {"short_var_declaration", "var_spec"} or scope in hidden:
                    begin = node.end_byte  # `total := total()` still calls the outer one
                for bound in _bound_names(node):
                    ranges = local.setdefault(scope, {}).setdefault(node_text(bound), [])
                    ranges.append((begin, end))
                    not_uses.add(bound.id)
            if access := _member_access(language, node):
                members[access[0].id] = access[1]
            if field := LABELS.get(node.type):
                not_uses.update(label.id for label in node.children_by_field_name(field))
            elif node.type == "jsx_attribute":
                not_uses.add(node.named_children[0].id)
            if node.type in CALLS and (callee := _callee_name(node)) is not None:
                called.add(callee.id)
            elif node.type in IDENTIFIERS and node.id not in not_uses:
                found.append((node, scope))
        stack.extend((child, scope, in_import, block) for child in reversed(node.named_children))

    uses: dict[tuple[int, str, str, str], bool] = {}
    for node, scope in found:
        name_text = node_text(node)
        # Keys of object patterns and fields of literals name members too.
        named_member = node.type.endswith(("property_identifier", "field_identifier")) and (
            node.type != "shorthand_property_identifier"
        )
        access_kind = members.get(node.id, MEMBER if named_member else BARE)
        if access_kind == BARE:
            chain = [o for o in [*enclosing(scope), ""] if o == scope or o not in hidden]
            ranges = [r for o in chain for r in local.get(o, {}).get(name_text, ())]
            if any(begin <= node.start_byte < end for begin, end in ranges):
                continue  # a variable that happens to share the name
            name_text = aliases.get(name_text, name_text)
        key = (_line(node), name_text, scope, access_kind)
        uses[key] = uses.get(key, False) or node.id in called
    return imports, [
        Use(line, name, call, scope, access) for (line, name, scope, access), call in uses.items()
    ]
