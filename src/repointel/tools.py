"""Read-only tools that let the agent explore an indexed repository."""

from collections import defaultdict
from collections.abc import Callable
from fnmatch import fnmatch
from typing import Any

from repointel.chunking import split_lines
from repointel.discover import read_source
from repointel.embedding import Embedder
from repointel.graph import Graph, Reference
from repointel.index import Index
from repointel.search import search

MAX_READ_LINES = 400
MAX_CHUNK_LINES = 40
MAX_ROWS = 80
MAX_LINE = 500  # characters; minified files put everything on one line


class ToolError(Exception):
    """The call can't be answered; the message is meant for the model."""


def tool(name: str, description: str, **parameters: tuple[str, str]) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                key: {"type": kind, "description": text} for key, (kind, text) in parameters.items()
            },
            "required": list(parameters),
            "additionalProperties": False,
        },
    }


TOOLS = [
    tool(
        "search_code",
        "Search the repository by keyword and meaning. Best first step when you don't know where"
        " something is. Returns the most relevant excerpts.",
        query=("string", "What the code does, or identifiers it is likely to contain."),
    ),
    tool(
        "find_text",
        "Find every line containing an exact piece of text, ignoring case. Use it for error"
        " messages, configuration keys and string literals.",
        text=("string", "The text to find. Not a pattern."),
    ),
    tool(
        "read_file",
        f"Read a range of lines from a file, at most {MAX_READ_LINES} at a time.",
        path=("string", "Path relative to the repository root."),
        start=("integer", "First line, counting from 1."),
        end=("integer", "Last line, inclusive."),
    ),
    tool(
        "find_symbol",
        "Show where a function, method, class or type is defined and every place that uses it."
        " Use it to follow calls in either direction.",
        symbol=("string", "A name such as total or Cart.total."),
    ),
    tool(
        "file_dependencies",
        "Show which files a file imports, and which files depend on it directly or indirectly.",
        path=("string", "Path relative to the repository root."),
    ),
    tool(
        "list_files",
        "List indexed files whose path matches a pattern.",
        pattern=("string", "Such as *.py, src/api/*, or * for everything."),
    ),
]
_TYPES: dict[str, type] = {"string": str, "integer": int}


def _limited(rows: list[str], what: str) -> str:
    if len(rows) <= MAX_ROWS:
        return "\n".join(rows)
    return "\n".join([*rows[:MAX_ROWS], f"[{len(rows) - MAX_ROWS} more {what} not shown]"])


def visible(line: str) -> str:
    """What the model gets to see of a line."""
    if len(line) <= MAX_LINE:
        return line
    return f"{line[:MAX_LINE]} [{len(line) - MAX_LINE} more characters not shown]"


class CodeTools:
    def __init__(self, index: Index, embedder: Embedder | None = None) -> None:
        self.index = index
        self.definitions = TOOLS
        self.embedder = embedder
        self.graph = Graph(index.db)
        # Every line the model has been shown, as it was then: path -> line number -> text.
        self.shown: dict[str, dict[int, str]] = defaultdict(dict)
        self._run: dict[str, Callable[..., str]] = {
            "search_code": self.search_code,
            "find_text": self.find_text,
            "read_file": self.read_file,
            "find_symbol": self.find_symbol,
            "file_dependencies": self.file_dependencies,
            "list_files": self.list_files,
        }

    def run(self, name: str, arguments: object) -> str:
        """Run a tool the model asked for. Raises ToolError for anything it got wrong."""
        definition = next((t for t in self.definitions if t["name"] == name), None)
        if definition is None:
            raise ToolError(f"There is no tool called {name}.")
        properties = definition["input_schema"]["properties"]
        if not isinstance(arguments, dict) or arguments.keys() != properties.keys():
            raise ToolError(f"{name} takes exactly these arguments: {', '.join(properties)}.")
        for key, value in arguments.items():
            expected = properties[key]["type"]
            if not isinstance(value, _TYPES[expected]) or isinstance(value, bool):
                raise ToolError(f"{key} must be of type {expected}.")
        return self._run[name](**arguments)

    def file_lines(self, path: str) -> list[str]:
        source = read_source(self.index.root, path) if self.graph.has_file(path) else None
        if source is None:
            raise ToolError(f"{path} is not an indexed file. Use list_files to see what exists.")
        lines = split_lines(source)
        # What follows the last line break is not a line.
        return lines[:-1] if len(lines) > 1 and not lines[-1] else lines

    def _numbered(self, path: str, start: int, lines: list[str]) -> str:
        seen = {number: visible(line) for number, line in enumerate(lines, start)}
        self.shown[path].update(seen)
        return "\n".join(f"{number}\t{line}" for number, line in seen.items())

    def search_code(self, query: str) -> str:
        parts = []
        for hit in search(self.index, query, self.embedder, limit=8):
            chunk = hit.chunk
            lines = chunk.text.split("\n")
            header = f"{chunk.path}:{chunk.start}-{chunk.end} {chunk.kind} {chunk.name}".rstrip()
            parts.append(
                f"{header}\n{self._numbered(chunk.path, chunk.start, lines[:MAX_CHUNK_LINES])}"
            )
            if len(lines) > MAX_CHUNK_LINES:
                parts[-1] += f"\n[{len(lines) - MAX_CHUNK_LINES} more lines; use read_file]"
        return "\n\n".join(parts) or "No matches."

    def find_text(self, text: str) -> str:
        if not text.strip():
            raise ToolError("text must not be empty.")
        if "\n" in text:
            raise ToolError("text must be part of a single line.")
        needle = text.lower()
        rows: list[str] = []
        for path, start, body in self.index.db.execute(
            "SELECT path, start, text FROM chunks WHERE instr(lower(text), ?) OR ? ORDER BY path, start",
            (needle, not needle.isascii()),  # SQLite only knows the case of ASCII letters
        ):
            for number, line in enumerate(body.split("\n"), start):
                if needle in line.lower():
                    if len(rows) < MAX_ROWS:
                        self.shown[path][number] = visible(line)
                    rows.append(f"{path}:{number}\t{visible(line.strip())}")
        return _limited(rows, "matches") or "No matches."

    def read_file(self, path: str, start: int, end: int) -> str:
        lines = self.file_lines(path)
        if not 1 <= start <= end:
            raise ToolError("start must be at least 1 and not after end.")
        if start > len(lines):
            raise ToolError(f"{path} has only {len(lines)} lines.")
        last = min(end, len(lines), start + MAX_READ_LINES - 1)
        text = self._numbered(path, start, lines[start - 1 : last])
        note = "" if last == len(lines) else f"\n[the file continues to line {len(lines)}]"
        return f"{path}:{start}-{last}\n{text}{note}"

    def find_symbol(self, symbol: str) -> str:
        definitions = self.graph.definitions(symbol)
        if not definitions:
            raise ToolError(f"No definition of {symbol}. Try search_code or find_text.")
        defined = [f"{d.path}:{d.start}-{d.end} {d.kind} {d.qualname}" for d in definitions]
        used = [
            f"{r.path}:{r.line} {'call' if r.is_call else 'use'}"
            + (f" in {r.scope}" if r.scope else "")
            + _leads_to(r, len(definitions))
            for r in self.graph.references(symbol)
        ]
        return (
            f"Defined:\n{_limited(defined, 'definitions')}\n"
            f"Used:\n{_limited(used, 'uses') or 'nowhere in the indexed files'}"
        )

    def file_dependencies(self, path: str) -> str:
        if not self.graph.has_file(path):
            raise ToolError(f"{path} is not an indexed file. Use list_files to see what exists.")
        found = self.graph.dependencies(path)
        imports = [f"{target} (line {line})" for line, target in found.imports]
        dependents = [f"{name} (distance {distance})" for distance, name in found.dependents]
        return (
            f"Imports:\n{_limited(imports, 'imports') or 'no files of this repository'}\n"
            f"External:\n{_limited(found.external, 'packages') or 'none'}\n"
            f"Used by:\n{_limited(dependents, 'files') or 'no other file'}"
        )

    def list_files(self, pattern: str) -> str:
        paths = [p for (p,) in self.index.db.execute("SELECT path FROM files ORDER BY path")]
        matching = [p for p in paths if fnmatch(p, pattern)]
        return _limited(matching, "files") or "No files match."


def _leads_to(use: Reference, definitions: int) -> str:
    if not use.linked:
        return " (same name; may be another definition)"
    if definitions == 1:
        return ""
    return " of " + " or ".join(f"{d.qualname} at {d.path}:{d.start}" for d in use.targets)
