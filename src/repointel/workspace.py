"""A temporary copy of a repository in which proposed changes can be tried."""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from repointel.discover import repository_files
from repointel.github import run_git
from repointel.programs import git_environment

TIME_LIMIT = 600
OUTPUT_TAIL = 6_000
_CREDENTIALS = ("ANTHROPIC_", "GITHUB_TOKEN", "GH_TOKEN", "GH_ENTERPRISE", "GITHUB_ENTERPRISE")


@dataclass(frozen=True)
class Run:
    passed: bool
    output: str


class Workspace:
    """Copies the files git knows about, so the user's folder is never touched."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.folder = Path(tempfile.mkdtemp(prefix="repointel-"))
        self._applied: dict[str, bytes | None] = {}  # path -> original content
        try:
            for relative in repository_files(root):
                source, target = root / relative, self.folder / relative
                if source.is_file() and not source.is_symlink():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
            run_git(self.folder, "init", "--quiet")
            # Compare exact bytes, whatever the repository's attributes say about line endings.
            info = self.folder / ".git" / "info"
            info.mkdir(exist_ok=True)
            (info / "attributes").write_text("* -text -filter -ident\n")
            run_git(self.folder, "add", "--all", "--force")
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        def make_writable(function: object, path: str, _: object) -> None:
            # Git marks its objects read-only, which stops Windows from deleting them.
            try:
                os.chmod(path, 0o700)
                os.unlink(path)
            except OSError:
                pass  # a leftover in the temporary folder is harmless

        shutil.rmtree(self.folder, onerror=make_writable)

    def apply(self, changes: dict[str, bytes]) -> None:
        """Make the copy equal to the original plus exactly these changes."""
        for path, original in self._applied.items():
            target = self.folder / path
            if original is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(original)
        self._applied = {}
        for path, content in changes.items():
            target = self.folder / path
            self._applied[path] = target.read_bytes() if target.exists() else None
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)

    def patch(self) -> str:
        """The applied changes as a patch for `git apply`."""
        if not self._applied:
            return ""
        run_git(self.folder, "add", "--force", "--intent-to-add", "--", *self._applied)
        try:
            return run_git(
                self.folder, "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames",
                "--src-prefix=a/", "--dst-prefix=b/", "--", *self._applied, strip=False,
            )  # fmt: skip
        finally:
            new = [path for path, original in self._applied.items() if original is None]
            if new:
                run_git(self.folder, "rm", "--quiet", "--cached", "--force", "--", *new)

    def run(self, command: str, time_limit: float = TIME_LIMIT) -> Run:
        """Run a command the user asked for. It has the user's rights, but not the credentials."""
        environment = {
            key: value
            for key, value in git_environment().items()  # so that git in a test stays in the copy
            if not key.upper().startswith(_CREDENTIALS)
        } | {"CI": "1", "PYTHONDONTWRITEBYTECODE": "1"}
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
                    _kill_tree(process)
            size = log.seek(0, os.SEEK_END)
            log.seek(max(0, size - OUTPUT_TAIL))
            output = log.read().decode("utf-8", "replace").replace("\r\n", "\n").strip()
        if timed_out:
            output += f"\n[stopped after {time_limit:g} seconds]"
        return Run(process.returncode == 0 and not timed_out, output)


def _kill_tree(process: "subprocess.Popen[bytes]") -> None:
    """Stop a command and everything it started."""
    if sys.platform == "win32":  # spelled this way so that mypy checks each branch
        taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
        subprocess.run([str(taskkill), "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()
