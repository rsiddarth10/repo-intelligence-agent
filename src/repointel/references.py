"""Extract imports and uses of names from a syntax tree."""

import re
from dataclasses import dataclass, replace

from tree_sitter import Node

from repointel.parsing import Symbol, node_text


@dataclass(frozen=True)
class Import:
    """One imported module as written. `names` are the things taken from it."""

    line: int
    module: str
    names: tuple[str, ...] = ()


@dataclass(frozen=True)
class Binding:
    """A name that stands for something defined elsewhere.

    `original` is its name in `module`: `WHOLE` for the module itself, `DEFAULT` for what a
    JavaScript module exports by default. A `local` of `EVERY` takes over all names, as in
    `from m import *`. Without a module, the file exports its own `original` as `local`.
    `scope` is the function that contains the import, if any. An `original` such as `total@4`
    is the definition on that line, which has no name of its own that others could use.
    """

    local: str
    module: str
    original: str
    scope: str = ""


WHOLE = ""
DEFAULT = "default"
EVERY = "*"


@dataclass(frozen=True)
class Use:
    """A name used somewhere other than its definition. `scope` is the enclosing symbol."""

    line: int
    name: str
    is_call: bool
    scope: str
    access: str  # BARE, MEMBER, OWN, FIELD or LOCAL
    holder: str = ""  # `cart` in `cart.total`, and `Cart` in `Cart().total`, when it is that simple


BARE = "bare"  # total
MEMBER = "member"  # cart.total
OWN = "own"  # self.total, this.total, or a method called without an object in Java
FIELD = "field"  # this.total in Java, which is never a method
LOCAL = "local"  # total, defined in the same block; the holder is `total@4`, with its line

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
    "const_spec": "name",
    "required_parameter": "pattern", "optional_parameter": "pattern", "assignment": "left",
    "for_statement": "left", "for_in_clause": "left", "for_in_statement": "left",
    "short_var_declaration": "left", "range_clause": "left", "arrow_function": "parameter",
    "as_pattern": "alias", "named_expression": "name", "enhanced_for_statement": "name",
    "lambda_expression": "parameters", "catch_clause": "parameter",
    "catch_formal_parameter": "name", "resource": "name", "instanceof_expression": "name",
    "type_switch_statement": "alias",
}  # fmt: skip
LATE_BINDINGS = {"short_var_declaration", "var_spec", "const_spec"}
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
# Definitions in JavaScript that can only be used in the block they are in.
BLOCK_DEFINITIONS = {
    "function_declaration", "generator_function_declaration", "class_declaration",
    "abstract_class_declaration", "variable_declarator", "function_signature",
    "interface_declaration", "type_alias_declaration", "enum_declaration",
}  # fmt: skip
# `var` in JavaScript reaches the whole function.
FUNCTIONS = {
    "function_declaration", "function_expression", "generator_function",
    "generator_function_declaration", "arrow_function", "method_definition",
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
    "enum_assignment": "name", "enum_constant": "name", "element_value_pair": "key",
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


def _python_import(node: Node) -> tuple[list[Import], list[Binding]]:
    imports, bindings = [], []
    items = []
    for item in node.children_by_field_name("name"):
        target = item.child_by_field_name("name") if item.type == "aliased_import" else item
        items.append((node_text(item.child_by_field_name("alias")), node_text(target)))
    if node.type == "import_from_statement":
        module = node_text(node.child_by_field_name("module_name"))
        imports.append(Import(_line(node), module, tuple(name for _, name in items)))
        bindings = [Binding(alias or name, module, name) for alias, name in items]
        if any(child.type == "wildcard_import" for child in node.named_children):
            bindings.append(Binding(EVERY, module, EVERY))
    elif node.type == "import_statement":
        for alias, name in items:
            imports.append(Import(_line(node), name))
            bindings.append(Binding(alias or name, name, WHOLE))
    return imports, bindings


def _java_import(node: Node) -> tuple[list[Import], list[Binding]]:
    path = next((c for c in node.named_children if "identifier" in c.type), None)
    if path is None:
        return [], []
    wildcard = any(c.type == "asterisk" for c in node.named_children)
    static = any(c.type == "static" for c in node.children)
    module = node_text(path)
    name = EVERY if wildcard else module.rpartition(".")[2]
    if static and not wildcard:
        module = module.rpartition(".")[0]  # drop the member, keep the class
    names = (EVERY,) if wildcard and not static else ()
    return [Import(_line(node), module, names)], [Binding(name, module, name)]


def _go_import(node: Node) -> tuple[list[Import], list[Binding]]:
    imports, bindings = [], []
    for spec in _descendants(node, "import_spec"):
        module = _string(spec.child_by_field_name("path"))
        imports.append(Import(_line(spec), module))
        # `ex.com/yaml/v3` and `ex.com/yaml.v3` are both called yaml.
        usual = re.sub(r"[/.]v\d+$", "", module).rpartition("/")[2]
        alias = node_text(spec.child_by_field_name("name")) or usual
        if alias == ".":
            bindings.append(Binding(EVERY, module, EVERY))
        elif alias != "_":
            bindings.append(Binding(alias, module, WHOLE))
    return imports, bindings


def _descendants(node: Node, kind: str) -> list[Node]:
    found, stack = [], [node]
    while stack:
        current = stack.pop()
        if current.type == kind:
            found.append(current)
        stack.extend(reversed(current.named_children))
    return found


def _imports_at(language: str, node: Node) -> tuple[list[Import], list[Binding]]:
    if language == "python":
        return _python_import(node) if node.type in IMPORTS else ([], [])
    if language in {"java", "go"}:
        if node.type != "import_declaration":
            return [], []
        return _java_import(node) if language == "java" else _go_import(node)
    if node.type in {"import_statement", "export_statement", "import_require_clause"}:
        if source := node.child_by_field_name("source"):
            module = _string(source)
            return [Import(_line(node), module)], _module_names(node, module)
    elif node.type == "call_expression":
        if module := _required(node):
            return [Import(_line(node), module)], []
    elif node.type == "variable_declarator":
        return [], _required_names(node)
    return [], []


def _required(node: Node | None) -> str:
    """`./d` for `require("./d")`, `import("./d")` and `await import("./d")`."""
    if node is not None and node.type == "await_expression":
        node = node.named_children[0]
    if node is None or node.type != "call_expression":
        return ""
    arguments = node.child_by_field_name("arguments")
    if (
        node_text(node.child_by_field_name("function")) not in {"require", "import"}
        or not arguments
    ):
        return ""
    given = [a for a in arguments.named_children if a.type != "comment"]
    return _string(given[0]) if given and given[0].type == "string" else ""


def _required_names(node: Node) -> list[Binding]:
    """What `const { total: t } = require("./cart")` and its variants introduce."""
    pattern, value = node.child_by_field_name("name"), node.child_by_field_name("value")
    if pattern is None or value is None:
        return []
    if module := _required(value):
        if pattern.type == "identifier":
            return [Binding(node_text(pattern), module, DEFAULT)]
        if pattern.type == "object_pattern":
            return [Binding(node_text(n), module, node_text(k)) for n, k in _members_of(pattern)]
    elif module := _required(value.child_by_field_name("object")):
        member = node_text(value.child_by_field_name("property"))
        return [Binding(node_text(pattern), module, member)] if member else []
    return []


def _members_of(pattern: Node) -> list[tuple[Node, Node]]:
    """(local, original) for each name in `{ total: t }`."""
    found = []
    for item in pattern.named_children:
        names = _plain_names(item)
        key = item.child_by_field_name("key") or (names[0] if names else None)
        found += [(name, key) for name in names[:1] if key is not None]
    return found


def _module_names(node: Node, module: str) -> list[Binding]:
    """What an import, or an export from another module, introduces."""
    found = []
    clauses = [c for c in node.named_children if c.type != "string"]
    if node.type == "export_statement" and not clauses:
        return [Binding(EVERY, module, EVERY)]
    while clauses:
        clause = clauses.pop()
        if clause.type == "identifier":
            found.append(Binding(node_text(clause), module, DEFAULT))
        elif clause.type in {"namespace_import", "namespace_export"}:
            found.append(Binding(node_text(clause.named_children[0]), module, WHOLE))
        elif clause.type in {"import_specifier", "export_specifier"}:
            name, alias = _specifier(clause)
            found.append(Binding(alias, module, name))
        else:
            clauses.extend(clause.named_children)
    return found


def _specifier(node: Node) -> tuple[str, str]:
    """(name, alias) of `total as t`. The keyword `default` can stand for either."""
    names = [node_text(c) for c in node.children if c.type not in {"as", "type", "typeof"}]
    return names[0], names[-1]


def _exports(root: Node, symbols: dict[int, Symbol]) -> list[Binding]:
    """The names a JavaScript module gives to what it exports, when they differ."""
    found = []
    objects: dict[str, Node] = {}  # `const api = { ... }`
    members: list[Node] = []  # objects that the module exports as a whole
    for node in root.named_children:
        for declarator in _descendants_at(node, "variable_declarator", 2):
            value = _plain_value(declarator.child_by_field_name("value"))
            if value is not None and value.type == "object":
                objects[node_text(declarator.child_by_field_name("name"))] = value
    for node in root.named_children:
        if node.type == "export_statement" and node.child_by_field_name("source") is None:
            if any(c.type == "default" for c in node.children):
                exported = node.child_by_field_name("declaration")
                exported = _plain_value(exported or node.child_by_field_name("value"))
                found += _exported_as(DEFAULT, exported)
                members += [exported] if exported else []
            for item in _descendants(node, "export_specifier"):
                name, alias = _specifier(item)
                found.append(Binding(alias, "", name))
        elif node.type in {"expression_statement", "variable_declaration", "lexical_declaration"}:
            for child in node.named_children:
                assigned, whole = _assigned_exports(child)
                found += assigned
                members += whole
    taken = {b.local for b in found} | {
        s.name for s in symbols.values() if s.qualname == s.name and s.kind != "method"
    }
    while members:
        value = members.pop()
        if value.type == "ternary_expression":
            branches = (value.child_by_field_name(f) for f in ("consequence", "alternative"))
            members += [branch for b in branches if (branch := _plain_value(b))]
            continue
        given = objects.get(node_text(value)) if value.type == "identifier" else value
        in_commonjs = value.parent is not None and value.parent.type == "assignment_expression"
        for item in given.named_children if given and given.type == "object" else ():
            member = symbols.get(item.id)
            if member and (in_commonjs or member.name not in taken):
                found.append(Binding(member.name, "", f"{member.name}@{member.start}"))
    return [binding for binding in found if binding.local != binding.original or binding.module]


def _descendants_at(node: Node, kind: str, depth: int) -> list[Node]:
    """Nodes of a kind at most this far down."""
    level, found = [node], []
    for _ in range(depth):
        level = [child for parent in level for child in parent.named_children]
        found += [child for child in level if child.type == kind]
    return found


def _plain_value(node: Node | None) -> Node | None:
    """The object in `({...})`, `{...} as Api` and `{...} satisfies Api`."""
    while node is not None and node.type in {
        "parenthesized_expression", "as_expression", "satisfies_expression",
    }:  # fmt: skip
        node = next(iter(node.named_children), None)
    return node


def _assigned_exports(node: Node) -> tuple[list[Binding], list[Node]]:
    """`module.exports = {...}` and `exports.sum = total`, also as part of a longer chain.
    The second part of the result is what the module exports as a whole."""
    found, whole = [], []
    value: Node | None = node
    while value is not None:
        if value.type == "variable_declarator":
            value = value.child_by_field_name("value")
            continue
        if value.type != "assignment_expression":
            break
        target = node_text(value.child_by_field_name("left"))
        value = value.child_by_field_name("right")
        last = value
        while last is not None and last.type == "assignment_expression":
            last = last.child_by_field_name("right")
        holder, _, name = target.rpartition(".")
        if target == "module.exports":
            found += _exported_as(DEFAULT, last)
            whole += [last] if last else []
        elif holder in {"exports", "module.exports"}:
            found += _exported_as(name, last)
    return found, whole


def _exported_as(name: str, value: Node | None) -> list[Binding]:
    if value is None:
        return []
    if module := _required(value):
        whole = [Binding(EVERY, module, EVERY)] if name == DEFAULT else []
        return [Binding(name, module, DEFAULT), *whole]
    if value.type == "identifier":
        return [Binding(name, "", node_text(value))]
    found = []
    if name == DEFAULT and value.type == "object":
        for item in value.named_children:
            if item.type == "pair":
                key = node_text(item.child_by_field_name("key")).strip("\"'")
                member = item.child_by_field_name("value")
                if member is not None and (member.type == "identifier" or _required(member)):
                    found += _exported_as(key, member)
            elif item.type == "spread_element" and (module := _required(item.named_children[0])):
                found.append(Binding(EVERY, module, EVERY))
    elif value.type != "object" and (own := value.child_by_field_name("name")):
        found.append(Binding(name, "", node_text(own)))
    return found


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


def _member_access(language: str, node: Node) -> tuple[Node, Node | None, str] | None:
    """(member, object, access) for a node that refers to a member of something."""
    if node.type == "scoped_type_identifier":
        return node.named_children[-1], node.named_children[0], MEMBER
    if node.type == "literal_element" and node.named_children:  # `Cart{Total: 1}` in Go
        key = node.named_children[0]
        return (key, None, MEMBER) if key.type == "identifier" else None
    if node.type == "method_reference":  # `Item::total` in Java
        if node.named_child_count < 2:
            return None
        owner, method = node.named_children[0], node.named_children[-1]
        return (method, None, OWN) if node_text(owner) in SELF else (method, owner, MEMBER)
    if node.type not in MEMBERS:
        return None
    holder, member = (node.child_by_field_name(field) for field in MEMBERS[node.type])
    if member is None:
        return None
    if node.type == "field_access":
        return member, holder, FIELD
    if holder is None or (language != "go" and node_text(holder) in SELF):
        return member, None, OWN
    return member, holder, MEMBER


def _dotted(node: Node | None) -> tuple[str, Node] | None:
    """(`a.Cart`, node of `a`) for `a.Cart`, and `a.Cart()` for that and `new a.Cart()`."""
    if node is None:
        return None
    if node.type == "parenthesized_expression" and node.named_child_count == 1:
        return _dotted(node.named_children[0])
    if node.type in CALLS and node.type != "method_invocation":
        made = _dotted(
            node.child_by_field_name("function")
            or node.child_by_field_name("constructor")
            or node.child_by_field_name("type")
        )
        return (f"{made[0]}()", made[1]) if made else None
    if node.type in {"identifier", "type_identifier", "package_identifier"}:
        return node_text(node), node
    if node.type in MEMBERS and node.type != "method_invocation":
        holder, member = (node.child_by_field_name(field) for field in MEMBERS[node.type])
        if member is not None and (outer := _dotted(holder)):
            return f"{outer[0]}.{node_text(member)}", outer[1]
    return None


class _Variables:
    """The variables of a file, with the part of it (in bytes) where each one applies."""

    def __init__(self, hidden: set[str]) -> None:
        self.hidden = hidden  # classes whose names the functions inside don't see
        self.ranges: dict[tuple[str, str], list[tuple[int, int]]] = {}

    def add(self, scope: str, name: str, begin: int, end: int) -> None:
        self.ranges.setdefault((scope, name), []).append((begin, end))

    def covers(self, scope: str, name: str, position: int, within: int | None = None) -> bool:
        """Whether a name used here is a variable, declared in a part smaller than `within`."""
        return any(
            begin <= position < end and (within is None or end - begin < within)
            for outer in [*enclosing(scope), ""]
            if outer == scope or outer not in self.hidden
            for begin, end in self.ranges.get((outer, name), ())
        )


def _type_parameters(node: Node) -> list[str]:
    """`T` and `U` in `class Box<T, U extends Item>` and `func (b *Box[T, U]) Open()`."""
    names: list[Node] = []
    if declared := node.child_by_field_name("type_parameters"):
        several = declared.type in {"type_parameters", "type_parameter_list"}
        for parameter in declared.named_children:
            named = parameter.children_by_field_name("name")
            names += named or _descendants(parameter, "type_identifier")[:1]
            if not several:  # Python has no node for each one
                names += _descendants(parameter, "identifier")[:1]
    if receiver := node.child_by_field_name("receiver"):
        for arguments in _descendants(receiver, "type_arguments"):
            names += _descendants(arguments, "type_identifier")
    return [node_text(name) for name in names]


def _quoted_types(node: Node) -> list[Node]:
    """The strings in a Python annotation that stand for types, as in `Optional["Cart"]`."""
    found, stack = [], [node]
    while stack:
        current = stack.pop()
        if current.type == "string":
            found.append(current)
            continue
        children = current.named_children
        if current.type in {"generic_type", "subscript"}:
            generic = node_text(children[0]).rpartition(".")[2]
            if generic == "Literal":
                continue
            if generic == "Annotated":  # only the first argument is a type
                inside = children[1].named_children if len(children) == 2 else children[1:]
                children = inside[:1]
        stack.extend(children)
    return found


def _cast_to(call: Node) -> list[Node]:
    """`"Cart"` in `cast("Cart", item)`."""
    function, arguments = (call.child_by_field_name(f) for f in ("function", "arguments"))
    if node_text(function).rpartition(".")[2] != "cast" or arguments is None:
        return []
    return [a for a in arguments.named_children[:1] if a.type == "string"]


def _names_in_string(node: Node) -> list[tuple[str, str]]:
    """(holder, name) for each name in a quoted type: `cart` and `cart.Item` in "cart.Item"."""
    content = [node_text(c) for c in node.named_children if c.type == "string_content"]
    text = re.sub(r"""(['"]).*?\1""", "", "".join(content))
    if re.search(r"\w\s+\w", text):
        return []  # prose
    found = []
    for path in re.findall(r"[^\W\d]\w*(?:\.\w+)*", text):
        parts = path.split(".")
        found += [(".".join(parts[:i]), part) for i, part in enumerate(parts)]
    return found


def _defined_name(node: Node) -> Node | None:
    assigned = node.child_by_field_name("left")
    return (
        node.child_by_field_name("name")
        or node.child_by_field_name("property")
        or node.child_by_field_name("key")
        or (assigned.child_by_field_name("property") or assigned if assigned else None)
    )


def extract(
    language: str, root: Node, definitions: list[tuple[Node, Symbol]]
) -> tuple[list[Import], list[Use], list[Binding], set[Symbol]]:
    """The imports, uses and bindings of a file, and which of its symbols are local."""
    in_javascript = language in {"javascript", "typescript", "tsx"}
    symbols = {node.id: symbol for node, symbol in definitions}
    scopes = {node.id: symbol.qualname for node, symbol in definitions}
    # Names being defined, and keys and labels.
    not_uses = {name.id for node, _ in definitions if (name := _defined_name(node)) is not None}
    # Python's methods don't see the names in the body of their class.
    variables = _Variables(
        {s.qualname for _, s in definitions if language == "python" and s.kind == "class"}
    )
    imports: list[Import] = []
    bindings = _exports(root, symbols) if in_javascript else []
    confined: set[Symbol] = set()
    if in_javascript:
        confined.update(s for s in symbols.values() if s.kind == "method" and s.qualname == s.name)
    in_file: list[tuple[str, int, int]] = []  # variables outside any function
    found: list[tuple[Node, str]] = []
    members: dict[int, tuple[Node | None, str]] = {}
    called: set[int] = set()
    # Definitions in a block: name -> [(begin, end, name and line)]
    local: dict[str, list[tuple[int, int, str]]] = {}
    annotations: set[int] = set()
    quoted: list[tuple[Node, str]] = []
    whole_file = (0, root.end_byte + 1)
    blocks = PYTHON_BLOCKS if language == "python" else BLOCKS
    stack = [(root, "", False, whole_file, whole_file)]
    while stack:
        node, scope, in_import, block, function = stack.pop()
        scope = scopes.get(node.id, scope)
        if (
            in_javascript
            and node.id in scopes
            and node.type in BLOCK_DEFINITIONS
            and block != whole_file
        ):
            here = symbols[node.id]
            confined.add(here)
            local.setdefault(here.name, []).append((*block, f"{here.name}@{here.start}"))
        for parameter in _type_parameters(node):
            variables.add("", parameter, node.start_byte, node.end_byte)
        if node.type in blocks:
            block = (node.start_byte, node.end_byte)
        if node.type in FUNCTIONS:
            function = block
        elif node.type == "variable_declaration":
            block = function
        elif node.type == "function_definition" and (body := node.child_by_field_name("body")):
            block = (body.start_byte, node.end_byte)  # default values are evaluated outside
        imported, introduced = _imports_at(language, node)
        imports.extend(i for i in imported if i.module)
        bindings.extend(replace(binding, scope=scope) for binding in introduced)
        if (
            in_import
            or node.type in IMPORTS
            or (node.type == "export_statement" and node.child_by_field_name("source"))
        ):
            in_import = True  # names in an import are not uses
        else:
            if node.type == "variable_declarator" and introduced:
                pattern = node.child_by_field_name("name")
                named = _members_of(pattern) if pattern else []
                not_uses.update(n.id for pair in named for n in pair)
                not_uses.update([pattern.id] if pattern else [])
                value = node.child_by_field_name("value")
                if value and (member := value.child_by_field_name("property")):
                    not_uses.add(member.id)  # `const t = require("./cart").total`
            elif node.id not in scopes:
                begin, end = block
                if node.type in LATE_BINDINGS or scope in variables.hidden:
                    begin = node.end_byte  # `total := total()` still calls the outer one
                for bound in _bound_names(node):
                    not_uses.add(bound.id)
                    if scope or block != whole_file:
                        variables.add(scope, node_text(bound), begin, end)
                    else:
                        in_file.append((node_text(bound), begin, end))
            if node.type in {"function_expression", "generator_function", "class"} and (
                own_name := node.child_by_field_name("name")
            ):
                not_uses.add(own_name.id)  # `exports.total = function total() {}`
            if language == "python":
                if node.type == "type" and node.id not in annotations:
                    annotations.update(inner.id for inner in _descendants(node, "type"))
                    quoted.extend((string, scope) for string in _quoted_types(node))
                elif node.type == "call":
                    quoted.extend((string, scope) for string in _cast_to(node))
            if access := _member_access(language, node):
                members[access[0].id] = access[1:]
            if (field := LABELS.get(node.type)) and not (
                node.type == "pair" and language == "python"  # `{total: 1}` looks `total` up
            ):
                not_uses.update(label.id for label in node.children_by_field_name(field))
            elif node.type == "jsx_attribute":
                not_uses.add(node.named_children[0].id)
            elif node.type == "export_specifier" and node.child_by_field_name("alias"):
                not_uses.add(node.named_children[-1].id)
            if node.type in CALLS and (callee := _callee_name(node)) is not None:
                called.add(callee.id)
            elif node.type in IDENTIFIERS and node.id not in not_uses:
                found.append((node, scope))
        stack.extend(
            (child, scope, in_import, block, function) for child in reversed(node.named_children)
        )
    # `run = traced(run)` and `try: from x import y; except ImportError: y = None` keep their
    # meaning; any other variable of the file hides what other files define.
    known = {s.qualname for _, s in definitions if s not in confined} | {
        b.local for b in bindings if b.module and not b.scope
    }
    for variable, begin, end in in_file:
        if variable not in known:
            variables.add("", variable, begin, end)

    def meaning(scope: str, name: str, position: int) -> str | None:
        """`total@4` if the name means a definition in a block around this position, None if it
        is a variable that happens to share the name, and otherwise the name itself."""
        around = [d for d in local.get(name, ()) if d[0] <= position < d[1]]
        if not around:
            return None if variables.covers(scope, name, position) else name
        begin, end, place = min(around, key=lambda d: d[1] - d[0])
        return None if variables.covers(scope, name, position, end - begin) else place

    uses: dict[tuple[int, str, str, str, str], bool] = {}
    for node, scope in found:
        # Keys of object patterns and fields of literals name members too.
        named_member = node.type.endswith(("property_identifier", "field_identifier")) and (
            node.type != "shorthand_property_identifier"
        )
        holder, kind = members.get(node.id, (None, MEMBER if named_member else BARE))
        used, position = node_text(node), node.start_byte
        path = _dotted(holder)
        held_by = ""
        if path:
            first = node_text(path[1])
            if stands_for := meaning(scope, first, path[1].start_byte):
                held_by = stands_for + path[0].removeprefix(first)
        if kind == BARE:
            place = meaning(scope, used, position)
            if place is None:
                continue
            if place != used:
                kind, held_by = LOCAL, place
        key = (_line(node), used, scope, kind, held_by)
        uses[key] = uses.get(key, False) or node.id in called
    for node, scope in quoted:
        for held_by, used in _names_in_string(node):
            first = held_by.partition(".")[0] or used
            if not variables.covers(scope, first, node.start_byte):
                key = (_line(node), used, scope, MEMBER if held_by else BARE, held_by)
                uses.setdefault(key, False)
    found_uses = [
        Use(line, name, call, scope, kind, held_by)
        for (line, name, scope, kind, held_by), call in uses.items()
    ]
    return imports, found_uses, list(dict.fromkeys(bindings)), confined
