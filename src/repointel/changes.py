"""Tools that let the agent propose edits without touching any file."""

import re
from pathlib import PurePosixPath

from repointel.discover import is_allowed, is_linked, read_source, repository_files
from repointel.embedding import Embedder
from repointel.github import GitHubError, run_git
from repointel.index import Index
from repointel.tools import TOOLS, CodeTools, ToolError, tool

MAX_FILE_CHARACTERS = 200_000
# Changed paths can end up in the user's test command, so nothing a shell could interpret.
_SAFE_PATH = re.compile(r"[A-Za-z0-9_][\w.+-]*(/[A-Za-z0-9_][\w.+-]*)*", re.ASCII)
MAX_PATH = 200
# Windows can't create files with these names, whatever their extension.
_RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.IGNORECASE)
_TEST_FOLDERS = {"test", "tests", "__tests__", "spec", "specs"}
_TEST_FILE = re.compile(
    r"(test_.*|.*_test|conftest)\.\w+|.*\.(test|spec)\.\w+|\w*(Test|Tests|IT)\.java"
)

EDIT_TOOLS = [
    tool(
        "edit_file",
        "Propose replacing a piece of text in an existing file. The text must occur exactly once,"
        " so include enough surrounding lines. Returns the edited part with its new line numbers.",
        path=("string", "Path relative to the repository root."),
        old_text=("string", "The exact current text, without line numbers."),
        new_text=("string", "The text to put in its place."),
    ),
    tool(
        "create_file",
        "Propose a new file.",
        path=("string", "Path relative to the repository root."),
        content=("string", "The complete content."),
    ),
]


def _unix(text: str) -> str:
    return text.replace("\r\n", "\n")


def _folders(path: str) -> list[str]:
    return [str(parent) for parent in PurePosixPath(path).parents][:-1]


def is_test(path: str) -> bool:
    pure = PurePosixPath(path)
    return bool(_TEST_FOLDERS & set(pure.parts[:-1]) or _TEST_FILE.fullmatch(pure.name))


class ChangeTools(CodeTools):
    """Reading tools that see the proposed edits, plus tools to make them."""

    def __init__(self, index: Index, embedder: Embedder | None = None) -> None:
        super().__init__(index, embedder)
        # Offered from the start, because changing the tools midway would discard Claude's
        # cached context, but refused until the cause has been established.
        self.definitions = [*TOOLS, *EDIT_TOOLS]
        self.editing = False
        self.proposed: dict[str, str] = {}  # path -> new content, with \n line endings
        self._before: dict[str, str] = {}  # the same for the existing files among them
        self._crlf: set[str] = set()
        self._run |= {"edit_file": self.edit_file, "create_file": self.create_file}

    def file_lines(self, path: str) -> list[str]:
        if path in self.proposed:
            lines = self.proposed[path].split("\n")
            return lines[:-1] if len(lines) > 1 and not lines[-1] else lines
        return super().file_lines(path)

    def _require_editing(self, path: str) -> None:
        if not self.editing:
            raise ToolError("Not yet. Explain the cause first; you will be asked for the fix next.")
        root = self.index.root
        if (
            not _SAFE_PATH.fullmatch(path)
            or len(path) > MAX_PATH
            or any(p.endswith(".") or _RESERVED.fullmatch(p) for p in path.split("/"))
            or not is_allowed(root, path)
            or is_linked(root.resolve(), path)
        ):
            raise ToolError(
                f"{path} can't be changed. Use an ordinary path inside the repository, without"
                " spaces, special characters, links, names that Windows reserves, or folders that"
                " start with a dot."
            )

    def edit_file(self, path: str, old_text: str, new_text: str) -> str:
        self._require_editing(path)
        old_text, new_text = _unix(old_text), _unix(new_text)
        current = self.proposed.get(path)
        if current is None:
            current = self._before[path] = self._original(path)
        if not old_text or current.count(old_text) != 1:
            count = current.count(old_text) if old_text else 0
            raise ToolError(f"old_text occurs {count} times in {path}; it must occur exactly once.")
        first = current[: current.index(old_text)].count("\n") + 1
        self._propose(path, current.replace(old_text, new_text))
        last = first + new_text.count("\n") + 3
        return "Proposed. The file now reads:\n" + self.read_file(path, max(1, first - 3), last)

    def _original(self, path: str) -> str:
        source = read_source(self.index.root, path) if self.graph.has_file(path) else None
        if source is None:
            raise ToolError(f"{path} is not an indexed file. Use create_file for a new one.")
        try:
            text = source.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ToolError(f"{path} is not UTF-8 text, so it can't be edited.") from error
        if "\r\n" in text:
            if text.count("\r\n") != text.count("\n"):
                raise ToolError(f"{path} mixes line endings, so it can't be edited safely.")
            self._crlf.add(path)
            text = text.replace("\r\n", "\n")
        return text

    def create_file(self, path: str, content: str) -> str:
        self._require_editing(path)
        exists = (self.index.root / path).exists() and path not in self.proposed
        if exists or self.graph.has_file(path):
            raise ToolError(f"{path} already exists. Use edit_file to change it.")
        if clash := self._differs_in_case(path):
            raise ToolError(f"{path} can't be created: {clash} differs from it only in case.")
        if any(
            folder in self.proposed or (self.index.root / folder).is_file()
            for folder in _folders(path)
        ) or any(other.startswith(f"{path}/") for other in self.proposed):
            raise ToolError(f"{path} can't be created: a file and a folder would share a name.")
        if self._is_ignored(path):
            raise ToolError(f"{path} can't be created, because the repository ignores it.")
        self._propose(path, _unix(content))
        return f"Proposed new file {path} with {content.count(chr(10)) + 1} lines."

    def _differs_in_case(self, path: str) -> str | None:
        """An existing file or folder that Windows and macOS would take for a part of the path."""
        files = {*repository_files(self.index.root), *self.proposed}
        known = files.union(*(_folders(file) for file in files))
        folded = {name.casefold(): name for name in known}
        for part in [*_folders(path), path]:
            if part not in known and part.casefold() in folded:
                return folded[part.casefold()]
        return None

    def _is_ignored(self, path: str) -> bool:
        try:
            run_git(self.index.root, "check-ignore", "--quiet", "--", path)
        except GitHubError:  # not ignored, or not a git repository
            return False
        return True

    def _propose(self, path: str, content: str) -> None:
        if len(content) > MAX_FILE_CHARACTERS:
            raise ToolError(f"{path} would become too large.")
        if "\0" in content or any("\ud800" <= character <= "\udfff" for character in content):
            raise ToolError(f"{path} would contain characters that don't belong in a text file.")
        self.proposed[path] = content

    def changes(self) -> dict[str, bytes]:
        """The proposed files as they should be written."""
        return {
            path: (text.replace("\n", "\r\n") if path in self._crlf else text).encode()
            for path, text in sorted(self.proposed.items())
            if text != self._before.get(path)  # such as an edit that was undone
        }
