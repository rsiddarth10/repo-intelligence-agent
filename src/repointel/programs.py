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
