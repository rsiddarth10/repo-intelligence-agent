"""Split files into chunks that follow the structure of the code."""

from dataclasses import dataclass, field, replace

from repointel.parsing import Symbol, iter_definitions, language_of, parse
from repointel.references import Binding, Import, Use, extract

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
    imports: list[Import] = field(default_factory=list)
    uses: list[Use] = field(default_factory=list)
    bindings: list[Binding] = field(default_factory=list)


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


def _owners(symbols: list[Symbol], line_count: int) -> list[Symbol | None]:
    """The innermost symbol containing each line; index 0 is unused."""
    owners: list[Symbol | None] = [None] * (line_count + 1)
    for symbol in symbols:  # outer symbols come first, so inner ones overwrite them
        owners[symbol.start : symbol.end + 1] = [symbol] * (symbol.end + 1 - symbol.start)
    return owners


def _split_point(symbols: list[Symbol], first: int, last: int) -> int:
    """The last line of a part, moved up so it doesn't cut a function that fits in one."""
    moved = True
    while moved:
        moved = False
        for s in symbols:
            fits = s.kind in {"function", "method"} and s.end - s.start < MAX_LINES
            if fits and first < s.start <= last < s.end:
                last, moved = s.start - 1, True
    return last


def chunk_file(path: str, source: bytes) -> ParsedFile:
    lines = split_lines(source)
    language = language_of(path)
    symbols: list[Symbol] = []
    imports: list[Import] = []
    uses: list[Use] = []
    bindings: list[Binding] = []
    if language:
        root = parse(language, source)
        definitions = list(iter_definitions(root, source))
        symbols = [symbol for _, symbol in definitions]
        imports, uses, bindings, local = extract(language, root, definitions)
        symbols = [replace(s, is_local=True) if s in local else s for s in symbols]
    owners = _owners(symbols, len(lines))
    chunks: list[Chunk] = []

    def add(start: int, end: int, kind: str, name: str) -> None:
        while start <= end and not lines[start - 1].strip():
            start += 1
        while end >= start and not lines[end - 1].strip():
            end -= 1
        while start <= end:
            last = min(start + MAX_LINES - 1, end)
            if last < end:
                last = _split_point(symbols, start, last)
            text = "\n".join(lines[start - 1 : last])
            if text.strip():
                chunks.append(Chunk(path, start, last, kind, name, text))
            start = last + 1

    def add_gap(start: int, end: int) -> None:
        """Lines outside any unit: imports, module code, and the headers of large classes."""
        run_start, owner = start, None
        for line in range(start, end + 1):
            current = owners[line]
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
    return ParsedFile(path, language, symbols, chunks, imports, uses, bindings)


def _label(owner: Symbol | None, language: str | None) -> tuple[str, str]:
    if owner is not None:
        return owner.kind, owner.qualname
    return ("module" if language else "text"), ""
