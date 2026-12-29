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
    assert found == {"uses_a.py": True, "uses_both.py": False, "unknown.py": False}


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
        "  main.py:7 call in run",
    ]


@pytest.mark.parametrize(("command", "name"), [("deps", "nope.py"), ("refs", "nope")])
def test_F003_AC6_unknown_names_fail_clearly(write, command, name):
    result = CliRunner().invoke(app, [command, str(write(CART)), name])
    assert result.exit_code == 1
    assert name in result.stderr
