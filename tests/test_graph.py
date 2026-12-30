import pytest
from typer.testing import CliRunner

from repointel.cli import app
from repointel.graph import Graph
from repointel.index import Index


@pytest.fixture
def graph_of(write):
    def build(files):
        index = Index(write(files))
        index.update()
        opened.append(index)
        return Graph(index.db)

    opened = []
    yield build
    for index in opened:
        index.db.close()


def imports(graph, path):
    return [target for _, target in graph.dependencies(path).imports]


def test_F003_AC1_python_imports(graph_of):
    graph = graph_of(
        {
            "src/shop/__init__.py": "",
            "src/shop/cart.py": "import os\nfrom .tax import vat\nfrom . import money\nfrom shop.db.core import q\n",
            "src/shop/tax.py": "",
            "src/shop/money.py": "",
            "src/shop/db/__init__.py": "",
            "src/shop/db/core.py": "from ..tax import vat\nimport numpy.linalg as la\n",
            "tests/test_cart.py": "import shop.cart\nfrom helpers import x\n",
            "tests/helpers.py": "",
        }
    )
    assert imports(graph, "src/shop/cart.py") == [
        "src/shop/tax.py",
        "src/shop/money.py",
        "src/shop/db/core.py",
    ]
    assert graph.dependencies("src/shop/cart.py").external == ["os"]
    assert imports(graph, "src/shop/db/core.py") == ["src/shop/tax.py"]
    assert graph.dependencies("src/shop/db/core.py").external == ["numpy.linalg"]
    assert imports(graph, "tests/test_cart.py") == ["src/shop/cart.py", "tests/helpers.py"]


def test_F003_AC1_javascript_and_typescript_imports(graph_of):
    graph = graph_of(
        {
            "app/main.ts": "import React from 'react';\nimport { a } from './a';\nimport b from './b.js';\n"
            "export * from '../lib';\nconst c = require('./c');\nconst d = await import('./d');\n",
            "app/a.tsx": "",
            "app/b.ts": "",
            "app/c.js": "",
            "app/d.mjs": "",
            "lib/index.ts": "",
        }
    )
    assert imports(graph, "app/main.ts") == [
        "app/a.tsx",
        "app/b.ts",
        "lib/index.ts",
        "app/c.js",
        "app/d.mjs",
    ]
    assert graph.dependencies("app/main.ts").external == ["react"]


def test_F003_AC1_go_imports(graph_of):
    graph = graph_of(
        {
            "go.mod": "module example.com/shop\n\ngo 1.22\n",
            "main.go": 'package main\n\nimport (\n\t"fmt"\n\tc "example.com/shop/cart"\n)\n',
            "cart/cart.go": "package cart\n",
            "cart/item.go": "package cart\n",
            "cart/cart_test.go": "package cart\n",
        }
    )
    assert imports(graph, "main.go") == ["cart/cart.go", "cart/item.go"]
    assert graph.dependencies("main.go").external == ["fmt"]


def test_F003_AC1_java_imports(graph_of):
    base = "src/main/java/com/shop"
    graph = graph_of(
        {
            f"{base}/App.java": "package com.shop;\nimport java.util.List;\nimport com.shop.cart.Cart;\n"
            "import com.shop.tax.*;\nimport static com.shop.Money.round;\nclass App {}\n",
            f"{base}/Money.java": "package com.shop;\nclass Money {}\n",
            f"{base}/cart/Cart.java": "package com.shop.cart;\npublic class Cart {}\n",
            f"{base}/tax/Vat.java": "package com.shop.tax;\npublic class Vat {}\n",
        }
    )
    assert imports(graph, f"{base}/App.java") == [
        f"{base}/cart/Cart.java",
        f"{base}/tax/Vat.java",
        f"{base}/Money.java",
    ]
    assert graph.dependencies(f"{base}/App.java").external == ["java.util.List"]


def test_F003_AC2_dependents_include_distance_and_survive_cycles(graph_of):
    graph = graph_of({"a.py": "import b\n", "b.py": "import c\n", "c.py": "import a\n", "d.py": ""})
    assert graph.dependencies("c.py").dependents == [(1, "b.py"), (2, "a.py")]
    assert graph.dependencies("d.py").dependents == []


CART = {
    "cart.py": "class Cart:\n    def total(self):\n        return add(1)\n\n\ndef add(x):\n    return x\n",
    "main.py": "from cart import Cart, add\n\n\ndef run():\n    c = Cart()\n    handler = add\n    return c.total()\n\n\nrun()\n",
}


def rows(references):
    return [(r.path, r.line, r.scope, r.is_call) for r in references]


def test_F003_AC3_uses_have_lines_scopes_and_kinds(graph_of):
    graph = graph_of(CART)
    assert rows(graph.references("add")) == [
        ("cart.py", 3, "Cart.total", True),
        ("main.py", 6, "run", False),
    ]
    assert rows(graph.references("Cart")) == [("main.py", 5, "run", True)]
    assert rows(graph.references("run")) == [("main.py", 10, "", True)]


@pytest.mark.parametrize("symbol", ["total", "Cart.total"])
def test_F003_AC3_short_and_qualified_names(graph_of, symbol):
    graph = graph_of(CART)
    assert [d.qualname for d in graph.definitions(symbol)] == ["Cart.total"]
    assert rows(graph.references(symbol)) == [("main.py", 7, "run", True)]
    assert graph.definitions("Other.total") == []


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("a.ts", "class Cart { total() {} }\nfunction run() {\n  return new Cart().total();\n}\n"),
        (
            "a.go",
            "package a\ntype Cart struct{}\nfunc (c Cart) total() {}\nfunc run() { c.total() }\n",
        ),
        ("A.java", "class Cart { void total() {}\n void run() { this.total(); } }\n"),
    ],
)
def test_F003_AC3_calls_in_other_languages(graph_of, path, source):
    (use,) = graph_of({path: source}).references("total")
    assert use.is_call
    assert use.scope.endswith("run")


@pytest.mark.parametrize(
    ("path", "source", "expected"),
    [
        ("m.py", "from lib import total as t\nt()\n", [(2, True)]),
        ("m.py", "import lib as l\nl.total()\n", [(2, True)]),
        ("m.js", "import { total as t } from './lib';\nt();\n", [(2, True)]),
        ("m.py", "def f(total, x=1):\n    return total\n", []),
        ("m.py", "def f():\n    total = 1\n    def g():\n        return total\n", []),
        ("m.py", "def f(cart):\n    for total in cart: print(total)\n", []),
        ("m.py", "def f(total):\n    return total.total()\n", [(2, True)]),
        ("m.py", "f(total=1)\n", []),
        ("m.py", "def f(x=total): pass\n", [(1, False)]),
        ("m.js", "function f(total, { a }) { return { total: total }; }\n", []),
        ("m.js", "function f() { const total = 1; return total; }\n", []),
        ("m.js", "const f = total => total;\n", []),
        ("m.js", "function f() { return { total }; }\n", [(1, False)]),
        ("m.ts", "function f(total: number) { return total; }\n", []),
        ("m.go", "package m\nfunc f(total int) int { x := total; return x }\n", []),
        ("m.go", "package m\nfunc f() int { total := 1; return total }\n", []),
        ("M.java", "class M { int f(int total) { return total; } }\n", []),
        ("M.java", "class M { int f() { int total = 1; return total; } }\n", []),
    ],
)
def test_F003_AC3_aliases_count_and_variables_of_the_same_name_do_not(
    graph_of, path, source, expected
):
    library = {
        "py": ("lib.py", "def total(): pass\n"),
        "js": ("lib.js", "export function total() {}\n"),
        "ts": ("lib.ts", "export function total() {}\n"),
        "go": ("lib.go", "package m\nfunc total() {}\n"),
        "java": ("Lib.java", "class Lib { static void total() {} }\n"),
    }[path.rpartition(".")[2]]
    graph = graph_of(dict([library, (path, source)]))
    assert [(r.line, r.is_call) for r in graph.references("total")] == expected


def test_F003_AC4_definitions_are_found_through_re_exports(graph_of):
    graph = graph_of(
        {
            "pkg/__init__.py": "from .core import run\n",
            "pkg/core.py": "def run(): pass\n",
            "main.py": "from pkg import run\nrun()\n",
            "ui/index.ts": "export { draw } from './draw';\n",
            "ui/draw.ts": "export function draw() {}\n",
            "app.ts": "import { draw } from './ui';\ndraw();\n",
        }
    )
    assert [r.linked for r in graph.references("run")] == [True]
    assert [(r.path, r.linked) for r in graph.references("draw") if r.is_call] == [("app.ts", True)]


def test_F003_AC1_several_projects_in_one_repository(graph_of):
    graph = graph_of(
        {
            "packages/a/src/alpha/core.py": "",
            "packages/a/tests/test_a.py": "import alpha.core\n",
            "go.mod": "module ex.com/m\n",
            "tools/go.mod": "module ex.com/m/tools\n",
            "tools/gen/gen.go": "package gen\n",
            "main.go": 'package main\nimport "ex.com/m/tools/gen"\n',
        }
    )
    assert imports(graph, "packages/a/tests/test_a.py") == ["packages/a/src/alpha/core.py"]
    assert imports(graph, "main.go") == ["tools/gen/gen.go"]


def test_F003_AC4_namesakes_are_told_apart(graph_of):
    graph = graph_of(
        {
            "a.py": "class A:\n    def save(self): pass\n",
            "b.py": "class B:\n    def save(self): pass\n",
            "uses_a.py": "from a import A\nA().save()\n",
            "uses_b.py": "from b import B\nB().save()\n",
            "uses_both.py": "from a import A\nfrom b import B\nA().save()\n",
            "other.js": "x.save();\n",
            "unknown.py": "def f(x):\n    x.save()\n",
        }
    )
    found = {r.path: r.linked for r in graph.references("A.save")}
    assert found == {"uses_a.py": True, "uses_both.py": True, "unknown.py": False}


def linked(graph, symbol):
    return {(r.path, r.line): r.linked for r in graph.references(symbol)}


def test_F003_AC4_methods_with_the_same_name_in_one_file(graph_of):
    graph = graph_of(
        {
            "db.py": "class DB:\n    def save(self): pass\n",
            "a.py": "from db import DB\nclass A:\n    def save(self):\n        DB().save()\n"
            "    def twice(self):\n        self.save()\n"
            "class B:\n    def save(self): pass\n    def run(self):\n        self.save()\n",
            "c.py": "class C:\n    def save(self): pass\ndef f(x):\n    x.save()\n    save()\n",
        }
    )
    assert linked(graph, "DB.save") == {("a.py", 4): True, ("c.py", 4): False, ("c.py", 5): False}
    assert linked(graph, "A.save") == {
        ("a.py", 6): True,
        ("c.py", 4): False,
        ("c.py", 5): False,
    }
    assert linked(graph, "B.save")[("a.py", 10)] is True


def test_F003_AC4_imported_function_beside_a_method_of_the_same_name(graph_of):
    graph = graph_of(
        {
            "lib.py": "def total(): pass\n",
            "cart.py": "from lib import total\nclass Cart:\n    def total(self):\n"
            "        return total()\n",
            "attribute.py": "def total(): pass\nclass C:\n    total = 1\n    def f(self):\n"
            "        return total()\n",
        }
    )
    assert linked(graph, "total")[("cart.py", 4)] is True  # a bare name is never a method
    assert linked(graph, "Cart.total") == {}
    assert linked(graph, "total")[("attribute.py", 5)] is True


@pytest.mark.parametrize(
    ("files", "user"),
    [
        (
            {
                "go.mod": "module m\n",
                "a/new.go": "package a\nfunc New() {}\n",
                "b/b.go": "package b\nfunc Other() {}\n",
                "a/x.go": 'package a\nimport "m/b"\nfunc f() {\n\tNew()\n}\n',
            },
            ("a/x.go", 4),
        ),
        (
            {
                "s/A.java": "package s;\nclass A { static void New() {} }\n",
                "s/B.java": "package s;\nclass B { void f() {\n A.New(); } }\n",
            },
            ("s/B.java", 3),
        ),
    ],
)
def test_F003_AC4_files_of_one_package_see_each_other(graph_of, files, user):
    assert linked(graph_of(files), "New") == {user: True}


def test_F003_AC1_standard_library_is_not_a_neighbouring_file(graph_of):
    graph = graph_of(
        {
            "pkg/__init__.py": "",
            "pkg/types.py": "",
            "pkg/a.py": "import types\n",
            "scripts/helper.py": "",
            "scripts/run.py": "import helper\n",
        }
    )
    assert graph.dependencies("pkg/a.py").external == ["types"]
    assert imports(graph, "scripts/run.py") == ["scripts/helper.py"]


def test_F003_AC1_typescript_import_require(graph_of):
    graph = graph_of({"a.ts": "import b = require('./b');\n", "b.ts": ""})
    assert imports(graph, "a.ts") == ["b.ts"]


def test_F003_AC1_root_folder_and_nested_java_classes(graph_of):
    graph = graph_of(
        {
            "index.js": "",
            "b.js": "require('.');\n",
            "test/a.js": "require('..');\n",
            "test/c.js": "require('../');\n",
            "com/x/A.java": "package com.x;\npublic class A { public static class In {} }\n",
            "com/y/B.java": "package com.y;\nimport com.x.A.*;\nclass B {}\n",
        }
    )
    for path in ("b.js", "test/a.js", "test/c.js"):
        assert imports(graph, path) == ["index.js"]
    assert imports(graph, "com/y/B.java") == ["com/x/A.java"]


LIBRARIES = {
    "py": {"lib.py": "def total(): pass\n"},
    "js": {"lib.js": "export function total() {}\n"},
    "ts": {"lib.ts": "export function total() {}\n"},
    "go": {"lib.go": "package m\nfunc total() int { return 1 }\n"},
    "java": {"Lib.java": "class Lib { static void total() {} }\n"},
}


@pytest.mark.parametrize(
    ("path", "source", "calls"),
    [
        ("m.py", "from lib import total\nclass R:\n total: int\n def f(self):\n  total()\n", [5]),
        ("m.py", "from lib import total\nclass R:\n total = total()\n", [3]),
        ("m.py", "from lib import total\ndef f(x):\n [total for total in x]\n total()\n", [4]),
        ("m.js", "function f() {\n const { total } = require('./lib');\n total();\n}\n", [3]),
        ("m.js", "const { total: t } = require('./lib');\nt();\n", [2]),
        (
            "m.js",
            "async function f() {\n const { total } = await import('./lib.js');\n total();\n}\n",
            [3],
        ),
        ("m.js", "import { total } from './lib';\n{ let total = 1; f(total); }\ntotal();\n", [3]),
        ("m.go", "package m\nfunc f() int {\n total := total()\n return total\n}\n", [3]),
        (
            "m.go",
            "package m\nfunc f(b bool) int {\n if b { total := 2; _ = total }\n return total()\n}\n",
            [4],
        ),
    ],
)
def test_F003_AC3_calls_beside_variables_of_the_same_name(graph_of, path, source, calls):
    graph = graph_of({**LIBRARIES[path.rpartition(".")[2]], path: source})
    found = [r for r in graph.references("total") if r.path == path]
    assert [(r.line, r.is_call, r.linked) for r in found] == [(line, True, True) for line in calls]


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("M.java", "class M { void f(int[] xs) { for (int total : xs) { g(total); } } }\n"),
        ("M.java", "class M { void f() { run(total -> total + 1); } }\n"),
        ("M.java", "class M { void f() { run((total, b) -> total + 1); } }\n"),
        ("M.java", "class M { void f() { try {} catch (Exception total) { g(total); } } }\n"),
        ("M.java", "class M { void f() { try (R total = o()) { g(total); } } }\n"),
        ("m.js", "import './lib';\nfunction f({ total = 1 }) { return total; }\n"),
        ("m.js", "import './lib';\nfunction f({ a: total }) { return total; }\n"),
        ("m.js", "import './lib';\ntry {} catch (total) { log(total); }\n"),
        ("m.go", "package m\ntype C struct { total int }\n"),
        ("m.go", "package m\ntype C interface { total() int }\n"),
        ("m.ts", "import './lib';\ninterface C { total: number }\n"),
        ("m.ts", "import './lib';\ntype C = { total: number };\n"),
        ("m.ts", "import './lib';\nclass C { total = 1; }\n"),
        ("m.ts", "import './lib';\nenum C { total }\n"),
        ("m.ts", "import './lib';\nenum C { total = 1 }\n"),
    ],
)
def test_F003_AC3_variables_and_declarations_are_not_uses(graph_of, path, source):
    graph = graph_of({**LIBRARIES[path.rpartition(".")[2]], path: source})
    assert graph.references("total") == []


def test_F003_AC4_key_of_a_go_literal_is_not_linked_to_a_function(graph_of):
    graph = graph_of({**LIBRARIES["go"], "m.go": "package m\nvar c = C{total: 1}\n"})
    assert not any(r.linked for r in graph.references("total"))


@pytest.mark.parametrize(
    ("symbol", "files", "expected"),
    [
        ("#total", {"m.js": "class A {\n #total() {}\n f() { this.#total(); }\n}\n"}, [(3, True)]),
        (
            "Inner",
            {
                "M.java": "class Outer { static class Inner {} }\nclass M { Object a = new Outer.Inner(); }\n"
            },
            [(2, True)],
        ),
        (
            "Outer",
            {
                "M.java": "class Outer { static class Inner {} }\nclass M { Object a = new Outer.Inner(); }\n"
            },
            [(2, False)],
        ),
        (
            "Map",
            {"m.go": "package m\nfunc Map[T any](x T) {}\nfunc f() { Map[int](1) }\n"},
            [(3, True)],
        ),
        ("total", {"m.js": "function total() {}\nhandlers[total]();\n"}, [(2, False)]),
    ],
)
def test_F003_AC3_calls_are_told_apart_from_other_uses(graph_of, symbol, files, expected):
    assert [(r.line, r.is_call) for r in graph_of(files).references(symbol)] == expected


@pytest.mark.parametrize(
    ("library", "statement"),
    [
        ("export default function draw() {}\n", "import paint from './d';"),
        ("function draw() {}\nexport default draw;\n", "import { default as paint } from './d';"),
        ("function draw() {}\nmodule.exports = draw;\n", "const paint = require('./d');"),
    ],
)
def test_F003_AC3_default_exports_are_followed_under_another_name(graph_of, library, statement):
    graph = graph_of({"d.js": library, "m.js": f"{statement}\npaint();\n"})
    found = [r for r in graph.references("draw") if r.path == "m.js"]
    assert [(r.line, r.is_call, r.linked) for r in found] == [(2, True, True)]


def test_F003_AC4_inherited_method_called_beside_an_override(graph_of):
    graph = graph_of(
        {
            "base.py": "class Base:\n    def save(self): pass\n",
            "sub.py": "from base import Base\nclass Sub(Base):\n    def save(self):\n"
            "        super().save()\ndef go():\n    Base().save()\n",
        }
    )
    assert linked(graph, "Base.save") == {("sub.py", 4): False, ("sub.py", 6): True}
    assert linked(graph, "Sub.save") == {("sub.py", 4): False}


def test_F003_AC4_refs_command_says_which_definition_is_used(write):
    files = {f"{n}.py": "def run(): pass\n" for n in "ab"}
    files |= {f"use_{n}.py": f"from {n} import run\nrun()\n" for n in "ab"}
    output = CliRunner().invoke(app, ["refs", str(write(files)), "run"]).stdout.splitlines()
    assert "  use_a.py:2 call of run at a.py:1" in output
    assert "  use_b.py:2 call of run at b.py:1" in output


def test_F003_AC1_comments_in_imports_and_code_before_declarations(graph_of):
    graph = graph_of(
        {
            "a.js": 'const A = () => import(/* webpackChunkName: "b" */ "./b");\n',
            "b.js": "",
            "b.d.ts": "",
        }
    )
    assert imports(graph, "a.js") == ["b.js"]


def uses(files):
    """Expected uses are written in the files: `LINK` where linked, `NAME` where only the name fits."""
    return {
        (path, number): "LINK" in line
        for path, text in files.items()
        for number, line in enumerate(text.splitlines(), 1)
        if "LINK" in line or "NAME" in line
    }


LIB_PY = "def total(): pass\ndef other(): pass\n"
CASES = {
    "module variable": (
        "total",
        {
            "lib.py": LIB_PY,
            "m.py": "from lib import other\ntotal = other()\nprint(total)\ndef f():\n    return total\n",
        },
    ),
    "optional import": (
        "total",
        {
            "lib.py": LIB_PY,
            "m.py": "try:\n    from lib import total\nexcept ImportError:\n    total = None\ntotal()  # LINK\n",
        },
    ),
    "module variable in JavaScript": (
        "total",
        {"lib.js": "export function total() {}\n", "m.js": "const total = 1;\nuse(total);\n"},
    ),
    "variable of a callback": (
        "total",
        {
            "lib.js": "export function total() {}\n",
            "m.js": "describe('x', function () {\n if (y) { var total = 1; }\n use(total);\n});\ntotal(); // NAME\n",
        },
    ),
    "constant in Go": (
        "total",
        {
            "lib.go": "package m\nfunc total() {}\n",
            "m.go": "package m\nfunc f() {\n const total = 1\n use(total)\n}\n",
        },
    ),
    "field in Java": (
        "name",
        {
            "B.java": "class B {\n String name;\n B name(String name) {\n  this.name = name;\n  o.name = 1;\n"
            "  return this;\n }\n void f() {\n  this.name(1); // LINK\n }\n}\n"
        },
    ),
    "renamed re-export in Python": (
        "run",
        {
            "pkg/__init__.py": "from .core import run as start\n",
            "pkg/core.py": "def run(): pass\n",
            "m.py": "from pkg import start\nstart()  # LINK\n",
            "n.py": "import pkg\npkg.start()  # LINK\n",
        },
    ),
    "renamed re-export in TypeScript": (
        "draw",
        {
            "ui/index.ts": "export { draw as paint } from './d';\n",
            "ui/d.ts": "export function draw() {}\n",
            "m.ts": "import { paint } from './ui';\npaint(); // LINK\n",
        },
    ),
    "re-export through any file": (
        "draw",
        {
            "api.ts": "export * from './d';\n",
            "d.ts": "function hidden() {}\nexport { hidden as draw };\n",
            "e.ts": "export function draw() {}\n",
            "m.ts": "import { draw } from './api';\ndraw();\n",
            "n.ts": "import * as e from './e';\ne.draw(); // LINK\n",
        },
    ),
    "imported from elsewhere": (
        "join",
        {
            "util.py": "def join(): pass\ndef x(): pass\n",
            "m.py": "from os.path import join\nfrom util import x\njoin()\n",
        },
    ),
    "built-in function": (
        "open",
        {
            "util.py": "def open(): pass\ndef x(): pass\n",
            "m.py": "from util import x\nopen('f')  # NAME\n",
        },
    ),
    "imported from elsewhere in JavaScript": (
        "join",
        {
            "util.js": "export function join() {}\nexport function x() {}\n",
            "m.js": "import { join } from 'path';\nimport { x } from './util';\njoin();\n",
        },
    ),
    "function of another Go package": (
        "New",
        {
            "go.mod": "module m\n",
            "a/a.go": "package a\nfunc New() {}\n",
            "m.go": 'package main\nimport (\n "errors"\n "m/a"\n)\nfunc f() {\n errors.New()\n a.New() // LINK\n}\n',
        },
    ),
    "static function of JavaScript": (
        "keys",
        {"m.js": "export function keys() {}\nObject.keys({}); // NAME\nkeys(); // LINK\n"},
    ),
    "method of an outside module": (
        "Context.exit",
        {"m.py": "import sys\nclass Context:\n    def exit(self): pass\nsys.exit(1)\n"},
    ),
    "inherited from outside": (
        "start",
        {
            "m.py": "class Server:\n    def start(self): pass\nclass W(Thread):\n    def run(self):\n"
            "        self.start()  # NAME\n"
        },
    ),
    "inherited in Java": (
        "close",
        {
            "A.java": "class A { void close() {} }\n",
            "B.java": "class B extends ext.Base {\n void f() {\n  close(); // NAME\n }\n}\n",
        },
    ),
    "wrapper of a renamed import": (
        "total",
        {
            "lib.py": LIB_PY,
            "m.py": "from lib import total as _total\ndef total():\n    return _total()  # LINK\n",
        },
    ),
    "object method beside an import": (
        "save",
        {
            "api.js": "export function save() {}\n",
            "m.js": "import { save } from './api';\nexport default { methods: { save() {\n return save(); // LINK\n} } };\n",
        },
    ),
    "unknown object": (
        "save",
        {
            "a.py": "class A:\n    def save(self): pass\n",
            "b.py": "class B:\n    def save(self): pass\n",
            "m.py": "from a import A\nfrom b import B\ndef f(x):\n    x.save()  # NAME\n    A().save()  # LINK\n",
        },
    ),
    "class through its module": (
        "save",
        {
            "pkg/__init__.py": "",
            "pkg/db.py": "class DB:\n    def save(self): pass\n",
            "m.py": "import pkg.db\nfrom pkg import db\npkg.db.DB().save()  # LINK\ndb.DB().save()  # LINK\n",
        },
    ),
    "static import in Java": (
        "round",
        {
            "s/Money.java": "package s;\npublic class Money { public static int round() { return 1; } }\n",
            "t/B.java": "package t;\nimport static s.Money.round;\nclass B { int f() {\n return round(); // LINK\n} }\n",
        },
    ),
    "member of a CommonJS module": (
        "total",
        {
            "lib.js": "function total() {}\nmodule.exports = {\n total, // LINK\n};\n",
            "m.js": "const lib = require('./lib');\nconst sum = require('./lib').total;\nlib.total(); // LINK\nsum(); // LINK\n",
        },
    ),
    "import inside one function": (
        "load",
        {
            "impl.py": "def load(): pass  # impl\n",
            "m.py": "from impl import other\ndef f():\n    from impl import load\n    load()  # LINK\n"
            "def g():\n    load()  # NAME\n",
        },
    ),
    "outside import inside one function": (
        "join",
        {
            "m.py": "def join(): pass\ndef f():\n    from os.path import join\n    join()\njoin()  # LINK\n"
        },
    ),
    "require inside one function": (
        "load",
        {
            "impl.js": "exports.other = 1;\n",
            "m.js": "function load() {}\nfunction f() {\n const { load } = require('fs');\n load();\n}\nload(); // LINK\n",
        },
    ),
    "fallback for an outside import": (
        "cache",
        {
            "m.py": "try:\n    from functools import cache\nexcept ImportError:\n    def cache(f): return f\n"
            "cache(1)  # NAME\n"
        },
    ),
    "fallback in the file that is imported": (
        "cache",
        {
            "compat.py": "try:\n    from functools import cache\nexcept ImportError:\n    def cache(f): return f\n",
            "m.py": "from compat import cache\ncache(1)  # NAME\n",
        },
    ),
    "fallback for an import": (
        "cache",
        {
            "fast.py": "def cache(): pass\n",
            "m.py": "try:\n    from fast import cache\nexcept ImportError:\n    def cache(f): return f\n"
            "cache(1)  # NAME\n",
        },
    ),
    "member beside an import": (
        "render",
        {
            "utils.py": "def render(): pass\n",
            "m.py": "from utils import render\nclass V(View):\n    def f(self):\n        self.render()  # NAME\n",
        },
    ),
    "inherited member beside an outside import": (
        "Base.sleep",
        {
            "b.py": "class Base:\n    def sleep(self): pass\n",
            "m.py": "from time import sleep\nfrom b import Base\nclass V(Base):\n    def f(self):\n"
            "        self.sleep()  # NAME\n",
        },
    ),
    "inherited member beside an import in JavaScript": (
        "get",
        {
            "lib.js": "export function get() {}\n",
            "m.js": "import { get } from './lib';\nclass A extends B {\n f() {\n  this.get(); // NAME\n }\n}\n",
        },
    ),
    "file with the name of a class": (
        "Image",
        {
            "pkg/__init__.py": "",
            "pkg/Image.py": "class Image: pass\ndef open(): pass\n",
            "pkg/m.py": "from . import Image\nImage.open()\nImage.Image()  # LINK\n",
        },
    ),
    "package that exports a class from a file of that name": (
        "Image",
        {
            "pkg/__init__.py": "from .Image import Image\n",
            "pkg/Image.py": "class Image: pass\n",
            "m.py": "from pkg import Image\nImage()  # LINK\n",
        },
    ),
    "path alias": (
        "save",
        {
            "src/lib/api.ts": "export function save() {}\n",
            "src/m.ts": "import { save } from '@/lib/api';\nsave(); // NAME\n",
            "src/n.ts": "import * as api from '@/lib/api';\napi.save(); // NAME\n",
            "src/o.ts": "import { save as store } from '@/lib/api';\nstore(); // NAME\n",
            "src/p.ts": "import { save } from 'outside';\nsave();\n",
        },
    ),
    "package imported by its own name": (
        "save",
        {
            "package.json": '{ "name": "shop" }\n',
            "src/index.ts": "export function save() {}\n",
            "tests/m.ts": "import { save } from 'shop';\nsave(); // NAME\n",
        },
    ),
    "source folder that is not found": (
        "total",
        {
            "python/pkg/lib.py": "def total(): pass\n",
            "tests/t.py": "from pkg.lib import total\ntotal()  # NAME\n",
        },
    ),
    "renamed CommonJS export": (
        "total",
        {
            "a.js": "function total() {}\nmodule.exports = {\n sum: total, // LINK\n};\n",
            "m.js": "const { sum } = require('./a');\nsum(); // LINK\nconst a = require('./a');\na.sum(); // LINK\n",
        },
    ),
    "renamed member of exports": (
        "total",
        {
            "a.js": "function total() {}\nexports.sum = total; // LINK\n",
            "m.js": "const a = require('./a');\na.sum(); // LINK\n",
        },
    ),
    "renamed member of a default object": (
        "del",
        {
            "a.js": "function del() {}\nexport default {\n remove: del, // LINK\n};\n",
            "m.js": "import api from './a';\napi.remove(); // LINK\n",
        },
    ),
    "key of a Python dictionary": (
        "NotFound",
        {
            "e.py": "class NotFound(Exception): pass\n",
            "m.py": "from e import NotFound\nCODES = {NotFound: 404}  # LINK\n",
        },
    ),
    "Java class with a constructor": (
        "Cart",
        {
            "s/Cart.java": "package s;\npublic class Cart { public Cart() {} }\n",
            "t/M.java": "package t;\nimport s.Cart;\nclass M {\n Cart c = new Cart(); // LINK\n}\n",
        },
    ),
    "method reference in Java": (
        "total",
        {
            "Item.java": "class Item { int total() { return 1; } }\n",
            "M.java": "class M { int f() {\n int total = s.mapToInt(Item::total).sum(); // LINK\n return total;\n} }\n",
        },
    ),
    "member of an object literal beside a global": (
        "fetch",
        {
            "w.js": "export default {\n  fetch(req) {\n    return fetch(req); // NAME\n  },\n};\n",
        },
    ),
    "members of exported objects": (
        "save",
        {
            "a.js": "module.exports = { save() {} };\n",
            "m.js": "const a = require('./a');\na.save(); // LINK\nconst { save } = a;\n",
        },
    ),
    "key in a Java annotation": (
        "name",
        {
            "A.java": 'class A {\n String name() { return n; }\n @Column(name = "u") int x;\n}\n',
        },
    ),
    "name of a function expression": (
        "total",
        {
            "a.js": "exports.total = function total() {};\nconst x = { total: function total() {} };\n",
        },
    ),
    "type parameter in TypeScript": (
        "Item",
        {
            "a.ts": "export class Item {}\n",
            "m.ts": "import { Item } from './a';\nfunction f<Item>(x: Item): Item { return x; }\n"
            "let y: Item; // LINK\n",
        },
    ),
    "type parameter in Java": (
        "Item",
        {
            "Item.java": "class Item {}\n",
            "M.java": "class M {\n <Item> Item f(Item t) { return t; }\n Item y; // LINK\n}\n",
        },
    ),
    "type parameter in Go": (
        "Item",
        {
            "a.go": "package m\n\ntype Item struct{}\n",
            "m.go": "package m\n\ntype Box[Item any] struct{ x Item }\n\n"
            "func (b *Box[Item]) Get() Item { return b.x }\n\nvar y Item // LINK\n",
        },
    ),
    "type parameter in Python": (
        "Item",
        {
            "m.py": "class Item: pass\ndef f[Item](x: Item) -> Item: return x\ny: Item  # LINK\n",
        },
    ),
    "quoted types in Python": (
        "Cart",
        {
            "cart.py": "class Cart: pass\n",
            "m.py": "import cart\nfrom cart import Cart\nfrom typing import *\n"
            "def f(\n    a: 'Cart',  # LINK\n    b: Optional['cart.Cart'],  # LINK\n"
            "    c: 'list[Cart] | None',  # LINK\n    d: Literal['Cart'],\n"
            "    e: 'Literal[\"Cart\"]',\n    f: Annotated[int, 'Cart'],\n"
            ") -> 'Cart':  # LINK\n    x = 'Cart'\n    return cast('Cart', x)  # LINK\n",
        },
    ),
    "result of an outside function": (
        "render",
        {
            "m.py": "import copy\nclass V:\n    def render(self): pass\n    def f(self):\n"
            "        copy.copy(self).render()  # NAME\n"
        },
    ),
}


@pytest.mark.parametrize("case", CASES)
def test_F003_AC4_uses_follow_what_the_imports_say(graph_of, case):
    symbol, files = CASES[case]
    assert linked(graph_of(files), symbol) == uses(files)


def test_F003_AC4_each_use_leads_to_its_own_namesake(graph_of):
    graph = graph_of(
        {
            "a.py": "def run(): pass\n",
            "b.py": "def run(): pass\ndef other(): pass\n",
            "m.py": "from a import run\nfrom b import other\nimport a, b\nrun()\na.run()\nb.run()\n",
        }
    )
    found = {r.line: [d.path for d in r.targets] for r in graph.references("run")}
    assert found == {4: ["a.py"], 5: ["a.py"], 6: ["b.py"]}


SAME_FILE = {
    "callbacks": (
        "render",
        {
            "r.js": "export function render() {}\nit('a', () => {\n  const render = () => 1;\n  render();\n});\n"
            "it('b', () => {\n  const render = () => 2;\n  render();\n});\n",
            "m.js": "import { render } from './r';\nrender();\nit('c', () => {\n"
            "  function render() {}\n  render();\n});\n",
        },
        {"r.js:4": "r.js:3", "r.js:8": "r.js:7", "m.js:2": "r.js:1", "m.js:5": "m.js:4"},
    ),
    "method of a returned object": (
        "dispatch",
        {
            "a.js": "export function wrap(store) {\n  const dispatch = () => {};\n  return {\n"
            "    dispatch: (a) => dispatch(a),\n  };\n}\n"
        },
        {"a.js:4": "a.js:2"},
    ),
    "member of an object that is not exported": (
        "list",
        {
            "users.js": "exports.list = () => [];\n",
            "index.js": "const { list } = require('./users');\nregister({ list: () => 1 });\n"
            "module.exports = { list };\n",
            "m.js": "const { list } = require('./index');\nlist();\n",
        },
        {"index.js:3": "users.js:1", "m.js:2": "users.js:1"},
    ),
    "exported constant beside a local function": (
        "format",
        {
            "a.js": "const format = make();\nrun(() => {\n  const format = () => 1;\n});\n"
            "export { format };\n",
            "m.js": "import { format } from './a';\nformat();\n",
        },
        {"m.js:2": ""},
    ),
    "exported method beside a function": (
        "save",
        {
            "a.js": "function save() {}\nmodule.exports = {\n  save() { return save(); },\n};\n",
            "m.js": "const a = require('./a');\na.save();\n",
        },
        {"a.js:3": "a.js:1", "m.js:2": "a.js:3"},
    ),
    "object exported by name": (
        "save",
        {
            "a.ts": "const api = {\n  save() {},\n};\nexport default api;\n",
            "b.ts": "export default {\n  save() {},\n} as Api;\n",
            "m.ts": "import a from './a';\nimport b from './b';\na.save();\nb.save();\n",
        },
        {"m.ts:3": "a.ts:2", "m.ts:4": "b.ts:2"},
    ),
    "one of two exported objects": (
        "read",
        {
            "a.js": "export default ok\n  ? {\n      read() {},\n    }\n  : {\n      read() {},\n    };\n",
            "m.js": "import a from './a';\na.read();\n",
        },
        {"m.js:2": "a.js:3 a.js:6"},
    ),
    "types in callbacks": (
        "State",
        {
            "a.ts": "it('a', () => {\n  type State = 1;\n  let s: State;\n});\n"
            "it('b', () => {\n  interface State {}\n  let s: State;\n});\n",
        },
        {"a.ts:3": "a.ts:2", "a.ts:7": "a.ts:6"},
    ),
    "exports that swap names": (
        "one",
        {
            "a.js": "function one() {}\nfunction two() {}\nexport { one as two, two as one };\n",
            "m.js": "import { two } from './a';\ntwo();\n",
        },
        {"a.js:3": "a.js:1", "m.js:2": "a.js:1"},
    ),
    "class in a callback": (
        "run",
        {
            "m.js": "it('a', () => {\n  class Job {\n    run() {}\n  }\n  new Job().run();\n});\n"
            "it('b', () => {\n  const Job = make();\n  new Job().run();\n});\n",
        },
        {"m.js:5": "m.js:3", "m.js:9": ""},
    ),
}


@pytest.mark.parametrize("case", SAME_FILE)
def test_F003_AC4_same_name_in_one_file(graph_of, case):
    symbol, files, expected = SAME_FILE[case]
    found = {
        f"{r.path}:{r.line}": " ".join(sorted(f"{t.path}:{t.start}" for t in r.targets))
        for r in graph_of(files).references(symbol)
    }
    assert found == expected


def test_F003_AC5_graph_follows_edits(write):
    root = write({"a.py": "import b\n"})
    with Index(root) as index:
        index.update()
        graph = Graph(index.db)
        assert graph.dependencies("a.py").external == ["b"]
        write({"b.py": "def f(): pass\n"})
        index.update()
        assert imports(graph, "a.py") == ["b.py"]
        assert graph.dependencies("b.py").dependents == [(1, "a.py")]
        (root / "a.py").unlink()
        index.update()
        assert graph.dependencies("b.py").dependents == []


def test_F003_AC2_AC3_commands_print_the_graph(write):
    root = write(CART)
    run = CliRunner().invoke
    assert run(app, ["deps", str(root), "cart.py"]).stdout.splitlines() == [
        "cart.py imports:",
        "Used by:",
        "  main.py (direct)",
    ]
    assert run(app, ["refs", str(root), "Cart.total"]).stdout.splitlines() == [
        "Defined:",
        "  cart.py:2-3 method Cart.total",
        "Used:",
        "  main.py:7 call in run (name match only)",
    ]


@pytest.mark.parametrize(("command", "name"), [("deps", "nope.py"), ("refs", "nope")])
def test_F003_AC6_unknown_names_fail_clearly(write, command, name):
    result = CliRunner().invoke(app, [command, str(write(CART)), name])
    assert result.exit_code == 1
    assert name in result.stderr
