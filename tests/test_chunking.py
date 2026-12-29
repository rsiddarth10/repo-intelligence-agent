import os
import subprocess
import time

import pytest
from typer.testing import CliRunner

from repointel import discover
from repointel.chunking import MAX_LINES, chunk_file
from repointel.cli import app
from repointel.discover import MAX_BYTES, DiscoveryError, source_files
from repointel.programs import find_program

PYTHON = '''import os

# Adds tax.
@cached
def tax(amount):
    def helper():
        pass
    return amount


class Cart:
    """A cart."""

    def total(self):
        return 1

    @property
    async def size(self):
        return 2
'''
JAVASCRIPT = """import x from 'x';

/** Adds. */
export function add(a, b) {
  return a + b;
}

const mul = (a, b) => a * b;

export default class Cart {
  total() {
    return 1;
  }
  onClick = () => {
    return 2;
  };
}
"""
TYPESCRIPT = """export interface Item {
  price: number;
}
type Id = string;
enum Color { Red }
export abstract class Cart<T> {
  total(items: T[]): number {
    return 0;
  }
}
"""
GO = """package cart

// Cart holds items.
type Cart struct {
	items []int
}

// Total sums.
func (c *Cart) Total() int {
	return 0
}

func New() *Cart { return nil }
"""
JAVA = """package shop;

/** A cart. */
public class Cart {
    public Cart() {}

    @Override
    public int total() {
        return 1;
    }
}

interface Priced {
    int price();
}
"""


def symbols(path, source):
    parsed = chunk_file(path, source.encode())
    return {(s.qualname, s.kind, s.start, s.end) for s in parsed.symbols}


@pytest.mark.parametrize(
    ("path", "source", "expected"),
    [
        (
            "a.py",
            PYTHON,
            {
                ("tax", "function", 3, 8),
                ("tax.helper", "function", 6, 7),
                ("Cart", "class", 11, 19),
                ("Cart.total", "method", 14, 15),
                ("Cart.size", "method", 17, 19),
            },
        ),
        (
            "a.js",
            JAVASCRIPT,
            {
                ("add", "function", 3, 6),
                ("mul", "function", 8, 8),
                ("Cart", "class", 10, 17),
                ("Cart.total", "method", 11, 13),
                ("Cart.onClick", "method", 14, 16),
            },
        ),
        (
            "a.ts",
            TYPESCRIPT,
            {
                ("Item", "interface", 1, 3),
                ("Id", "type", 4, 4),
                ("Color", "enum", 5, 5),
                ("Cart", "class", 6, 10),
                ("Cart.total", "method", 7, 9),
            },
        ),
        (
            "a.go",
            GO,
            {
                ("Cart", "type", 3, 6),
                ("Cart.Total", "method", 8, 11),
                ("New", "function", 13, 13),
            },
        ),
        (
            "A.java",
            JAVA,
            {
                ("Cart", "class", 3, 11),
                ("Cart.Cart", "method", 5, 5),
                ("Cart.total", "method", 7, 10),
                ("Priced", "interface", 13, 15),
                ("Priced.price", "method", 14, 14),
            },
        ),
    ],
)
def test_F001_AC1_symbols_have_names_kinds_and_exact_lines(path, source, expected):
    assert symbols(path, source) == expected


def test_F001_AC1_trailing_comment_of_previous_code_is_not_a_doc_comment():
    assert symbols("a.py", "x = 1  # about x\ndef f():\n    pass\n") == {("f", "function", 2, 3)}


def test_F001_AC1_typescript_decorators_and_their_comments_belong_to_the_method():
    source = "class C {\n  /** Doc. */\n  @Get()\n  @Auth({\n    a: 1,\n  })\n  foo() {\n  }\n}\n"
    assert ("C.foo", "method", 2, 8) in symbols("a.ts", source)


def test_F001_AC1_decorated_field_above_is_not_part_of_the_method():
    source = (
        "class C {\n  @Input() name: string;\n  foo() {\n  }\n  /* c */ x = 1;\n  bar() {}\n}\n"
    )
    found = symbols("a.ts", source)
    assert {("C.foo", "method", 3, 4), ("C.bar", "method", 6, 6)} <= found


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("class C {\n  /** d */\n  @On('x') onX() {\n  }\n}\n", ("C.onX", "method", 2, 4)),
        ("class C {\n  /** d */\n  @A() @B()\n  onX() {\n  }\n}\n", ("C.onX", "method", 2, 5)),
        ("/** d */\ndeclare function f(): void;\n", ("f", "function", 1, 2)),
        ("/** d */\nexport declare function f(): void;\n", ("f", "function", 1, 2)),
        ("/** d */\ndeclare class K {\n}\n", ("K", "class", 1, 3)),
    ],
)
def test_F001_AC1_doc_comment_above_any_form_of_definition(source, expected):
    assert expected in symbols("a.ts", source)


def test_F001_AC1_comment_above_the_first_definition_in_a_block():
    source = "class A:\n    # About f.\n    def f(self):\n        pass\nif x:\n    # About g.\n    def g(): pass\n"
    assert symbols("a.py", source) == {
        ("A", "class", 1, 4),
        ("A.f", "method", 2, 4),
        ("g", "function", 6, 7),
    }
    parsed = chunk_file("a.py", source.encode())
    assert [s.signature for s in parsed.symbols] == ["class A", "def f(self)", "def g()"]


def test_F001_AC1_comment_at_another_indent_belongs_to_the_code_before():
    source = "def f():\n    pass\n    # end of f\ndef g():\n    pass\n"
    assert ("g", "function", 4, 5) in symbols("a.py", source)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("const Cart = class { total() {} };\n", {("Cart", "class"), ("Cart.total", "method")}),
        ("module.exports = class E { f() {} };\n", {("E", "class"), ("E.f", "method")}),
        ("module.exports = function () {};\n", {("module.exports", "function")}),
        ("module.exports = () => {};\n", {("module.exports", "function")}),
        ("module.exports = class {};\n", {("module.exports", "class")}),
        ("exports.foo = function () {};\n", {("foo", "function")}),
        ("module.exports.foo = () => 1;\n", {("foo", "function")}),
        ("Foo.prototype.bar = function () {};\n", {("Foo.bar", "method")}),
        ("export default class { f() {} }\n", {("default", "class"), ("default.f", "method")}),
        ("export default () => 1;\n", {("default", "function")}),
        ("function f() { return class G {}; }\n", {("f", "function"), ("f.G", "class")}),
        ("const B = memo(function Button() {});\n", {("Button", "function")}),
        ("app.get('/', function handler() {});\n", {("handler", "function")}),
        (
            "x({ a() {}, b: () => 1, 'c': function () {}, d: 2 });\n",
            {("a", "function"), ("b", "function"), ("c", "function")},
        ),
        (
            "class C { constructor() { this.h = () => 1; } }\n",
            {("C", "class"), ("C.constructor", "method"), ("C.h", "method")},
        ),
        ("list[0] = function () {};\nx = 1;\n", set()),
    ],
)
def test_F001_AC1_javascript_expressions_that_define_things(source, expected):
    assert {(name, kind) for name, kind, _, _ in symbols("a.js", source)} == expected


@pytest.mark.parametrize(
    ("path", "source", "name"),
    [
        ("a.go", "package a\ntype Store interface {\n\tGet(k string) int\n}\n", "Store.Get"),
        ("a.ts", "interface Store {\n  get(k: string): number;\n}\n", "Store.get"),
        ("a.ts", "abstract class Store {\n  abstract get(): number;\n}\n", "Store.get"),
        ("a.ts", "declare function get(): number;\n", "get"),
    ],
)
def test_F001_AC1_declarations_without_a_body(path, source, name):
    assert name in {found for found, _, _, _ in symbols(path, source)}


def test_F001_AC2_function_within_the_limit_stays_whole():
    body = "\n".join(f"    x{i} = {i}" for i in range(MAX_LINES - 1))
    parsed = chunk_file("a.py", f"import os\n\ndef f():\n{body}\n\ny = 1\n".encode())
    (chunk,) = [c for c in parsed.chunks if c.name == "f"]
    assert (chunk.start, chunk.end) == (3, 2 + MAX_LINES)
    assert chunk.text.startswith("def f():")
    assert chunk.text.endswith(f"x{MAX_LINES - 2} = {MAX_LINES - 2}")


def test_F001_AC2_long_function_is_split_and_parts_keep_the_name():
    body = "\n".join(f"    x{i} = {i}" for i in range(MAX_LINES * 2))
    parts = chunk_file("a.py", f"def f():\n{body}\n".encode()).chunks
    assert [(c.name, c.kind) for c in parts] == [("f", "function")] * 3
    assert [c.start for c in parts] == [1, 1 + MAX_LINES, 1 + 2 * MAX_LINES]


def test_F001_AC2_nested_function_is_not_cut_when_its_parent_is_split():
    before = "\n".join(f"    a{i} = {i}" for i in range(110))
    helper = "\n".join(f"        b{i} = {i}" for i in range(30))
    parts = chunk_file(
        "a.py", f"def outer():\n{before}\n    def helper():\n{helper}\n".encode()
    ).chunks
    assert [(c.start, c.end) for c in parts] == [(1, 111), (112, 142)]


def test_F001_AC4_pathological_files_finish_quickly():
    comments = b"// note\n" * 60_000 + b"function f() {}\n"
    nested = b"function f() {\n" * 3000 + b"}\n" * 3000
    started = time.perf_counter()
    assert chunk_file("a.js", comments).symbols[0].start == 1
    assert len(chunk_file("b.js", nested).symbols) == 3000
    assert time.perf_counter() - started < 10


BIG_CLASS = "class Big:\n    limit = 3\n" + "".join(
    f"\n    def m{i}(self):\n        return {i}\n\n    after_{i} = {i}\n" for i in range(30)
)


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("a.py", PYTHON),
        ("a.js", JAVASCRIPT),
        ("a.ts", TYPESCRIPT),
        ("a.go", GO),
        ("A.java", JAVA),
        ("big.py", BIG_CLASS),
        ("one_line.js", "function a(){} function b(){}\nlet c = 1;"),
        ("windows.py", PYTHON.replace("\n", "\r\n")),
        ("notes.md", "# Title\n\n" + "line\n" * 300),
        ("empty.py", ""),
    ],
)
def test_F001_AC3_chunks_cover_every_line_once(path, source):
    lines = [line.removesuffix("\r") for line in source.split("\n")]
    seen = []
    for chunk in chunk_file(path, source.encode()).chunks:
        assert chunk.text == "\n".join(lines[chunk.start - 1 : chunk.end])
        seen.extend(range(chunk.start, chunk.end + 1))
    assert len(seen) == len(set(seen)), "chunks overlap"
    missing = [n for n, line in enumerate(lines, 1) if line.strip() and n not in seen]
    assert missing == []


def test_F001_AC3_large_class_is_chunked_by_method():
    names = {c.name for c in chunk_file("a.py", BIG_CLASS.encode()).chunks}
    assert {"Big", "Big.m0", "Big.m29"} <= names


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("bad.py", b"def f(:\n  return ((\nclass\n"),
        ("bad.ts", b"export class { ( => \n"),
        ("latin.py", b"x = '\xe9\xff'\n"),
        ("code.rb", b"def hello\n  1\nend\n"),
        ("deep.js", b"x = " + b"(" * 3000 + b")" * 900),
    ],
)
def test_F001_AC4_unparseable_files_still_produce_chunks(path, source):
    assert chunk_file(path, source).chunks


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "ok.py").write_text("x = 1\n")
    (tmp_path / ".env").write_text("TOKEN=1\n")
    (tmp_path / ".env.example").write_text("TOKEN=\n")
    (tmp_path / "server.pem").write_text("key\n")
    (tmp_path / "package-lock.json").write_text("{}\n")
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\0\0")
    (tmp_path / "huge.txt").write_text("a\n" * MAX_BYTES)
    (tmp_path / "min.js").write_text("x=1;" * 5000)
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dep.js").write_text("x\n")
    return tmp_path


def test_F001_AC5_unwanted_files_are_skipped_without_git(repo):
    assert [path for path, _ in source_files(repo)] == [".env.example", "ok.py"]


SECRETS = [
    ".envrc", ".env-prod", ".git-credentials", "key.ppk", "secret.yaml", "secrets.json",
    "credentials.toml", "terraform.tfvars", "terraform.tfstate", "id_ed25519",
]  # fmt: skip
LOCKS = ["bun.lock", "pdm.lock", "flake.lock", "npm-shrinkwrap.json", "packages.lock.json"]
LOCKS += ["gradle.lockfile", "go.work.sum"]


@pytest.mark.parametrize("name", SECRETS + LOCKS)
def test_F001_AC5_secret_and_lock_file_names_are_skipped(tmp_path, name):
    (tmp_path / name).write_text("x\n")
    (tmp_path / "secrets.py").write_text("x = 1\n")
    assert [path for path, _ in source_files(tmp_path)] == ["secrets.py"]


HEADER = "-----BEGIN RSA PRIVATE KEY-----"
DATA = "MIIEowIBAAKCAQEAu1SU1LfVLPHCozMxH2Mo"


@pytest.mark.parametrize(
    "content",
    [
        f"{HEADER}\n{DATA}\n",
        f"{HEADER}\r\n{DATA}\r\n",
        f"-----BEGIN PRIVATE KEY-----\n{DATA}\n",
        f"{HEADER}\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,00\n\n{DATA}\n",
        f'{{"private_key": "{HEADER}\\n{DATA}\\n"}}\n',
        f'"{{\\"private_key\\": \\"{HEADER}\\\\n{DATA}\\"}}"\n',
        f'KEY = """{HEADER}\n{DATA}\n"""\n',
        f'KEY = "{HEADER}\\n" +\n  "{DATA}"\n',
    ],
)
def test_F001_AC5_private_keys_are_recognised_by_content(tmp_path, content):
    (tmp_path / "config.json").write_text(content)
    (tmp_path / "check.py").write_text(f"ok = text.startswith('{HEADER}') and valid\n")
    assert [path for path, _ in source_files(tmp_path)] == ["check.py"]


@pytest.mark.parametrize(
    "filler",
    ["a: " * 50_000 + "!", "a: v \n\n" * 20_000 + "!", " " * 100_000 + "!", "\\n" * 50_000 + "!",
     "a: \\n" * 20_000 + "!", HEADER * 2_000],
)  # fmt: skip
def test_F001_AC5_key_detection_is_fast_on_hostile_files(filler):
    started = time.perf_counter()
    assert not discover.PRIVATE_KEY.search(f"{HEADER}\n{filler}".encode())
    assert time.perf_counter() - started < 2


def test_F001_AC5_a_program_in_the_repository_is_never_run_as_git(tmp_path, monkeypatch):
    filename = "git.exe" if os.name == "nt" else "git"
    installed, repository = tmp_path / "bin", tmp_path / "repo"
    for folder in (installed, repository):
        folder.mkdir()
        (folder / filename).write_text("")
        (folder / filename).chmod(0o755)
    monkeypatch.chdir(repository)
    monkeypatch.setenv("PATH", os.pathsep.join(["", ".", str(repository), str(installed)]))
    assert find_program("git") == str(installed / filename)
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(repository)]))
    assert find_program("git") is None


def test_F001_AC5_git_failure_stops_instead_of_exposing_ignored_files(repo):
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / ".git" / "config").write_text("[broken\n")
    with pytest.raises(DiscoveryError, match="git could not list"):
        list(source_files(repo))
    result = CliRunner().invoke(app, ["chunks", str(repo)])
    assert result.exit_code == 1
    assert "git could not list" in result.stderr


def test_F001_AC5_missing_git_stops_only_for_git_repositories(repo, monkeypatch):
    monkeypatch.setattr(discover, "find_program", lambda name: None)
    assert [path for path, _ in source_files(repo)] == [".env.example", "ok.py"]
    (repo / ".git").mkdir()
    with pytest.raises(DiscoveryError, match="not installed"):
        list(source_files(repo))


def test_F001_AC5_gitignored_files_are_skipped(repo):
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / ".gitignore").write_text("ignored.py\n")
    (repo / "ignored.py").write_text("x = 1\n")
    found = [path for path, _ in source_files(repo)]
    assert found == [".env.example", ".gitignore", "ok.py"]


def test_F001_AC5_symbolic_links_are_skipped(repo, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "private.py").write_text("secret = 1\n")
    try:
        (repo / "link.py").symlink_to(outside / "private.py")
        (repo / "linked").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this account can't create symbolic links")
    assert [path for path, _ in source_files(repo)] == [".env.example", "ok.py"]


def test_F001_AC6_chunks_command_prints_locations(tmp_path):
    (tmp_path / "a.py").write_text("import os\n\ndef f():\n    pass\n")
    result = CliRunner().invoke(app, ["chunks", str(tmp_path)])
    assert result.exit_code == 0
    assert result.stdout.splitlines() == ["a.py:1-1 module", "a.py:3-4 function f"]


def test_F001_AC6_chunks_command_rejects_a_missing_folder(tmp_path):
    result = CliRunner().invoke(app, ["chunks", str(tmp_path / "nope")])
    assert result.exit_code == 1
    assert "is not a folder" in result.stderr
