"""Check an answer's citations against the repository, without relying on the model."""

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from repointel.agent import Agent, explain_api_error
from repointel.parsing import LANGUAGE_BY_SUFFIX
from repointel.tools import CodeTools, ToolError, visible

_NUMBER = r"L?\d++(?![^\W_])"
_DASH = r"[-\u2013\u2014]"
# In `a.py:4, 5 times` and `a.py:4 - 5 times` the 5 is an amount and not a line.
_NO_AMOUNT = r"(?!%|[ \t]+[^\W\d_])"
_RANGE = rf"L?\d++(?:{_DASH}{_NUMBER}| to {_NUMBER}| {_DASH} {_NUMBER}{_NO_AMOUNT})"
_ALONE = r"(?![^\W_]|/\w|\.\w|-\d)"
_AND = r"(?:,? (?:and|or) |,? ?[&/] ?|[,;] ?)(?:lines? )?"
_FURTHER = (
    rf"{_AND}(?:{_RANGE}|{_NUMBER}(?:(?={_AND}L?\d)|{_NO_AMOUNT})){_ALONE}"
    rf"|`(?:{_AND}| )`(?::(?:{_RANGE}|{_NUMBER})|{_RANGE})(?=`)"  # `a.py:4`, `:8-9`
)
_PLACES = re.compile(
    rf"[`*]*(?::|#(?=L)|,? \(?lines? )((?:{_RANGE}|{_NUMBER})(?:(?:{_FURTHER})+(?:{_AND}{_NUMBER}{_ALONE})?)?)"
)
_NUMBERS = re.compile(rf"(\d+)(?:(?: ?{_DASH} ?| to )L?(\d+))?")
_FILE_TYPES = {
    *LANGUAGE_BY_SUFFIX, ".md", ".txt", ".json", ".toml", ".yaml", ".yml", ".xml", ".ini", ".cfg",
    ".html", ".css", ".scss", ".vue", ".svelte", ".sh", ".sql", ".rb", ".rs", ".php", ".cs", ".c",
    ".h", ".cc", ".cpp", ".hpp", ".kt", ".swift", ".scala",
}  # fmt: skip
_FILE_NAMES = {"dockerfile", "makefile", ".env", ".gitignore"}
_PRODUCTS = {"node.js", "next.js", "vue.js", "react.js", "express.js"}  # as in `Node.js:18`

MAX_PATH = 300

RETRY = """\
Some of your evidence could not be verified:
{problems}

Look the code up again where you need to, then give your complete corrected answer. Cite only \
lines the tools have shown you, as `path:start-end`. If a claim has no support in the code, remove \
it or say that it is unverified. Don't mention this correction.\
"""


@dataclass(frozen=True)
class Citation:
    path: str
    start: int
    end: int

    def __str__(self) -> str:
        lines = str(self.start) if self.start == self.end else f"{self.start}-{self.end}"
        return f"{self.path}:{lines}"


@dataclass(frozen=True)
class Evidence:
    citation: Citation
    code: str


@dataclass(frozen=True)
class CheckedAnswer:
    text: str
    evidence: list[Evidence] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def citations(text: str, tools: CodeTools) -> list[Citation]:
    """Each distinct citation, in order of appearance."""
    files = {path for (path,) in tools.index.db.execute("SELECT path FROM files")}
    types = _FILE_TYPES | {PurePosixPath(path).suffix.lower() for path in files} - {""}
    found = []
    for match in _PLACES.finditer(text):
        before = text[max(0, match.start() - MAX_PATH) : match.start()].rpartition("\n")[2]
        path = _path_before(before, files, types)
        if path:
            for start, end in _NUMBERS.findall(match[1]):
                found.append(Citation(path, int(start), int(end or start)))
    return list(dict.fromkeys(found))


def _path_before(text: str, files: set[str], types: set[str]) -> str:
    """The path that a text ends with, or nothing for `example.com`, `redis` or `12`."""
    text = text.replace("\\", "/")
    # Names can contain spaces and brackets, so look for files that exist first.
    for start in range(len(text)):
        if start and re.match(r"[\w./-]", text[start - 1]):
            continue
        if (path := text[start:].removeprefix("./")) in files:
            return path
    last = re.split(r"[\s`\"'<>|,;]", text)[-1].lstrip("*").removeprefix("./")
    opened = []  # the bracket in `(gone.py` is not part of the name, those in `[id]/a.ts` are
    for i, character in enumerate(last):
        if character in "([{":
            opened.append(i)
        elif character in ")]}" and opened:
            opened.pop()
    if opened:
        last = last[opened[-1] + 1 :]
    if last.strip("_") in files:  # `_a.py:4_` in italics
        return last.strip("_")
    name = PurePosixPath(last)
    if "://" in last or last.lower() in _PRODUCTS:
        return ""
    return last if name.suffix.lower() in types or name.name.lower() in _FILE_NAMES else ""


def check(text: str, tools: CodeTools) -> CheckedAnswer:
    evidence, problems = [], []
    cited = citations(text, tools)
    for citation in cited:
        try:
            lines = tools.file_lines(citation.path)
        except ToolError:
            problems.append(f"{citation}: there is no such file in the index")
            continue
        shown = tools.shown[citation.path]
        wanted = range(citation.start, citation.end + 1)
        if not 1 <= citation.start <= citation.end <= len(lines):
            problems.append(f"{citation}: the file has lines 1-{len(lines)}")
        elif not shown.keys() >= set(wanted):
            problems.append(f"{citation}: these lines were not all looked at")
        elif any(shown[number] != visible(lines[number - 1]) for number in wanted):
            problems.append(f"{citation}: the file changed after these lines were looked at")
        else:
            code = "\n".join(visible(line) for line in lines[citation.start - 1 : citation.end])
            evidence.append(Evidence(citation, code))
    if not cited:
        problems.append("the answer cites no code")
    return CheckedAnswer(text, evidence, problems)


def answer(agent: Agent, prompt: str) -> CheckedAnswer:
    """Ask, check, and allow one correction."""
    checked = check(agent.ask(prompt), agent.tools)
    if not checked.problems:
        return checked
    agent.on_step("checking evidence again")
    listed = "\n".join(f"- {problem}" for problem in checked.problems)
    try:
        return check(agent.ask(RETRY.format(problems=listed)), agent.tools)
    except Exception as error:
        reason = explain_api_error(error)
        if reason is None:
            raise
        agent.on_step(f"no corrected answer: {reason}")
        return checked  # with its problems marked
