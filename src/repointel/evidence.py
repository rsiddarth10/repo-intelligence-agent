"""Check an answer's citations against the repository, without relying on the model."""

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from repointel.agent import Agent
from repointel.parsing import LANGUAGE_BY_SUFFIX
from repointel.tools import CodeTools, ToolError

_LINES = r"L?\d+(?:[-\u2013]L?\d+)?"
# `path:4-9`, also with several places as in `path:4-9, 12`.
_QUOTED = re.compile(rf"`([^`\n:]+):({_LINES}(?:, ?{_LINES})*)`")
_PLAIN = re.compile(rf"(?<![\w`/.:-])([\w./-]+):({_LINES})(?![\w`:])")
_FILE_TYPES = {*LANGUAGE_BY_SUFFIX, ".md", ".json", ".toml", ".yaml", ".yml", ".html", ".css"}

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
    files = [PurePosixPath(p) for (p,) in tools.index.db.execute("SELECT path FROM files")]
    types = _FILE_TYPES | {file.suffix.lower() for file in files if file.suffix}
    found = []
    quoted, plain = _QUOTED.finditer(text), _PLAIN.finditer(text)
    for match in sorted([*quoted, *plain], key=lambda m: m.start()):
        path = match[1].strip().removeprefix("./")
        # `example.com:443` and `redis:7` only look like files.
        if tools.graph.has_file(path) or PurePosixPath(path).suffix.lower() in types:
            for place in match[2].replace("L", "").split(","):
                start, _, end = place.strip().replace("\u2013", "-").partition("-")
                found.append(Citation(path, int(start), int(end or start)))
    return list(dict.fromkeys(found))


def check(text: str, tools: CodeTools) -> CheckedAnswer:
    evidence, problems = [], []
    cited = citations(text, tools)
    for citation in cited:
        try:
            lines = tools.file_lines(citation.path)
        except ToolError:
            problems.append(f"{citation}: there is no such file in the index")
            continue
        wanted = range(citation.start, citation.end + 1)
        if not 1 <= citation.start <= citation.end <= len(lines):
            problems.append(f"{citation}: the file has lines 1-{len(lines)}")
        elif not tools.shown[citation.path].issuperset(wanted):
            problems.append(f"{citation}: these lines were not all looked at")
        else:
            code = "\n".join(lines[citation.start - 1 : citation.end])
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
    return check(agent.ask(RETRY.format(problems=listed)), agent.tools)
