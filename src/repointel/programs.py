"""Find installed programs without trusting the current folder."""

import os
from pathlib import Path


def find_program(name: str) -> str | None:
    """Absolute path of a program on PATH.

    Windows looks in the current folder first, so running plain `git` inside a repository that
    contains a `git.exe` would run the repository's code.
    """
    filename = f"{name}.exe" if os.name == "nt" else name
    here = Path.cwd().resolve()
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(entry.strip('"'))
        if not entry or not folder.is_absolute() or folder.resolve() == here:
            continue
        candidate = folder / filename
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


_KEPT = ("GIT_SSL_", "GIT_AUTHOR_", "GIT_COMMITTER_", "GIT_HTTP_", "GIT_EXEC_PATH",
         "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM")  # fmt: skip


def git_environment() -> dict[str, str]:
    """The environment for running git on a folder of our choice.

    Inside a git hook, variables such as GIT_DIR and GIT_INDEX_FILE point git at another
    repository than the folder it is started in. Others make it print or log what it sends.
    """
    kept = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith("GIT_") or name.upper().startswith(_KEPT)
    }
    return {**kept, "LC_ALL": "C"}
