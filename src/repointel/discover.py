"""Decide which files of a repository may be read and indexed."""

import os
import re
import subprocess
from collections.abc import Iterator
from fnmatch import fnmatch
from pathlib import Path

from repointel.parsing import language_of
from repointel.programs import find_program, git_environment

MAX_BYTES = 1_000_000
MAX_LINE_BYTES = 5_000  # longer lines mean minified or generated content

SKIP_DIRS = {
    ".git", ".hg", ".svn", ".repointel", ".venv", "venv", "node_modules", "__pycache__",
    "dist", "build", "target", "vendor", ".mypy_cache", ".pytest_cache", ".ruff_cache",
}  # fmt: skip
LOCK_PATTERNS = (
    "*.lock", "*.lockb", "*.lock.hcl", "package-lock.json", "packages.lock.json",
    "npm-shrinkwrap.json", "pnpm-lock.yaml", "go.sum", "go.work.sum",
    "*.lockfile",
)  # fmt: skip
SECRET_PATTERNS = (
    ".env", ".env.*", ".env-*", ".env_*", ".envrc", "*.env", "*.pem", "*.key", "*.ppk", "*.p12",
    "*.pfx", "*.jks", "*.keystore", "*.tfvars", "*.tfvars.json", "*.tfstate", "*.tfstate.*",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", ".netrc", "_netrc", ".npmrc", ".pypirc",
    ".pgpass", ".git-credentials", ".htpasswd", "service-account*.json",
)  # fmt: skip
SAFE_ENV_EXAMPLES = {".env.example", ".env.sample", ".env.template"}
# `secrets.yaml` holds values, but `secrets.py` is code.
SECRET_STEMS = {"secret", "secrets", "credential", "credentials"}
# A header followed by key data, possibly inside a string where line breaks are written `\\n`.
# A header alone is not a key: code that reads keys mentions it too.
# Each header line ends at exactly one line break, so matching time stays linear.
PRIVATE_KEY = re.compile(
    rb"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----"
    rb"(?:\s|\\+[rn]|[\"'+,])*"
    rb"(?:[A-Za-z-]{1,40}: [^\n\\]*(?:\n|\\+[rn])(?:\s|\\+[rn])*){0,10}"
    rb"[A-Za-z0-9+/=]{16}"
)


class DiscoveryError(Exception):
    """The files of a repository can't be listed safely."""


def is_secret(name: str) -> bool:
    """Whether a file name suggests credentials."""
    lowered = name.lower()
    if lowered in SAFE_ENV_EXAMPLES:
        return False
    if lowered.split(".")[0] in SECRET_STEMS and language_of(lowered) is None:
        return True
    return any(fnmatch(lowered, pattern) for pattern in SECRET_PATTERNS)


def _is_lock_file(name: str) -> bool:
    return any(fnmatch(name.lower(), pattern) for pattern in LOCK_PATTERNS)


def _git_files(root: Path) -> list[str] | None:
    """Tracked and untracked-but-not-ignored files, or None outside a git repository."""
    git = find_program("git")
    problem = "git is not installed"
    if git:
        result = subprocess.run(
            # fsmonitor can name a program to run, so never honour the repository's setting.
            [git, "-c", "core.fsmonitor=false", "ls-files", "-z",
             "--cached", "--others", "--exclude-standard"],
            cwd=root, capture_output=True, check=False, env=git_environment(),
        )  # fmt: skip
        if result.returncode == 0:
            return sorted({os.fsdecode(name) for name in result.stdout.split(b"\0") if name})
        problem = result.stderr.decode("utf-8", "replace").strip()
    if any((folder / ".git").exists() for folder in (root, *root.parents)):
        # Without git there is no telling which files are ignored, and those can be private.
        raise DiscoveryError(f"git could not list the files of {root}: {problem}")
    return None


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
    if _is_lock_file(parts[-1]) or is_secret(parts[-1]):
        return False
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            return False
    # Also catches links is_symlink() doesn't report, such as Windows junctions.
    return current.resolve().is_relative_to(root.resolve())


def is_linked(root: Path, relative: str) -> bool:
    """Whether a symbolic link or a Windows junction leads to a path. root must be resolved."""
    return (root / relative).resolve() != root / relative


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
    return None if PRIVATE_KEY.search(data) else data


def repository_files(root: Path) -> list[str]:
    """Paths of the files that belong to the repository, whether or not they are indexed."""
    names = _git_files(root)
    return names if names is not None else list(_walk_files(root))


def source_files(root: Path) -> Iterator[tuple[str, bytes]]:
    """Yield (relative path, content) for every file worth indexing."""
    for relative in repository_files(root):
        data = read_source(root, relative)
        if data is not None:
            yield relative, data
