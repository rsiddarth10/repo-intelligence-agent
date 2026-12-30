"""A temporary copy of a repository in which proposed changes can be tried."""

import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from repointel.discover import is_linked, repository_files
from repointel.github import GitHubError, run_git
from repointel.programs import git_environment

if sys.platform == "win32":
    import _winapi

TIME_LIMIT = 600
OUTPUT_TAIL = 6_000
# `diff` treats every file as text, because a patch can't hold the changes of a binary one.
ATTRIBUTES = "* diff -text -filter -ident !working-tree-encoding\n"
_CREDENTIALS = ("ANTHROPIC_", "GITHUB_TOKEN", "GH_TOKEN", "GH_ENTERPRISE", "GITHUB_ENTERPRISE")


@dataclass(frozen=True)
class Run:
    passed: bool
    output: str


class Workspace:
    """Copies the files git knows about, so the user's folder is never touched."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._parent = Path(tempfile.mkdtemp(prefix="repointel-"))
        self.folder = self._parent / "repository"
        # What `folder` goes back to before each proposal. Tests can leave files behind, and a
        # second run that finds those could pass because of them.
        self._original = self._parent / "original"
        self._changed: list[str] = []
        try:
            self._copy_files()
            run_git(self.folder, "init", "--quiet")
            # Compare exact bytes, whatever the repository's attributes say about its files.
            info = self.folder / ".git" / "info"
            info.mkdir(exist_ok=True)
            (info / "attributes").write_text(ATTRIBUTES)
            run_git(self.folder, "add", "--all", "--force")
            _mirror(self.folder, self._original)
        except BaseException:
            self.close()
            raise

    def _copy_files(self) -> None:
        self.folder.mkdir()
        real = self.root.resolve()
        for relative in repository_files(self.root):
            source, target = real / relative, self.folder / relative
            if source.is_file() and not is_linked(real, relative):
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        def ignore(function: object, path: str, _: object) -> None:
            with suppress(OSError):  # go on, so that as little as possible is left
                _unlink(path)

        try:
            _remove_folder(self._parent)
        except OSError:  # such as a file that a leftover process holds open
            shutil.rmtree(self._parent, onerror=ignore)

    def set_up(self, command: str) -> Run:
        """Run a command whose results every later run starts from."""
        done = self.run(command)
        self._require_real_folders()
        _mirror(self.folder, self._original)
        return done

    def apply(self, changes: dict[str, bytes]) -> None:
        """Make the copy equal to the original plus exactly these changes."""
        self._require_real_folders()
        _mirror(self._original, self.folder)
        self._changed = list(changes)
        for path, content in changes.items():
            target = self.folder / path
            # The setup command can have put a link here that leads to the user's files.
            if not target.parent.resolve().is_relative_to(self.folder.resolve()):
                raise OSError(f"{path} can't be written, because a link leads out of the copy.")
            target.parent.mkdir(parents=True, exist_ok=True)
            mode = None
            if os.path.lexists(target):
                mode = target.stat().st_mode if target.exists() else None
                _unlink(target)  # a new file, in case this one is read-only or a link
            target.write_bytes(content)
            if mode is not None:
                target.chmod(mode | stat.S_IWUSR)

    def _require_real_folders(self) -> None:
        """Resetting deletes files, so stop if a command put a link in the place of the copy."""
        parent = self._parent.resolve()
        if any(is_linked(parent, folder.name) for folder in (self.folder, self._original)):
            raise OSError("The command replaced the temporary copy with a link.")

    def patch(self) -> str:
        """The applied changes as a patch for `git apply`."""
        if not self._changed:
            return ""
        prefix = self._path_in_repository()
        run_git(self.folder, "add", "--force", "--intent-to-add", "--", *self._changed)
        return run_git(
            self.folder, "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames",
            f"--src-prefix=a/{prefix}", f"--dst-prefix=b/{prefix}", "--", *self._changed,
            strip=False,
        )  # fmt: skip

    def _path_in_repository(self) -> str:
        """`git apply` wants paths from the top of the repository, which can be above `root`."""
        try:
            return run_git(self.root, "rev-parse", "--show-prefix", strip=False).rstrip("\n")
        except GitHubError:  # not a git repository
            return ""

    def run(self, command: str, time_limit: float = TIME_LIMIT) -> Run:
        """Run a command the user asked for. It has the user's rights, but not the credentials."""
        # LC_ALL is meant for reading git's messages.
        environment = (
            {key: os.environ[key] for key in ("LC_ALL",) if key in os.environ}
            | {
                key: value
                for key, value in git_environment().items()  # so that git in a test stays in the copy
                if key != "LC_ALL" and not key.upper().startswith(_CREDENTIALS)
            }
            | {"CI": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        )
        with tempfile.TemporaryFile() as log:
            process = subprocess.Popen(
                command, shell=True, cwd=self.folder, env=environment,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
            )  # fmt: skip
            timed_out = False
            try:
                process.wait(time_limit)
            except subprocess.TimeoutExpired:
                timed_out = True
            finally:
                if process.poll() is None:
                    kill_tree(process)
            size = log.seek(0, os.SEEK_END)
            log.seek(max(0, size - OUTPUT_TAIL))
            output = log.read().decode("utf-8", "replace").replace("\r\n", "\n").strip()
        if timed_out:
            output += f"\n[stopped after {time_limit:g} seconds]"
        return Run(process.returncode == 0 and not timed_out, output)


def kill_tree(process: "subprocess.Popen[Any]") -> None:
    """Stop a command and everything it started."""
    if sys.platform == "win32":  # spelled this way so that mypy checks each branch
        taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
        subprocess.run([str(taskkill), "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def _unlink(path: str | Path) -> None:
    try:
        os.unlink(path)
    except PermissionError:  # Git marks its objects read-only, which stops Windows
        if os.name != "nt" or os.path.islink(path):  # chmod would change what a link leads to
            raise
        os.chmod(path, 0o700)
        os.unlink(path)


def _is_link(entry: "os.DirEntry[str]") -> bool:
    return entry.is_symlink() or _is_junction(entry)


def _is_junction(entry: "os.DirEntry[str]") -> bool:
    if sys.platform == "win32":
        tag = entry.stat(follow_symlinks=False).st_reparse_tag
        return tag == stat.IO_REPARSE_TAG_MOUNT_POINT
    return False


def _remove(entry: "os.DirEntry[str]") -> None:
    if _is_link(entry) or not entry.is_dir(follow_symlinks=False):
        _unlink(entry.path)
    else:
        _remove_folder(entry.path)


def _remove_folder(folder: str | Path) -> None:
    """Remove a real folder without following the links in it."""
    os.chmod(folder, 0o700)  # tests can leave read-only folders behind
    with os.scandir(folder) as found:
        entries = list(found)
    for entry in entries:
        _remove(entry)
    os.rmdir(folder)


def _same(a: "os.DirEntry[str]", b: "os.DirEntry[str]") -> bool:
    """Whether b can stay as it is. Folders can, because their content is compared next."""
    if _is_link(a) or _is_link(b):
        return _is_link(a) and _is_link(b) and os.readlink(a.path) == os.readlink(b.path)
    if a.is_dir() or b.is_dir():
        return a.is_dir() and b.is_dir()
    one, other = os.stat(a.path), os.stat(b.path)
    return (one.st_size, one.st_mtime_ns, one.st_mode) == (
        other.st_size, other.st_mtime_ns, other.st_mode,
    )  # fmt: skip


def _mirror(source: Path, target: Path) -> None:
    """Make target an exact copy of source, touching only what differs."""
    target.mkdir(exist_ok=True)
    os.chmod(target, 0o700)
    with os.scandir(source) as found:
        wanted = {entry.name: entry for entry in found}
    with os.scandir(target) as found:
        present = {entry.name: entry for entry in found}
    for name, entry in list(present.items()):
        if name not in wanted or not _same(wanted[name], entry):
            _remove(entry)
            del present[name]
    for name, entry in wanted.items():
        copy = target / name
        if not _is_link(entry) and entry.is_dir():
            _mirror(Path(entry.path), copy)
        elif name not in present:
            _copy(entry, copy)
    shutil.copymode(source, target)


def _copy(entry: "os.DirEntry[str]", copy: Path) -> None:
    if sys.platform == "win32" and _is_junction(entry):
        _winapi.CreateJunction(os.readlink(entry.path).removeprefix("\\\\?\\"), str(copy))
    else:
        shutil.copy2(entry.path, copy, follow_symlinks=False)
