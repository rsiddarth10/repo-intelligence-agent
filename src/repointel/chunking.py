"""Split files into chunks that follow the structure of the code."""

from dataclasses import dataclass

from repointel.parsing import Symbol, language_of, parse, symbols_in

MAX_LINES = 120
# A class up to this size is more useful whole than cut into its methods.
WHOLE_CLASS_LINES = 40


@dataclass(frozen=True)
class Chunk:
    """A run of lines from one file. Lines are 1-based and inclusive."""

    path: str
    start: int
    end: int
    kind: str
    name: str
    text: str


@dataclass(frozen=True)
class ParsedFile:
    path: str
    language: str | None
    symbols: list[Symbol]
    chunks: list[Chunk]


def split_lines(source: bytes) -> list[str]:
    return [line.removesuffix("\r") for line in source.decode("utf-8", "replace").split("\n")]


def _units(symbols: list[Symbol]) -> list[Symbol]:
    """The symbols that get chunks of their own: outermost functions and small classes."""
    units: list[Symbol] = []
    covered = 0
    for symbol in symbols:
        if symbol.end <= covered:
            continue
        is_function = symbol.kind in {"function", "method"}
        if is_function or symbol.end - symbol.start < WHOLE_CLASS_LINES:
            units.append(symbol)
            covered = symbol.end
    return units


def _enclosing(symbols: list[Symbol], line: int) -> Symbol | None:
    """The innermost symbol containing a line."""
    inside = [s for s in symbols if s.start <= line <= s.end]
    return max(inside, key=lambda s: (s.start, -s.end), default=None)


def chunk_file(path: str, source: bytes) -> ParsedFile:
    lines = split_lines(source)
    language = language_of(path)
    symbols = symbols_in(parse(language, source)) if language else []
    chunks: list[Chunk] = []

    def add(start: int, end: int, kind: str, name: str) -> None:
        while start <= end and not lines[start - 1].strip():
            start += 1
        while end >= start and not lines[end - 1].strip():
            end -= 1
        for first in range(start, end + 1, MAX_LINES):
            last = min(first + MAX_LINES - 1, end)
            text = "\n".join(lines[first - 1 : last])
            if text.strip():
                chunks.append(Chunk(path, first, last, kind, name, text))

    def add_gap(start: int, end: int) -> None:
        """Lines outside any unit: imports, module code, and the headers of large classes."""
        run_start, owner = start, None
        for line in range(start, end + 1):
            current = _enclosing(symbols, line)
            if line == start:
                owner = current
            elif current != owner:
                add(run_start, line - 1, *_label(owner, language))
                run_start, owner = line, current
        if start <= end:
            add(run_start, end, *_label(owner, language))

    next_line = 1
    for unit in _units(symbols):
        start = max(unit.start, next_line)
        add_gap(next_line, start - 1)
        add(start, unit.end, unit.kind, unit.qualname)
        next_line = max(next_line, unit.end + 1)
    add_gap(next_line, len(lines))
    return ParsedFile(path, language, symbols, chunks)


def _label(owner: Symbol | None, language: str | None) -> tuple[str, str]:
    if owner is not None:
        return owner.kind, owner.qualname
    return ("module" if language else "text"), ""
