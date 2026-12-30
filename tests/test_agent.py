import subprocess
import sys

import httpx2
import pytest
from typer.testing import CliRunner

from conftest import call, text
from repointel import cli, tools
from repointel.agent import Agent, connect, explain_api_error
from repointel.index import Index
from repointel.tools import TOOLS, CodeTools, ToolError

FILES = {
    "cart.py": "from tax import vat\n\n\ndef total(items):\n    return vat(sum(items))\n",
    "tax.py": "RATE = 1.2\n\n\ndef vat(amount):\n    return amount * RATE\n",
    ".env": "TOKEN=hunter2\n",
}


@pytest.fixture
def code(write):
    with Index(write(FILES)) as index:
        index.update()
        yield CodeTools(index)


def test_F004_AC1_every_tool_returns_located_code(code):
    found = code.run("search_code", {"query": "vat amount"})
    assert "tax.py:4-5 function vat\n4\tdef vat(amount):\n5\t    return amount * RATE" in found
    assert code.run("find_text", {"text": "rate"}).splitlines() == [
        "tax.py:1\tRATE = 1.2",
        "tax.py:5\treturn amount * RATE",
    ]
    assert code.run("read_file", {"path": "tax.py", "start": 4, "end": 4}) == (
        "tax.py:4-4\n4\tdef vat(amount):\n[the file continues to line 5]"
    )
    assert code.run("find_symbol", {"symbol": "vat"}) == (
        "Defined:\ntax.py:4-5 function vat\nUsed:\ncart.py:5 call in total"
    )
    assert "cart.py (distance 1)" in code.run("file_dependencies", {"path": "tax.py"})
    assert code.run("list_files", {"pattern": "*.py"}) == "cart.py\ntax.py"


def test_F004_AC1_tool_schemas_are_strict_and_match_the_functions(code):
    assert {t["name"] for t in TOOLS} == set(code._run)
    for tool in TOOLS:
        schema = tool["input_schema"]
        assert tool["strict"]
        assert schema["additionalProperties"] is False
        assert schema["required"] == list(schema["properties"])


def test_F004_AC2_loop_runs_tools_until_the_answer(code, sdk_claude):
    sdk_claude.then(
        text("Looking."),
        call("find_symbol", symbol="total"),
        call("read_file", path="tax.py", start=1, end=5),
    ).then(call("find_text", text="RATE")).then(text("It multiplies by 1.2 (`tax.py:5`)."))
    steps = []
    agent = Agent(sdk_claude.client, code, on_step=steps.append)
    assert agent.ask("How is tax added?") == "It multiplies by 1.2 (`tax.py:5`)."
    assert [s.split()[0] for s in steps] == ["find_symbol", "read_file", "find_text"]

    second = sdk_claude.requests[1]["messages"]
    calls = [b["id"] for b in second[1]["content"] if b["type"] == "tool_use"]
    assert [r["tool_use_id"] for r in sdk_claude.results(1)] == calls  # both, in one message
    assert "def vat(amount)" in sdk_claude.results(1)[1]["content"]
    # History is append-only: each request starts with the previous one.
    assert sdk_claude.requests[2]["messages"][: len(second)] == second
    assert (agent.usage.input_tokens, agent.usage.output_tokens) == (30, 15)


def test_F004_AC2_request_uses_supported_settings(code, sdk_claude):
    sdk_claude.then(text("Done."))
    Agent(sdk_claude.client, code, effort="high").ask("?")
    (request,) = sdk_claude.requests
    assert request["model"] == "claude-opus-5-6"
    assert request["output_config"] == {"effort": "high"}
    assert request["fallbacks"] == "default"
    assert request["tool_choice"] == {"type": "auto"}
    assert not {"temperature", "top_p", "top_k", "thinking"} & request.keys()


@pytest.mark.parametrize(
    "path", [".env", "../outside.py", "/etc/passwd", "C:\\Windows\\win.ini", "nope.py", ""]
)
def test_F004_AC3_only_indexed_files_can_be_read(code, write, path):
    (code.index.root.parent / "outside.py").write_text("x = 1\n")
    with pytest.raises(ToolError, match="not an indexed file"):
        code.run("read_file", {"path": path, "start": 1, "end": 5})
    with pytest.raises(ToolError, match="not an indexed file"):
        code.run("file_dependencies", {"path": path})


def test_F004_AC3_secrets_never_reach_results(code):
    assert code.run("find_text", {"text": "hunter2"}) == "No matches."
    assert ".env" not in code.run("list_files", {"pattern": "*"})
    assert "hunter2" not in code.run("search_code", {"query": "TOKEN hunter2"})


def test_F004_AC3_ignored_file_is_refused(write):
    root = write({**FILES, ".gitignore": "notes.py\n", "notes.py": "PRIVATE = 1\n"})
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    with Index(root) as index:
        index.update()
        code = CodeTools(index)
        with pytest.raises(ToolError, match="not an indexed file"):
            code.run("read_file", {"path": "notes.py", "start": 1, "end": 1})
        assert "notes.py" not in code.run("list_files", {"pattern": "*"})
        assert code.run("find_text", {"text": "PRIVATE"}) == "No matches."


def test_F004_AC3_file_that_became_a_link_is_refused(code, tmp_path):
    (tmp_path / "private.txt").write_text("private\n")
    target = code.index.root / "tax.py"
    target.unlink()
    try:
        target.symlink_to(tmp_path / "private.txt")
    except OSError:
        pytest.skip("this account can't create symbolic links")
    with pytest.raises(ToolError, match="not an indexed file"):
        code.run("read_file", {"path": "tax.py", "start": 1, "end": 1})


@pytest.mark.parametrize(
    ("name", "arguments", "message"),
    [
        ("delete_file", {"path": "tax.py"}, "no tool called"),
        ("read_file", {"path": "tax.py"}, "path, start, end"),
        ("read_file", {"path": "tax.py", "start": "1", "end": 2}, "start must be of type integer"),
        ("read_file", {"path": "tax.py", "start": 5, "end": 2}, "not after end"),
        ("read_file", {"path": "tax.py", "start": 99, "end": 100}, "has only"),
        ("find_symbol", {"symbol": "nope"}, "No definition"),
        ("find_text", {"text": " "}, "must not be empty"),
    ],
)
def test_F004_AC4_mistakes_are_reported_back(code, sdk_claude, name, arguments, message):
    sdk_claude.then(call(name, **arguments)).then(text("Recovered."))
    assert Agent(sdk_claude.client, code).ask("?") == "Recovered."
    (result,) = sdk_claude.results()
    assert result["is_error"] is True
    assert message in result["content"]


def test_F004_AC5_last_round_forces_an_answer(code, sdk_claude):
    for _ in range(2):
        sdk_claude.then(call("list_files", pattern="*"))
    sdk_claude.then(text("Best guess."))
    assert Agent(sdk_claude.client, code, max_rounds=3).ask("?") == "Best guess."
    assert [r["tool_choice"]["type"] for r in sdk_claude.requests] == ["auto", "auto", "none"]
    assert "Answer now" in sdk_claude.requests[-1]["messages"][-1]["content"][-1]["text"]


@pytest.fixture
def ask(write, sdk_claude, monkeypatch):
    root = write(FILES)
    monkeypatch.setattr(cli, "connect", lambda: sdk_claude.client)
    return lambda: CliRunner().invoke(cli.app, ["ask", str(root), "Why?", "--no-vectors"])


def test_F004_AC2_ask_command_prints_answer_and_steps(ask, sdk_claude):
    sdk_claude.then(call("find_text", text="RATE")).then(text("See `tax.py:1`."))
    result = ask()
    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("See `tax.py:1`.\n")
    assert 'find_text {"text": "RATE"}' in result.stderr


@pytest.mark.parametrize(
    ("stop", "message"),
    [("refusal", "declined"), ("max_tokens", "cut off"), ("something_new", "something_new")],
)
def test_F004_AC6_early_stops_fail_clearly(ask, sdk_claude, stop, message):
    # A call in a stopped turn must not run.
    sdk_claude.then(call("find_text", text="RATE"), stop=stop)
    result = ask()
    assert result.exit_code == 1
    assert message in result.stderr
    assert "find_text" not in result.stderr


@pytest.mark.parametrize(
    ("status", "message"), [(401, "needs credentials"), (429, "rate limit"), (500, "(500)")]
)
def test_F004_AC6_api_errors_fail_clearly(ask, sdk_claude, status, message):
    sdk_claude.then_fail(status)
    result = ask()
    assert result.exit_code == 1
    assert message in result.stderr


@pytest.mark.xdist_group("sdk")
def test_F004_AC6_missing_credentials(write, monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HOME", "USERPROFILE", "APPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(tmp_path))
    offline = connect().with_options(base_url="http://127.0.0.1:9", max_retries=0)
    monkeypatch.setattr(cli, "connect", lambda: offline)
    result = CliRunner().invoke(cli.app, ["ask", str(write(FILES)), "Why?", "--no-vectors"])
    assert result.exit_code == 1
    assert "needs credentials" in result.stderr


def test_F004_AC7_large_results_are_shortened(write, monkeypatch):
    monkeypatch.setattr(tools, "MAX_ROWS", 3)
    long = "def big():\n" + "".join(f"    needle{i} = {i}\n" for i in range(600))
    with Index(write({"big.py": long})) as index:
        index.update()
        code = CodeTools(index)
        read = code.run("read_file", {"path": "big.py", "start": 1, "end": 9999})
        assert read.startswith("big.py:1-400\n")
        assert "[the file continues to line 601]" in read
        assert "[597 more matches not shown]" in code.run("find_text", {"text": "needle"})
        assert "more lines; use read_file]" in code.run("search_code", {"query": "needle1"})


def test_F004_AC7_long_lines_are_shortened(write):
    with Index(write({"table.js": f"var needle='{'x' * 4000}';\n"})) as index:
        index.update()
        code = CodeTools(index)
        for result in (
            code.run("read_file", {"path": "table.js", "start": 1, "end": 1}),
            code.run("find_text", {"text": "needle"}),
            code.run("search_code", {"query": "needle"}),
        ):
            assert len(result) < 1000
            assert "more characters not shown]" in result


def test_F004_AC1_find_text_ignores_the_case_of_any_letter(write):
    with Index(write({"a.py": "x = 'GRÖSSE'\n"})) as index:
        index.update()
        assert "a.py:1" in CodeTools(index).run("find_text", {"text": "grösse"})


@pytest.mark.xdist_group("sdk")
def test_F004_AC6_connection_lost_during_an_answer():
    assert "could not be reached" in explain_api_error(httpx2.ReadError("reset"))


@pytest.mark.xdist_group("sdk")
def test_F004_AC6_unusable_sign_in(write, monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HOME", "USERPROFILE", "APPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_PROFILE", "missing")
    result = CliRunner().invoke(cli.app, ["ask", str(write(FILES)), "Why?", "--no-vectors"])
    assert result.exit_code == 1
    assert "Sign in again" in result.stderr


@pytest.mark.xdist_group("sdk")
def test_F004_AC6_expired_sign_in():
    from anthropic.lib.credentials import WorkloadIdentityError
    from anthropic.lib.credentials._workload import TokenConnectionError

    expired = WorkloadIdentityError("user_oauth refresh failed (HTTP 400)")
    assert "Sign in again" in explain_api_error(expired)
    offline = TokenConnectionError("no route", url="https://example.com")
    assert "could not be reached" in explain_api_error(offline)


def test_F004_AC2_calls_of_a_model_that_was_replaced_are_dropped(code, sdk_claude):
    sdk_claude.then(
        {"type": "thinking", "thinking": "", "signature": "s"},
        text("Let me look."),
        call("find_text", text="dropped"),
        {
            "type": "fallback",
            "from": {"model": "claude-opus-5-6"},
            "to": {"model": "claude-opus-4-8"},
            "trigger": {"type": "refusal", "category": "cyber"},
        },
        call("find_text", text="RATE"),
    ).then(text("Done."))
    assert Agent(sdk_claude.client, code).ask("Why?") == "Done."
    turn = sdk_claude.requests[1]["messages"][1]["content"]
    assert [block["type"] for block in turn] == ["text", "fallback", "tool_use"]
    assert len(sdk_claude.results()) == 1


def test_commands_without_claude_never_import_the_sdk():
    code = "import sys, repointel.cli; sys.exit('anthropic' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
