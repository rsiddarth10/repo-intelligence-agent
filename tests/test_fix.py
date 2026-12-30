import dataclasses
import inspect
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx2
import pytest
from typer.testing import CliRunner

from conftest import call, text
from repointel import cli
from repointel.changes import ChangeTools, is_test
from repointel.fix import Fix, Verification
from repointel.github import GitHub, GitHubError, Issue, Repo, fetch, run_git
from repointel.index import Index
from repointel.pull_request import base_branch, open_pull_request
from repointel.tools import ToolError
from repointel.workspace import Run, Workspace

run = CliRunner().invoke

BUGGY = "def total(items):\n    return sum(items[1:])\n"
FIXED = "def total(items):\n    return sum(items)\n"
NEW_TEST = "from cart import total\n\nassert total([1, 2]) == 3\n"
RUN_TESTS = f'"{sys.executable}" {{tests}}'

EXPLAIN = [
    (call("read_file", path="cart.py", start=1, end=2),),
    (text("Skips the first item (`cart.py:2`)."),),
]
EDIT = call("edit_file", path="cart.py", old_text="items[1:]", new_text="items")
ADD_TEST = call("create_file", path="test_cart.py", content=NEW_TEST)


@pytest.fixture
def repo(write):
    return write({"cart.py": BUGGY, ".env": "TOKEN=1\n"})


@pytest.fixture
def fix(repo, claude, monkeypatch):
    """Run the fix command after scripting Claude's turns."""
    monkeypatch.setattr(cli, "connect", lambda: claude.client)
    monkeypatch.setenv("PYTHONPATH", "")

    def _fix(*turns, arguments=()):
        for blocks in [*EXPLAIN, *turns]:
            claude.then(*blocks)
        return run(cli.app, ["fix", str(repo), "Total is wrong", "--no-vectors", *arguments])

    _fix.repo = repo
    return _fix


def snapshot(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_F007_AC1_missing_part_is_requested_once(fix, claude):
    result = fix((EDIT,), (text("Done."),), (ADD_TEST,), (text("With a test."),))
    assert result.exit_code == 0, result.output
    assert "no test yet" in claude.requests[4]["messages"][-1]["content"]
    assert "+assert total([1, 2]) == 3" in result.stdout


@pytest.mark.parametrize(
    ("edit", "message"), [(EDIT, "no test"), (ADD_TEST, "no change to the source code")]
)
def test_F007_AC1_still_missing_part_fails(fix, edit, message):
    result = fix((edit,), (text("Done."),), (text("No."),))
    assert result.exit_code == 1
    assert message in result.stderr


def test_F007_AC1_edits_without_effect_are_not_a_change(fix, claude):
    same = call("edit_file", path="cart.py", old_text="items[1:]", new_text="items[1:]")
    undo = call("edit_file", path="cart.py", old_text="sum(items)", new_text="sum(items[1:])")
    result = fix((same, ADD_TEST), (text("Done."),), (EDIT,), (undo,), (text("Done."),))
    assert "no change to the source code yet" in claude.requests[4]["messages"][-1]["content"]
    assert result.exit_code == 1
    assert "no change to the source code" in result.stderr


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/helpers.py", True), ("test_a.py", True), ("a_test.go", True), ("a.test.ts", True),
        ("src/__tests__/a.js", True), ("src/test/java/A.java", True), ("CartTest.java", True),
        ("latest.py", False), ("src/contest.py", False), ("attest/a.py", False),
    ],
)  # fmt: skip
def test_F007_AC1_test_files_are_recognised(path, expected):
    assert is_test(path) is expected


def test_F007_AC2_files_are_untouched_and_the_patch_applies(fix, repo, tmp_path):
    before = snapshot(repo)
    patch = tmp_path / "fix.patch"
    result = fix((EDIT, ADD_TEST), (text("Done."),), arguments=["-o", str(patch)])
    assert result.exit_code == 0, result.output
    assert snapshot(repo) == before
    subprocess.run(["git", "apply", str(patch)], cwd=repo, check=True)
    assert (repo / "cart.py").read_text() == FIXED
    assert (repo / "test_cart.py").read_text() == NEW_TEST


@pytest.mark.parametrize("attributes", [None, "* text=auto\n"])
@pytest.mark.parametrize(
    "original", [b"a = 1\r\nb = 2\r\nc = 3\r\n", b"a = 1\nb = 2", b"\xef\xbb\xbfb = 2\n"]
)
def test_F007_AC2_patch_keeps_line_endings_and_missing_final_newline(
    tmp_path, original, attributes
):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_bytes(original)
    if attributes:
        (root / ".gitattributes").write_text(attributes)
    with Index(root) as index, Workspace(root) as workspace:
        index.update()
        tools = ChangeTools(index)
        tools.editing = True
        tools.run("edit_file", {"path": "a.py", "old_text": "b = 2", "new_text": "b = 3\nd = 4"})
        workspace.apply(tools.changes())
        patch = workspace.patch()
        assert patch == workspace.patch()
    newline = b"\r\n" if b"\r\n" in original else b"\n"
    (tmp_path / "p").write_text(patch, encoding="utf-8", newline="")
    subprocess.run(
        ["git", "-c", "core.autocrlf=false", "apply", str(tmp_path / "p")], cwd=root, check=True
    )
    assert (root / "a.py").read_bytes() == original.replace(b"b = 2", b"b = 3" + newline + b"d = 4")


@pytest.fixture
def tools(repo):
    (repo / ".github").mkdir()
    (repo / ".github" / "ci.yml").write_text("on: push\n")
    (repo / "big.bin").write_bytes(b"\0")
    with Index(repo) as index:
        index.update()
        tools = ChangeTools(index)
        tools.editing = True
        yield tools


@pytest.mark.parametrize(
    "path",
    [
        "aux.py", "tests/CON.py", "NUL.txt", "com1", "tests/x.", "x./a.py", "a" * 201,
        ".env", "config/.env", ".git/hooks/pre-commit", ".github/ci.yml", ".github/new.yml",
        "../out.py", "/tmp/x.py", "C:/x.py", "a b.py", "a;rm.py", "$(x).py", "-x.py", "a/../b.py",
        "node_modules/x.js", "id_rsa", "",
    ],
)  # fmt: skip
def test_F007_AC3_unsafe_paths_are_refused(tools, path):
    with pytest.raises(ToolError, match="can't be changed"):
        tools.run("create_file", {"path": path, "content": "x"})
    with pytest.raises(ToolError, match="can't be changed"):
        tools.run("edit_file", {"path": path, "old_text": "on", "new_text": "off"})


def test_F007_AC3_hidden_and_existing_files_are_not_overwritten(tools):
    for path in ("cart.py", "big.bin"):
        with pytest.raises(ToolError, match="already exists"):
            tools.run("create_file", {"path": path, "content": "x"})


def test_F007_AC2_patch_for_a_subfolder_of_a_repository(fix, repo, tmp_path):
    top = repo.parent
    subprocess.run(["git", "init", "-q", str(top)], check=True)
    patch = tmp_path / "p"
    for folder in (top, repo):
        (repo / "cart.py").write_text(BUGGY)
        (repo / "test_cart.py").unlink(missing_ok=True)
        fix((EDIT, ADD_TEST), (text("Done."),), arguments=["-o", str(patch)])
        subprocess.run(["git", "apply", str(patch)], cwd=folder, check=True)
        assert (repo / "cart.py").read_text() == FIXED
        assert (repo / "test_cart.py").read_text() == NEW_TEST


@pytest.mark.parametrize("attribute", ["-diff", "binary", "working-tree-encoding=UTF-16"])
def test_F007_AC2_attributes_dont_make_the_patch_unusable(fix, repo, tmp_path, attribute):
    (repo / ".gitattributes").write_text(f"*.py {attribute}\n")
    patch = tmp_path / "fix.patch"
    result = fix((EDIT, ADD_TEST), (text("Done."),), arguments=["-o", str(patch)])
    assert result.exit_code == 0, result.output
    subprocess.run(["git", "apply", str(patch)], cwd=repo, check=True)
    assert (repo / "cart.py").read_text() == FIXED
    assert (repo / "test_cart.py").read_text() == NEW_TEST


def test_F007_AC2_windows_line_breaks_from_claude_are_not_doubled(write):
    root = write({"unix.py": "a = 1\nb = 2\n"})
    (root / "windows.py").write_bytes(b"a = 1\r\nb = 2\r\n")
    with Index(root) as index:
        index.update()
        tools = ChangeTools(index)
        tools.editing = True
        for path in ("unix.py", "windows.py"):
            edit = {"old_text": "1\r\nb", "new_text": "1\r\nc = 3\r\nb"}
            tools.run("edit_file", {"path": path, **edit})
        tools.run("create_file", {"path": "new.py", "content": "x\r\n"})
        assert tools.changes() == {
            "new.py": b"x\n",
            "unix.py": b"a = 1\nc = 3\nb = 2\n",
            "windows.py": b"a = 1\r\nc = 3\r\nb = 2\r\n",
        }


def test_F007_AC2_links_made_by_the_setup_are_not_written_through(repo, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.py").write_text("mine\n")
    with Workspace(repo) as workspace:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(outside), str(workspace.folder / "tests"))
        else:
            (workspace.folder / "tests").symlink_to(outside)
            (workspace.folder / "file.py").symlink_to(outside / "a.py")
        assert workspace.set_up("exit 0").passed
        for path in ("tests/a.py", "tests/new/b.py"):
            with pytest.raises(OSError, match="leads out of the copy"):
                workspace.apply({path: b"x\n"})
        workspace.apply({"file.py": b"x\n"})
        workspace.apply({})
    assert [(p.name, p.read_text()) for p in outside.iterdir()] == [("a.py", "mine\n")]


@pytest.mark.parametrize("name", ["folder", "_original"])
def test_F007_AC2_a_link_in_place_of_the_copy_is_not_followed(repo, tmp_path, name):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.py").write_text("mine\n")
    with Workspace(repo) as workspace:
        replaced = getattr(workspace, name)
        replaced.rename(replaced.parent / "moved")
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(outside), str(replaced))
        else:
            replaced.symlink_to(outside)
        with pytest.raises(OSError, match="with a link"):
            workspace.apply({})
        workspace.run = lambda *_: Run(True, "")
        with pytest.raises(OSError, match="with a link"):
            workspace.set_up("x")
    assert [(p.name, p.read_text()) for p in outside.iterdir()] == [("a.py", "mine\n")]
    assert not workspace.folder.parent.exists()


def test_F007_AC2_closing_removes_all_it_can(repo, monkeypatch):
    with Workspace(repo) as workspace:
        unlink = os.unlink

        def stuck(path, **options):
            if os.path.basename(path) == "cart.py":
                raise PermissionError("in use")
            unlink(path, **options)

        monkeypatch.setattr(os, "unlink", stuck)
    left = [p.name for p in workspace.folder.parent.rglob("*") if p.is_file()]
    monkeypatch.undo()
    workspace.close()
    assert set(left) == {"cart.py"}
    assert not workspace.folder.parent.exists()


def test_F007_AC2_each_proposal_starts_from_the_original(repo):
    with Workspace(repo) as workspace:
        workspace.apply({"cart.py": b"x\n", "new/a.py": b"y\n"})
        assert (workspace.folder / "new" / "a.py").exists()
        workspace.apply({})
        assert (workspace.folder / "cart.py").read_text() == BUGGY
        assert not (workspace.folder / "new" / "a.py").exists()
        assert workspace.patch() == ""


def test_F007_AC2_git_settings_of_the_user_dont_change_the_patch(repo, tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.write_text(
        "[diff]\n\texternal = false\n\tnoprefix = true\n\tmnemonicPrefix = true\n[color]\n\tui = always\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    with Workspace(repo) as workspace:
        workspace.apply({"cart.py": FIXED.encode()})
        patch = workspace.patch()
    assert patch.startswith("diff --git a/cart.py b/cart.py\n")
    assert "\n--- a/cart.py\n+++ b/cart.py\n" in patch


def test_F007_AC3_links_are_not_copied(repo, tmp_path):
    (tmp_path / "outside.py").write_text("private\n")
    try:
        (repo / "link.py").symlink_to(tmp_path / "outside.py")
    except OSError:
        pytest.skip("links need extra rights on Windows")
    with Workspace(repo) as workspace:
        assert not (workspace.folder / "link.py").exists()


def test_F007_AC3_files_that_cant_be_edited_safely_are_refused(write):
    root = write({"a.py": "x = 1\n", "hidden.py": "x = 1\n", ".gitignore": "hidden.py\n"})
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "mixed.py").write_bytes(b"x = 1\r\ny = 2\n")
    (root / "latin.py").write_bytes(b"x = '\xe9'\n")
    with Index(root) as index:
        index.update()
        tools = ChangeTools(index)
        tools.editing = True
        for path, message in [
            ("hidden.py", "not an indexed file"),
            ("mixed.py", "mixes line endings"),
            ("latin.py", "not UTF-8"),
        ]:
            with pytest.raises(ToolError, match=message):
                tools.run("edit_file", {"path": path, "old_text": "x", "new_text": "z"})
        with pytest.raises(ToolError, match="too large"):
            tools.run("create_file", {"path": "big.py", "content": "x" * 200_001})
        assert tools.changes() == {}


def test_F007_AC3_names_that_differ_only_in_case_are_refused(tools):
    tools.run("create_file", {"path": "tests/test_a.py", "content": "x"})
    for path in ("Cart.py", "tests/Test_a.py", "Tests/test_b.py"):
        with pytest.raises(ToolError, match=r"only in case|already exists"):
            tools.run("create_file", {"path": path, "content": "x"})
    tools.run("create_file", {"path": "tests/test_b.py", "content": "x"})
    assert list(tools.changes()) == ["tests/test_a.py", "tests/test_b.py"]


@pytest.mark.parametrize("content", ["a\0b", "a\ud800b"])
def test_F007_AC3_content_that_is_not_text_is_refused(tools, content):
    with pytest.raises(ToolError, match="don't belong in a text file"):
        tools.run("create_file", {"path": "new.py", "content": content})
    assert tools.changes() == {}


@pytest.mark.skipif(sys.platform != "win32", reason="junctions exist only on Windows")
def test_F007_AC3_junctions_are_not_followed(tools, repo, tmp_path):
    import _winapi

    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "a.py").write_text("private\n")
    (repo / "real").mkdir()
    _winapi.CreateJunction(str(tmp_path / "outside"), str(repo / "out"))
    _winapi.CreateJunction(str(repo / "real"), str(repo / "inside"))
    for path in ("out/new.py", "inside/new.py"):
        with pytest.raises(ToolError, match="can't be changed"):
            tools.run("create_file", {"path": path, "content": "x"})
    with Workspace(repo) as workspace:
        assert not (workspace.folder / "out").exists()


def test_F007_AC3_ignored_and_impossible_files_are_not_created(tools):
    subprocess.run(["git", "init", "-q", str(tools.index.root)], check=True)
    (tools.index.root / ".gitignore").write_text("*.log\nprivate/\n")
    for path in ("a.log", "private/a.py"):
        with pytest.raises(ToolError, match="ignores it"):
            tools.run("create_file", {"path": path, "content": "x"})
    tools.run("create_file", {"path": "new/a.py", "content": "x"})
    for path in ("cart.py/a.py", "new/a.py/b/c.py", "new"):
        with pytest.raises(ToolError, match="share a name"):
            tools.run("create_file", {"path": path, "content": "x"})


def test_F007_AC3_edits_need_one_exact_match_and_are_visible_afterwards(tools):
    edit = {"path": "cart.py", "old_text": "items", "new_text": "x"}
    with pytest.raises(ToolError, match="occurs 2 times"):
        tools.run("edit_file", edit)
    with pytest.raises(ToolError, match="occurs 0 times"):
        tools.run("edit_file", {**edit, "old_text": "nope"})
    shown = tools.run("edit_file", {**edit, "old_text": "items[1:]", "new_text": "items"})
    assert "2\t    return sum(items)" in shown
    assert "sum(items)" in tools.run("read_file", {"path": "cart.py", "start": 1, "end": 2})


def test_F007_AC3_no_edits_before_the_cause_is_explained(tools):
    tools.editing = False
    with pytest.raises(ToolError, match="Explain the cause first"):
        tools.run("create_file", {"path": "a.py", "content": "x"})


def test_F007_AC4_nothing_runs_without_a_test_command(fix, monkeypatch):
    monkeypatch.setattr(Workspace, "run", lambda *_: pytest.fail("ran a command"))
    result = fix((EDIT, ADD_TEST), (text("Done."),))
    assert result.exit_code == 0, result.output
    assert "NOT VERIFIED: the tests were not run" in result.stdout


def test_F007_AC4_commands_run_in_the_copy_without_credentials(repo, monkeypatch):
    for name in (
        "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "GITHUB_TOKEN", "GH_TOKEN",
        "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN",
    ):  # fmt: skip
        monkeypatch.setenv(name, "hunter2")
    monkeypatch.delenv("CI", raising=False)
    script = (
        "import os; print(os.getcwd()); print('hunter2' in os.environ.values(), os.environ['CI'])"
    )
    with Workspace(repo) as workspace:
        done = workspace.run(f'"{sys.executable}" -c "{script}"')
        where, leaked = done.output.splitlines()
        assert os.path.samefile(where, workspace.folder)
        assert leaked == "False 1"
        folder = workspace.folder
    assert not folder.exists()


def test_F007_AC4_only_the_end_of_long_output_is_kept(repo):
    with Workspace(repo) as workspace:
        done = workspace.run(f"\"{sys.executable}\" -c \"print('x' * 50000 + 'end')\"")
    assert done.passed
    assert done.output.endswith("xend")
    assert len(done.output) <= 6000


def test_F007_AC4_setup_command_runs_first_and_must_succeed(fix, claude):
    prepare = f"\"{sys.executable}\" -c \"open('ready', 'w').close()\""
    needs_it = f'"{sys.executable}" -c "open(\'ready\')" && {RUN_TESTS}'
    arguments = ["--test-command", needs_it, "--setup-command"]
    result = fix((EDIT, ADD_TEST), (text("Done."),), arguments=[*arguments, prepare])
    assert result.exit_code == 0, result.output
    asked = len(claude.requests)
    result = fix(arguments=[*arguments, "exit 3"])
    assert result.exit_code == 1
    assert "The setup command failed" in result.stderr
    assert len(claude.requests) == asked


@pytest.mark.parametrize("value", [None, "en_US.UTF-8"])
def test_F007_AC4_the_users_language_setting_is_kept(repo, monkeypatch, value):
    monkeypatch.delenv("LC_ALL", raising=False)
    if value:
        monkeypatch.setenv("LC_ALL", value)
    with Workspace(repo) as workspace:
        script = "import os; print(os.environ.get('LC_ALL'))"
        assert workspace.run(f'"{sys.executable}" -c "{script}"').output == str(value)


def test_F007_AC4_default_time_limit_is_ten_minutes():
    assert inspect.signature(Workspace.run).parameters["time_limit"].default == 600


def test_F007_AC4_empty_test_command_is_refused(fix, claude):
    result = fix(arguments=["--test-command", " "])
    assert result.exit_code == 1
    assert "--test-command is empty" in result.stderr
    assert claude.requests == []


def test_F007_AC4_git_hook_variables_dont_reach_the_command(repo, monkeypatch):
    monkeypatch.setenv("GIT_DIR", str(repo / "elsewhere"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(repo / "index"))
    before = snapshot(repo)
    with Workspace(repo) as workspace:
        done = workspace.run("git rev-parse --show-toplevel")
        assert done.passed, done.output
        assert os.path.samefile(done.output, workspace.folder)
    assert snapshot(repo) == before


def test_F007_AC4_time_limit_stops_child_processes_too(repo):
    marker = repo.parent / "late.txt"
    child = f"import time; time.sleep(4); open(r'{marker}', 'w').close()"
    (repo / "slow.py").write_text(
        f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', {child!r}])\ntime.sleep(30)\n"
    )
    with Workspace(repo) as workspace:
        done = workspace.run(f'"{sys.executable}" slow.py', time_limit=2)
    assert not done.passed
    assert "stopped after 2 seconds" in done.output
    time.sleep(3)
    assert not marker.exists()


def test_F007_AC5_verified_when_tests_fail_before_and_pass_after(fix):
    result = fix((EDIT, ADD_TEST), (text("Done."),), arguments=["--test-command", RUN_TESTS])
    assert result.exit_code == 0, result.output
    assert "fails without the fix and passes with it" in result.stdout


GOLDEN_TEST = """\
import pathlib
from cart import total

golden = pathlib.Path("total.golden")
known = golden.exists()
if not known:
    golden.write_text(str(total([1, 2])))
assert known
assert golden.read_text() == str(total([1, 2]))
"""


def test_F007_AC5_files_left_by_the_first_run_prove_nothing(fix):
    useless = call("edit_file", path="cart.py", old_text="items[1:]", new_text="list(items[1:])")
    golden = call("create_file", path="test_cart.py", content=GOLDEN_TEST)
    result = fix(
        (useless, golden), (text("1"),), (text("2"),), (text("3"),),
        arguments=["--test-command", RUN_TESTS],
    )  # fmt: skip
    assert result.exit_code == 1
    assert "NOT VERIFIED" in result.stdout


def test_F007_AC5_every_run_starts_from_the_same_files(repo, tmp_path):
    (repo / "keep").mkdir()
    (repo / "keep" / "a.txt").write_text("a")
    script = tmp_path / "mess.py"
    script.write_text(
        "import os, pathlib, shutil, subprocess\n"
        "pathlib.Path('cart.py').write_text('changed')\n"
        "pathlib.Path('left').mkdir()\n"
        "pathlib.Path('left/x').write_text('x')\n"
        "os.chmod('left/x', 0o400)\n"
        "shutil.rmtree('keep')\n"
        "pathlib.Path('keep').write_text('now a file')\n"
        "subprocess.run(['git', 'add', '--all'], check=True)\n"
    )
    with Workspace(repo) as workspace:
        assert workspace.set_up(f"\"{sys.executable}\" -c \"open('ready', 'w').close()\"").passed
        before = snapshot(workspace.folder)
        done = workspace.run(f'"{sys.executable}" "{script}"')
        assert done.passed, done.output
        assert snapshot(workspace.folder) != before
        workspace.apply({})
        assert snapshot(workspace.folder) == before
        assert (workspace.folder / "ready").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="junctions exist only on Windows")
def test_F007_AC5_junctions_made_by_the_setup_survive(repo, tmp_path):
    make = "import _winapi, os; os.mkdir('store'); _winapi.CreateJunction(os.path.abspath('store'), 'link')"
    with Workspace(repo) as workspace:
        assert workspace.set_up(f'"{sys.executable}" -c "{make}"').passed
        (workspace.folder / "link").rmdir()
        (workspace.folder / "store" / "x").write_text("x")
        workspace.apply({})
        assert os.path.samefile(workspace.folder / "link", workspace.folder / "store")
        assert list((workspace.folder / "store").iterdir()) == []


def test_F007_AC5_read_only_files_can_be_changed(fix, repo):
    (repo / "cart.py").chmod(0o444)
    result = fix((EDIT, ADD_TEST), (text("Done."),), arguments=["--test-command", RUN_TESTS])
    (repo / "cart.py").chmod(0o644)
    assert result.exit_code == 0, result.output
    assert "Verified" in result.stdout
    assert (repo / "cart.py").read_text() == BUGGY


def test_F007_AC5_read_only_folders_are_reset(repo):
    make = "import os; os.makedirs('a/b'); open('a/b/c', 'w').close(); [os.chmod(p, 0o500) for p in ('a/b', 'a')]"
    with Workspace(repo) as workspace:
        assert workspace.run(f'"{sys.executable}" -c "{make}"').passed
        workspace.apply({})
        assert not (workspace.folder / "a").exists()
        assert workspace.run(f'"{sys.executable}" -c "{make}"').passed
    assert not workspace.folder.parent.exists()


def test_F007_AC5_tests_that_could_not_finish_are_reported(fix, monkeypatch):
    def broken(*_):
        raise OSError("file in use")

    monkeypatch.setattr("repointel.fix.verify", broken)
    result = fix((EDIT, ADD_TEST), (text("Done."),), arguments=["--test-command", RUN_TESTS])
    assert result.exit_code == 1
    assert "NOT VERIFIED: the tests did not finish" in result.stdout
    assert "diff --git a/cart.py" in result.stdout
    assert "file in use" in result.stderr


def test_F007_AC5_proposal_survives_an_error_during_the_correction(fix, claude, tmp_path):
    wrong = call("edit_file", path="cart.py", old_text="items[1:]", new_text="items[2:]")
    more = call("edit_file", path="cart.py", old_text="items[2:]", new_text="items[3:]")
    patch = tmp_path / "p"
    for blocks in [*EXPLAIN, (wrong, ADD_TEST), (text("First try."),), (more,)]:
        claude.then(*blocks)
    claude.then(text("cut"), stop="max_tokens")
    # The fixture scripts its own explanation first, so run the command directly.
    arguments = ["--no-vectors", "--test-command", RUN_TESTS, "-o", str(patch)]
    result = run(cli.app, ["fix", str(fix.repo), "Total is wrong", *arguments])
    assert result.exit_code == 1
    for part in ("Skips the first item", "First try.", "NOT VERIFIED", "AssertionError"):
        assert part in result.stdout
    assert "Error:" in result.stderr
    assert "items[2:]" in patch.read_text()
    assert "items[3:]" not in patch.read_text()


def test_F007_AC5_cause_survives_an_error_while_writing_the_fix(fix, claude, tmp_path):
    for blocks in EXPLAIN:
        claude.then(*blocks)
    claude.then(text("cut"), stop="max_tokens")
    patch = tmp_path / "p"
    result = run(cli.app, ["fix", str(fix.repo), "Wrong", "--no-vectors", "-o", str(patch)])
    assert result.exit_code == 1
    assert "Skips the first item" in result.stdout
    assert "Proposed fix" not in result.stdout
    assert "Error:" in result.stderr
    assert not patch.exists()


def test_F007_AC5_claude_sees_the_failure_and_corrects_it(fix, claude):
    useless = call("create_file", path="test_cart.py", content="print('fine')\n")
    better = call("edit_file", path="test_cart.py", old_text="print('fine')\n", new_text=NEW_TEST)
    result = fix(
        (EDIT, useless), (text("Done."),), (better,), (text("Better."),),
        arguments=["--test-command", RUN_TESTS],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    message = claude.requests[4]["messages"][-1]["content"]
    assert "don't show the bug" in message
    assert "fine" in message


def test_F007_AC5_unproven_fix_is_reported_after_two_corrections(fix, claude):
    wrong = call("edit_file", path="cart.py", old_text="items[1:]", new_text="items[2:]")
    result = fix(
        (wrong, ADD_TEST), (text("1"),), (text("2"),), (text("3"),),
        arguments=["--test-command", RUN_TESTS, "--json"],
    )  # fmt: skip
    assert result.exit_code == 1
    report = json.loads(result.stdout)
    assert report["verified"] is False
    assert "fails with your tests and your fix" in report["verification"]["problem"]
    assert "AssertionError" in report["verification"]["output"]
    assert not claude.script


def test_F007_AC6_already_failing_command_stops_before_claude(fix, claude):
    result = fix(arguments=["--test-command", f'"{sys.executable}" -c "raise SystemExit(3)"'])
    assert result.exit_code == 1
    assert "already fails on the unchanged code" in result.stderr
    assert claude.requests == []


VERIFICATION = Verification("pytest", None, "")


@pytest.fixture
def published(tmp_path, monkeypatch, repo):
    """A bare repository standing in for GitHub, and a client for its API."""
    bare = tmp_path / "bare.git"
    for name in ("GIT_AUTHOR", "GIT_COMMITTER"):
        monkeypatch.setenv(f"{name}_NAME", "t")
        monkeypatch.setenv(f"{name}_EMAIL", "t@example.com")

    def git(*arguments, cwd=repo):
        done = subprocess.run(["git", *arguments], cwd=cwd, check=True, capture_output=True)
        return done.stdout.decode()

    git("init", "-q", "-b", "main")
    git("add", "cart.py")
    git("commit", "-qm", "one")
    git("clone", "-q", "--bare", str(repo), str(bare))
    monkeypatch.setattr(Repo, "clone_url", property(lambda self: bare.as_uri()))
    sent = []

    def respond(request):
        if request.method == "POST":
            sent.append(json.loads(request.content))
            return httpx2.Response(201, json={"html_url": "https://github.com/octo/shop/pull/1"})
        if request.url.path.endswith("/branches/v1.0"):
            return httpx2.Response(404, json={})
        return httpx2.Response(200, json={"default_branch": "main"})

    client = GitHub("token", transport=httpx2.MockTransport(respond))
    return lambda *arguments: git(*arguments, cwd=bare), client, sent


def make_fix(
    verification=VERIFICATION,
    description="Ask @octocat, see #12, closes GH-12 and https://github.com/o/r/issues/12.",
):
    from repointel.evidence import CheckedAnswer

    changes = {"cart.py": FIXED.encode(), "tests/test_cart.py": NEW_TEST.encode()}
    return Fix(CheckedAnswer("Skips one, says @ann."), description, changes, "", verification)


def test_F007_AC7_pull_request_has_one_commit_and_an_explanation(published):
    git, client, sent = published
    shop = Repo("octo", "shop")
    folder = fetch(shop)
    url = open_pull_request(client, shop, folder, "main", make_fix(), "Fix @total", 7, None)
    assert url == "https://github.com/octo/shop/pull/1"
    (request,) = sent
    assert request["draft"] is True
    assert request["base"] == "main"
    assert git("rev-list", "--count", f"main..{request['head']}").strip() == "1"
    assert git("show", f"{request['head']}:cart.py") == FIXED
    assert "test_cart.py" in git("show", "--stat", request["head"])
    assert request["body"].rstrip().endswith("Fixes #7")
    assert "`pytest` failed with only the new tests, and passed with the fix" in request["body"]
    assert "octocat, see" in request["body"]
    assert "## Cause\nSkips one, says @\u200bann." in request["body"]
    worktrees = subprocess.run(["git", "worktree", "list"], cwd=folder, capture_output=True)
    assert len(worktrees.stdout.splitlines()) == 1
    for harmful in ("@octocat", "#12", "GH-12", "issues/12"):
        assert harmful not in request["body"]
    assert "@total" not in request["title"]
    assert git("show", "main:cart.py") == BUGGY


def test_F007_AC7_ignored_folders_and_strict_line_endings(published, tmp_path, monkeypatch):
    git, client, _ = published
    shop = Repo("octo", "shop")
    clone = tmp_path / "clone"
    git("clone", "-q", ".", str(clone))
    (clone / ".gitignore").write_text("gen/\n")
    (clone / "gen").mkdir()
    (clone / "gen" / "cart.py").write_text(BUGGY)
    for arguments in (["add", "-f", "."], ["commit", "-qm", "two"], ["push", "-q"]):
        subprocess.run(["git", *arguments], cwd=clone, check=True)
    config = tmp_path / "config"
    config.write_text("[core]\n\tautocrlf = true\n\tsafecrlf = true\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    changes = {"gen/cart.py": FIXED.encode(), "test_cart.py": NEW_TEST.encode()}
    proposal = dataclasses.replace(make_fix(), changes=changes)
    open_pull_request(client, shop, fetch(shop), "main", proposal, "t", None, None)
    (branch,) = [name for name in git("branch").split() if name.startswith("repointel/")]
    assert git("show", f"{branch}:gen/cart.py") == FIXED


def test_F007_AC7_only_the_push_gets_the_token(published, monkeypatch):
    _, client, _ = published
    shop = Repo("octo", "shop")
    folder = fetch(shop)
    tokens = {}

    def record(where, name, *arguments, token=None, **options):
        tokens[name] = token
        return run_git(where, name, *arguments, token=token, **options)

    monkeypatch.setattr("repointel.pull_request.run_git", record)
    open_pull_request(client, shop, folder, "main", make_fix(), "t", None, "hunter2")
    assert tokens.pop("push") == "hunter2"
    assert set(tokens.values()) == {None}


def test_F007_AC7_failures_say_what_was_already_done(published, tmp_path, monkeypatch):
    git, _, _ = published
    shop = Repo("octo", "shop")
    folder = fetch(shop)
    refusing = GitHub(
        "token", transport=httpx2.MockTransport(lambda _: httpx2.Response(422, json={}))
    )
    with pytest.raises(GitHubError, match=r"branch repointel/fix-\w+ was pushed, but .*422"):
        open_pull_request(refusing, shop, folder, "main", make_fix(), "t", None, None)
    assert "repointel/fix-" in git("branch")
    gone = (tmp_path / "gone").as_uri()
    monkeypatch.setattr(Repo, "clone_url", property(lambda self: gone))
    with pytest.raises(GitHubError, match="could not be pushed to octo/shop"):
        open_pull_request(refusing, shop, folder, "main", make_fix(), "t", None, None)


def test_F007_AC7_needs_a_verified_fix_and_a_branch(published):
    git, client, sent = published
    shop = Repo("octo", "shop")
    folder = fetch(shop)
    for verification in (None, Verification("pytest", "fails", "")):
        with pytest.raises(GitHubError, match="Only a verified fix"):
            open_pull_request(client, shop, folder, "main", make_fix(verification), "t", None, None)
    with pytest.raises(GitHubError, match="needs a branch"):
        base_branch(client, shop, "v1.0")
    assert sent == []
    assert git("branch").split() == ["*", "main"]


def test_F007_AC7_end_to_end(published, claude, monkeypatch):
    _, client, sent = published
    monkeypatch.setattr(cli, "connect", lambda: claude.client)
    monkeypatch.setattr(cli, "find_token", lambda: "token")
    monkeypatch.setattr(cli, "GitHub", lambda token: client)
    for blocks in [*EXPLAIN, (EDIT, ADD_TEST), (text("Sums every item."),)]:
        claude.then(*blocks)
    arguments = ["--no-vectors", "--test-command", RUN_TESTS, "--pr"]
    result = run(cli.app, ["fix", "https://github.com/octo/shop", "Total is wrong", *arguments])
    assert result.exit_code == 0, result.output
    assert "Draft pull request: https://github.com/octo/shop/pull/1" in result.stdout
    assert sent[0]["title"] == "Fix: Total is wrong"


def test_F007_AC7_issue_is_linked_from_the_pull_request(published, claude, monkeypatch):
    _, client, sent = published
    issue = Issue(7, "Total: wrong", "Shows 1.")
    monkeypatch.setattr(client, "issue", lambda *_: issue, raising=True)
    monkeypatch.setattr(cli, "connect", lambda: claude.client)
    monkeypatch.setattr(cli, "find_token", lambda: "token")
    monkeypatch.setattr(cli, "GitHub", lambda token: client)
    for blocks in [*EXPLAIN, (EDIT, ADD_TEST), (text("Sums every item."),)]:
        claude.then(*blocks)
    arguments = ["--no-vectors", "--test-command", RUN_TESTS, "--pr", "--issue", "7"]
    result = run(cli.app, ["fix", "https://github.com/octo/shop", *arguments])
    assert result.exit_code == 0, result.output
    assert sent[0]["title"] == "Fix: Total: wrong"
    assert sent[0]["body"].rstrip().endswith("Fixes #7")
    assert sent[0]["head"].startswith("repointel/issue-7-")


def test_F007_AC7_unverified_fix_is_not_published(published, claude, monkeypatch):
    _, client, sent = published
    monkeypatch.setattr(cli, "connect", lambda: claude.client)
    monkeypatch.setattr(cli, "find_token", lambda: "token")
    monkeypatch.setattr(cli, "GitHub", lambda token: client)
    monkeypatch.setattr(cli, "open_pull_request", lambda *_: pytest.fail("published"))
    wrong = call("edit_file", path="cart.py", old_text="items[1:]", new_text="items[2:]")
    for blocks in [*EXPLAIN, (wrong, ADD_TEST), (text("1"),), (text("2"),), (text("3"),)]:
        claude.then(*blocks)
    arguments = ["--no-vectors", "--test-command", RUN_TESTS, "--pr"]
    result = run(cli.app, ["fix", "https://github.com/octo/shop", "Total is wrong", *arguments])
    assert result.exit_code == 1
    assert "NOT VERIFIED" in result.stdout
    assert sent == []


def test_F007_AC7_needs_a_test_command(claude):
    result = run(cli.app, ["fix", "https://github.com/octo/shop", "Wrong", "--pr"])
    assert result.exit_code == 1
    assert "--pr needs --test-command" in result.stderr


def _no_token():
    return None


def _bad_token():
    raise GitHubError("GH_TOKEN contains characters")


def _token():
    return "token"


@pytest.mark.parametrize(
    ("find", "details", "ref", "message"),
    [
        (_no_token, {}, [], "--pr needs GITHUB_TOKEN"),
        (_bad_token, {}, [], "contains characters"),
        (_token, {"permissions": {"push": False}}, [], "permission to push"),
        (_token, {}, ["--ref", "v1.0"], "needs a branch"),
    ],
)
def test_F007_AC7_problems_are_found_before_claude_runs(
    claude, monkeypatch, find, details, ref, message
):
    def respond(request):
        found = not request.url.path.endswith("/branches/v1.0")
        return httpx2.Response(200 if found else 404, json={"default_branch": "main", **details})

    client = GitHub("token", transport=httpx2.MockTransport(respond))
    monkeypatch.setattr(cli, "find_token", find)
    monkeypatch.setattr(cli, "GitHub", lambda token: client)
    monkeypatch.setattr(cli, "fetch", lambda *_: pytest.fail("went on"))
    arguments = ["--test-command", "x", "--pr", *ref]
    result = run(cli.app, ["fix", "https://github.com/octo/shop", "Wrong", *arguments])
    assert result.exit_code == 1
    assert message in result.stderr
    assert claude.requests == []


def test_F007_AC7_branch_names_are_escaped():
    paths = []

    def respond(request):
        paths.append(request.url.raw_path)
        return httpx2.Response(200, json={"default_branch": "main"})

    client = GitHub("token", transport=httpx2.MockTransport(respond))
    assert base_branch(client, Repo("octo", "shop"), "fix/a#1") == "fix/a#1"
    assert paths[-1] == b"/repos/octo/shop/branches/fix/a%231"


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--pr", "--test-command", "x"], "needs a GitHub URL"),
        (["--setup-command", "x"], "only makes sense with --test-command"),
    ],
)
def test_F007_AC7_wrong_options(fix, claude, arguments, message):
    result = fix(arguments=arguments)
    assert result.exit_code == 1
    assert message in result.stderr
    assert claude.requests == []


def test_F007_AC8_json_includes_patch_and_verification(fix):
    arguments = ["--test-command", RUN_TESTS, "--json"]
    report = json.loads(fix((EDIT, ADD_TEST), (text("Done."),), arguments=arguments).stdout)
    assert report["verified"] is True
    assert report["patch"].startswith("diff --git a/cart.py b/cart.py")
    assert report["cause"]["evidence"][0]["path"] == "cart.py"
    assert report["pull_request"] is None


@pytest.mark.parametrize("error", [GitHubError("GitHub is down"), OSError("GitHub is down")])
def test_F007_AC8_fix_is_still_printed_when_publishing_fails(published, claude, monkeypatch, error):
    def unavailable(*_):
        raise error

    monkeypatch.setattr(cli, "connect", lambda: claude.client)
    monkeypatch.setattr(cli, "find_token", lambda: "token")
    monkeypatch.setattr(cli, "GitHub", lambda token: published[1])
    monkeypatch.setattr(cli, "open_pull_request", unavailable)
    for blocks in [*EXPLAIN, (EDIT, ADD_TEST), (text("Sums every item."),)]:
        claude.then(*blocks)
    arguments = ["--no-vectors", "--test-command", RUN_TESTS, "--pr", "--json"]
    result = run(cli.app, ["fix", "https://github.com/octo/shop", "Total is wrong", *arguments])
    assert result.exit_code == 1
    assert "GitHub is down" in result.stderr
    report = json.loads(result.stdout)
    assert (report["verified"], report["pull_request"]) == (True, None)


@pytest.mark.parametrize("target", [".", "missing/fix.patch"])
def test_F007_AC8_unusable_output_path_is_refused_before_claude_runs(fix, claude, target):
    result = fix(arguments=["--output", target])
    assert result.exit_code == 1
    assert "can't be saved" in result.stderr
    assert claude.requests == []


def test_F007_AC8_fix_is_still_printed_when_saving_fails(fix, tmp_path, monkeypatch):
    write = Path.write_text

    def full(self, *arguments, **options):
        if self.name == "fix.patch":
            raise OSError("disk full")
        return write(self, *arguments, **options)

    monkeypatch.setattr(Path, "write_text", full)
    arguments = ["--output", str(tmp_path / "fix.patch")]
    result = fix((EDIT, ADD_TEST), (text("Done."),), arguments=arguments)
    assert result.exit_code == 1
    assert "disk full" in result.stderr
    assert "diff --git a/cart.py" in result.stdout


def test_F007_AC8_output_file_holds_the_patch(fix, tmp_path):
    saved = tmp_path / "fix.patch"
    fix((EDIT, ADD_TEST), (text("Done."),), arguments=["--output", str(saved)])
    assert saved.read_text(encoding="utf-8").startswith("diff --git a/cart.py b/cart.py")
