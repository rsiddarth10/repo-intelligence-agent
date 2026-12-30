import json
import time

import pytest
from typer.testing import CliRunner

from conftest import call, text
from repointel import cli, tools
from repointel.agent import Agent
from repointel.evidence import answer, check
from repointel.index import Index
from repointel.tools import CodeTools

FILES = {
    "tax.py": "RATE = 1.2\n\n\ndef vat(amount):\n    return amount * RATE\n",
    "Makefile": "all:\n",
    "my notes.md": "hi\n",
}
READ = call("read_file", path="tax.py", start=1, end=5)


@pytest.fixture
def code(write):
    with Index(write(FILES)) as index:
        index.update()
        yield CodeTools(index)


def cited(checked):
    return [str(e.citation) for e in checked.evidence]


@pytest.mark.parametrize(
    ("citation", "problem"),
    [
        ("tax.py:4-5", None),
        ("tax.py:1", None),
        ("./tax.py:1", None),
        ("nope.py:1", "no such file"),
        ("../tax.py:1", "no such file"),
        ("tax.py:4-99", "the file has lines 1-5"),
        ("tax.py:5-4", "the file has lines 1-5"),
        ("tax.py:0", "the file has lines 1-5"),
        ("tax.py:1-6", "the file has lines 1-5"),
        ("my notes.md:1", "not all looked at"),
        ("Makefile:1", "not all looked at"),
    ],
)
def test_F005_AC1_only_lines_that_exist_and_were_shown_count(code, citation, problem):
    code.run("read_file", {"path": "tax.py", "start": 1, "end": 5})
    checked = check(f"See `{citation}`.", code)
    if problem is None:
        assert (len(checked.evidence), checked.problems) == (1, [])
    else:
        assert checked.evidence == []
        assert problem in checked.problems[0]


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("tax.py:1", ["tax.py:1"]),
        ("(tax.py:4-5).", ["tax.py:4-5"]),
        ("**tax.py:1**, [tax.py:4]", ["tax.py:1", "tax.py:4"]),
        ("`tax.py:1, 4-5`", ["tax.py:1", "tax.py:4-5"]),
        ("tax.py:4-5: computes VAT", ["tax.py:4-5"]),
        ("tax.py:4:9", ["tax.py:4"]),
        ("tax.py:1, 4-5.", ["tax.py:1", "tax.py:4-5"]),
        ("tax.py:1 and 4-5", ["tax.py:1", "tax.py:4-5"]),
        ("(tax.py:1, 4)", ["tax.py:1", "tax.py:4"]),
        ("tax.py:4, 9 times", ["tax.py:4"]),
        ("tax.py:1, 2 and 4.", ["tax.py:1", "tax.py:2", "tax.py:4"]),
        ("`tax.py:1, 2 and 4`", ["tax.py:1", "tax.py:2", "tax.py:4"]),
        ("tax.py:1-2, 3 and 4-5 agree", ["tax.py:1-2", "tax.py:3", "tax.py:4-5"]),
        ("tax.py:1, 2, 3, and 4", ["tax.py:1", "tax.py:2", "tax.py:3", "tax.py:4"]),
        ("tax.py:1 & 4", ["tax.py:1", "tax.py:4"]),
        ("`tax.py:1` or `:4`", ["tax.py:1", "tax.py:4"]),
        ("_tax.py:4-5_", ["tax.py:4-5"]),
        ("tax.py:4, 5% more", ["tax.py:4"]),
        ("tax.py:4 and 2024-01-02", ["tax.py:4"]),
        ("tax.py:4 and 5 others", ["tax.py:4"]),
        ("tax.py:1, 2 and 4 use it", ["tax.py:1", "tax.py:2", "tax.py:4"]),
        ("tax.py lines 4-5", ["tax.py:4-5"]),
        ("`tax.py` (line 4)", ["tax.py:4"]),
        ("tax.py:1 and lines 4-5", ["tax.py:1", "tax.py:4-5"]),
        ("`tax.py:1`, `4-5`", ["tax.py:1", "tax.py:4-5"]),
        ("`tax.py:1` and `:4`", ["tax.py:1", "tax.py:4"]),
        ("`tax.py:1` and `4` more", ["tax.py:1"]),
        ("tax.py:4 to 5", ["tax.py:4-5"]),
        ("tax.py:4 - 5", ["tax.py:4-5"]),
        ("tax.py:4 - 5 rates apply", ["tax.py:4"]),
        ("tax.py:4\u20145", ["tax.py:4-5"]),
        ("**tax.py**:4", ["tax.py:4"]),
        ("`tax.py:1; tax.py:4`", ["tax.py:1", "tax.py:4"]),
        ("`tax.py`:4-5", ["tax.py:4-5"]),
        ("[tax.py](tax.py#L4-L5)", ["tax.py:4-5"]),
        ("https://example.com/x/tax.py#L99 and tax.py:1", ["tax.py:1"]),
        ("`tax.py:L4-L5`", ["tax.py:4-5"]),
        ("`tax.py:4\u20135`", ["tax.py:4-5"]),
    ],
)
def test_F005_AC1_other_ways_to_write_a_citation(code, written, expected):
    code.run("read_file", {"path": "tax.py", "start": 1, "end": 5})
    checked = check(f"See {written}", code)
    assert (cited(checked), checked.problems) == (expected, [])


PATHS = [
    "app/[id]/page.tsx",
    "app/(shop)/a.tsx",
    "r/+page.ts",
    "@x/a.ts",
    "$lib/u.ts",
    "my notes.md",
]


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("form", ["`{}:1-2`", "see {}:1-2.", "- {}:1-2: text", "({}:1-2)"])
def test_F005_AC1_paths_with_unusual_characters(write, path, form):
    with Index(write({path: "one\ntwo\n"})) as index:
        index.update()
        code = CodeTools(index)
        code.run("read_file", {"path": path, "start": 1, "end": 2})
        checked = check(form.format(path), code)
        assert (cited(checked), checked.problems) == ([f"{path}:1-2"], [])


@pytest.mark.parametrize(
    ("written", "problems"),
    [
        ("- tax.py:4-99: VAT", ["tax.py:4-99: the file has"]),
        ("tax.py:4-5, 80-99.", ["tax.py:80-99: the file has"]),
        ("tax.py:1, 4 and 99.", ["tax.py:99: the file has"]),
        ("`tax.py:1-2, 3 and 80-99`", ["tax.py:80-99: the file has"]),
        ("`tax.py:4, a/b.py:99`", ["a/b.py:99: there is no"]),
        ("[x](gone.py:3)", ["gone.py:3: there is no"]),
        ("app/[id]/gone.ts:3", ["app/[id]/gone.ts:3: there is no"]),
        ("gone.rb:3, `Dockerfile:4`", ["gone.rb:3: there is no", "Dockerfile:4: there is no"]),
        ("x/tax.py:1", ["x/tax.py:1: there is no"]),
    ],
)
def test_F005_AC1_wrong_citations_are_never_overlooked(code, written, problems):
    code.run("read_file", {"path": "tax.py", "start": 1, "end": 5})
    found = check(written, code).problems
    assert len(found) == len(problems)
    assert all(f.startswith(p) for f, p in zip(found, problems, strict=True))


@pytest.mark.parametrize("before", ["", "- ", "**", "(", "| ", "`"])
@pytest.mark.parametrize("numbers", ["1, 99", "1 and 99", "1, 4 and 99", "1, 4, or 99", "1-2, 99"])
@pytest.mark.parametrize(
    "after",
    ["", ".", ":", ": the rate", "**", ")", "`", "`:", "?", "!", " |", " (x)", " - x", "\nx"],
)
def test_F005_AC1_no_place_in_a_list_is_overlooked(code, before, numbers, after):
    code.run("read_file", {"path": "tax.py", "start": 1, "end": 5})
    [problem] = check(f"{before}tax.py:{numbers}{after}", code).problems
    assert problem.startswith("tax.py:99: the file has")


def test_F005_AC1_only_lines_in_the_result_count_as_shown(write, monkeypatch):
    monkeypatch.setattr(tools, "MAX_ROWS", 2)
    monkeypatch.setattr(tools, "MAX_CHUNK_LINES", 3)
    body = "def f():\n" + "".join(f"    word{i} = 1\n" for i in range(8))
    with Index(write({"a.py": body})) as index:
        index.update()
        code = CodeTools(index)
        code.run("find_text", {"text": "word"})
        assert set(code.shown["a.py"]) == {2, 3}
        code = CodeTools(index)
        code.run("search_code", {"query": "word7"})
        assert set(code.shown["a.py"]) == {1, 2, 3}


def test_F005_AC1_a_range_that_was_shown_in_part_does_not_count(code):
    code.run("read_file", {"path": "tax.py", "start": 1, "end": 4})
    assert "not all looked at" in check("tax.py:4-5", code).problems[0]
    code.run("find_text", {"text": "amount * rate"})
    assert cited(check("tax.py:4-5", code)) == ["tax.py:4-5"]


def test_F005_AC1_lines_that_changed_since_do_not_count(code, write):
    code.run("read_file", {"path": "tax.py", "start": 1, "end": 5})
    write({"tax.py": "RATE = 1.2\n\n\ndef vat(amount):\n    return 0\n"})
    checked = check("tax.py:1, tax.py:4-5", code)
    assert cited(checked) == ["tax.py:1"]
    assert checked.problems == ["tax.py:4-5: the file changed after these lines were looked at"]


def test_F005_AC3_cut_lines_are_shown_as_claude_saw_them(write):
    with Index(write({"a.js": f"x = '{'y' * 900}'\n"})) as index:
        index.update()
        code = CodeTools(index)
        code.run("read_file", {"path": "a.js", "start": 1, "end": 1})
        [evidence] = check("a.js:1", code).evidence
        assert evidence.code.endswith("more characters not shown]")


def test_F005_AC2_right_and_wrong_citations_together_are_sent_back(code, claude):
    claude.then(READ).then(text("`tax.py:1` and `gone.py:3`")).then(text("`tax.py:1`"))
    checked = answer(Agent(claude.client, code), "Rate?")
    assert (cited(checked), checked.problems) == (["tax.py:1"], [])
    assert len(claude.requests) == 3


def test_F005_AC2_first_answer_survives_a_failed_correction(code, claude):
    claude.then(text("`gone.py:3`")).then(text(""), stop="refusal")
    checked = answer(Agent(claude.client, code), "Rate?")
    assert (checked.text, len(checked.problems)) == ("`gone.py:3`", 1)


@pytest.mark.xdist_group("sdk")
def test_F005_AC2_first_answer_survives_an_api_error(code, sdk_claude):
    sdk_claude.then(text("`gone.py:3`")).then_fail(500)
    checked = answer(Agent(sdk_claude.client, code), "Rate?")
    assert (checked.text, len(checked.problems)) == ("`gone.py:3`", 1)


def test_F005_AC1_long_answers_are_checked_quickly(code):
    began = time.monotonic()
    check("tax.py:1 and more, " * 5000, code)
    check("tax.py:1" + ", 2" * 20000 + " x" * 20000, code)
    assert time.monotonic() - began < 10


def test_F005_AC2_verified_answer_is_not_sent_back(code, claude):
    claude.then(READ).then(text("It is 1.2 (`tax.py:1`)."))
    assert cited(answer(Agent(claude.client, code), "Rate?")) == ["tax.py:1"]
    assert len(claude.requests) == 2


@pytest.mark.parametrize(
    ("first", "problem"),
    [("See `tax.py:99`.", "tax.py:99: the file has lines 1-5"), ("It is 1.2.", "cites no code")],
)
def test_F005_AC2_bad_evidence_is_sent_back_once_with_the_problem(code, claude, first, problem):
    claude.then(text(first)).then(READ).then(text("It is 1.2 (`tax.py:1`)."))
    checked = answer(Agent(claude.client, code), "Rate?")
    assert checked.text == "It is 1.2 (`tax.py:1`)."
    assert (cited(checked), checked.problems) == (["tax.py:1"], [])
    assert problem in claude.requests[1]["messages"][-1]["content"]


def test_F005_AC2_a_second_failure_is_reported_not_retried(code, claude):
    claude.then(text("`tax.py:99`")).then(text("`tax.py:98`"))
    checked = answer(Agent(claude.client, code), "Rate?")
    assert len(claude.requests) == 2
    assert checked.problems == ["tax.py:98: the file has lines 1-5"]


@pytest.fixture
def ask(write, claude, monkeypatch):
    root = write(FILES)
    monkeypatch.setattr(cli, "connect", lambda: claude.client)
    return lambda *flags: CliRunner().invoke(
        cli.app, ["ask", str(root), "?", "--no-vectors", *flags]
    )


def test_F005_AC3_output_shows_cited_code_and_unverified_citations(ask, claude):
    final = text("Yes: `tax.py:4-5`, again `tax.py:4-5`, and `gone.py:3`.")
    claude.then(READ).then(final).then(final)
    out = ask().stdout
    assert (
        out.count("\ntax.py:4-5\n      4  def vat(amount):\n      5      return amount * RATE\n")
        == 1
    )
    assert "NOT VERIFIED:\n  gone.py:3: there is no such file" in out


def test_F005_AC4_missing_evidence_is_marked(ask, claude):
    claude.then(text("Trust me.")).then(text("Trust me."))
    assert "NOT VERIFIED:\n  the answer cites no code" in ask().stdout


def test_F005_AC5_json_output(ask, claude):
    claude.then(READ).then(text("`tax.py:1`"))
    report = json.loads(ask("--json").stdout)
    assert report == {
        "answer": "`tax.py:1`",
        "evidence": [{"path": "tax.py", "start": 1, "end": 1, "code": "RATE = 1.2"}],
        "problems": [],
        "usage": {"input_tokens": 20, "output_tokens": 10},
    }


def test_F005_AC5_json_lists_problems(ask, claude):
    claude.then(text("`gone.py:3`")).then(text("`gone.py:3`"))
    report = json.loads(ask("--json").stdout)
    assert report["problems"] == ["gone.py:3: there is no such file in the index"]


@pytest.mark.parametrize("lookalike", [
        "`localhost:8080`", "`12:30`", "at 12:30", "`a: 1`", "`api.example.com:443`",
        "`redis/redis:7`", "http://example.com:80/a.py", "`tax.py: 1`", "C:/tax.py:x", "Node.js:18",
    ],
)  # fmt: skip
def test_F005_AC6_lookalikes_are_not_citations(code, lookalike):
    assert check(lookalike, code).problems == ["the answer cites no code"]
