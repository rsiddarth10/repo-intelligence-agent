"""Decide which files of a repository may be read and indexed."""

import os
import subprocess
from collections.abc import Iterator
from fnmatch import fnmatch
from pathlib import Path

MAX_BYTES = 1_000_000
MAX_LINE_BYTES = 5_000  # longer lines mean minified or generated content

SKIP_DIRS = {
    ".git", ".hg", ".svn", ".repointel", ".venv", "venv", "node_modules", "__pycache__",
    "dist", "build", "target", "vendor", ".mypy_cache", ".pytest_cache", ".ruff_cache",
}  # fmt: skip
LOCK_FILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock",
    "pipfile.lock", "cargo.lock", "go.sum", "composer.lock", "gemfile.lock",
}  # fmt: skip
SECRET_PATTERNS = (
    ".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", ".netrc", ".npmrc", ".pypirc",
    "credentials", "credentials.json", "service-account*.json", "secrets.*", ".htpasswd",
)  # fmt: skip
SAFE_ENV_EXAMPLES = {".env.example", ".env.sample", ".env.template"}


def is_secret(name: str) -> bool:
    lowered = name.lower()
    if lowered in SAFE_ENV_EXAMPLES:
        return False
    return any(fnmatch(lowered, pattern) for pattern in SECRET_PATTERNS)


def _git_files(root: Path) -> list[str] | None:
    """Tracked and untracked-but-not-ignored files, or None outside a git repository."""
    try:
        result = subprocess.run(
            # fsmonitor can name a program to run, so never honour the repository's setting.
            ["git", "-c", "core.fsmonitor=false", "ls-files", "-z",
             "--cached", "--others", "--exclude-standard"],
            cwd=root, capture_output=True, check=False,
        )  # fmt: skip
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return sorted({os.fsdecode(name) for name in result.stdout.split(b"\0") if name})


def _walk_files(root: Path) -> Iterator[str]:
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            yield (Path(folder) / name).relative_to(root).as_posix()


def is_allowed(root: Path, relative: str) -> bool:
    """Whether a path may be shown at all, judged by name and location, not content."""
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or ".." in parts:
        return False
    if any(part in SKIP_DIRS for part in parts[:-1]):
        return False
    if parts[-1].lower() in LOCK_FILES or is_secret(parts[-1]):
        return False
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            return False
    # Also catches links is_symlink() doesn't report, such as Windows junctions.
    return current.resolve().is_relative_to(root.resolve())


def read_source(root: Path, relative: str) -> bytes | None:
    """The file's content, or None when it should not be indexed."""
    if not is_allowed(root, relative):
        return None
    path = root / relative
    try:
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data or any(len(line) > MAX_LINE_BYTES for line in data.split(b"\n")):
        return None
    return data


def source_files(root: Path) -> Iterator[tuple[str, bytes]]:
    """Yield (relative path, content) for every file worth indexing."""
    names = _git_files(root)
    for relative in names if names is not None else _walk_files(root):
        data = read_source(root, relative)
        if data is not None:
            yield relative, data
