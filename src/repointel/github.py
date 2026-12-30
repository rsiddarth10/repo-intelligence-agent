"""Fetch repositories and issues from GitHub."""

import base64
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx2

from repointel.embedding import cache_home
from repointel.programs import find_program, git_environment

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

API = "https://api.github.com"
MAX_COMMENTS = 50
REJECTED = "GitHub rejected the token. Check GITHUB_TOKEN, GH_TOKEN or `gh auth status`."
_SHORT_HASH = re.compile(r"[0-9a-f]{4,39}", re.IGNORECASE)
_URL = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com/([a-z0-9][\w-]*)/([\w.-]+?)(?:\.git)?/?",
    re.IGNORECASE | re.ASCII,
)
_REMOTE = re.compile(
    r"(?:https?://(?:[^@/]+@)?(?:www\.)?github\.com(?::\d+)?/"
    r"|ssh://(?:git@)?(?:ssh\.)?github\.com(?::\d+)?/"
    r"|(?:git@)?github\.com(?:-[\w-]+)?:/?)"  # an SSH alias such as github.com-work
    r"([a-z0-9][\w-]*)/([\w.-]+?)(?:\.git)?/?",
    re.IGNORECASE | re.ASCII,
)


class GitHubError(Exception):
    """Something about GitHub the user can act on."""


@dataclass(frozen=True)
class Repo:
    owner: str
    name: str

    def __str__(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def clone_url(self) -> str:
        return f"https://github.com/{self}.git"


def _repo(match: re.Match[str] | None) -> Repo | None:
    if match is None or match[2] in {".", ".."}:
        return None
    return Repo(match[1], match[2])


def parse_url(text: str) -> Repo | None:
    return _repo(_URL.fullmatch(text))


def find_token() -> str | None:
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        if token := os.environ.get(name, "").strip():
            if not re.fullmatch(r"[!-~]+", token):
                raise GitHubError(f"{name} contains characters that no token has. Set it again.")
            return token
    if gh := find_program("gh"):
        command = [gh, "auth", "token", "--hostname", "github.com"]
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode == 0:
            return result.stdout.strip() or None
    return None


def run_git(folder: Path, *arguments: str, token: str | None = None, strip: bool = True) -> str:
    """Run git on a repository without prompting, running hooks, or exposing the token."""
    git = find_program("git")
    if git is None:
        raise GitHubError("git is not installed.")
    settings = {
        "core.fsmonitor": "false",
        "core.hooksPath": os.devnull,
        "core.longpaths": "true",
        "credential.helper": "",  # forget the configured ones, which can open a window
        "http.followRedirects": "false",  # they would carry the token along
    }
    if token:
        credentials = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        # Limited to github.com, and passed through the environment because other users of the
        # computer can see command lines.
        settings["http.https://github.com/.extraHeader"] = f"Authorization: Basic {credentials}"
    environment = {
        **git_environment(),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",  # set but empty: don't look for another program that asks
        "GIT_SSH_COMMAND": "ssh -o BatchMode=yes",
        "GIT_LFS_SKIP_SMUDGE": "1",
    }
    environment["GIT_CONFIG_COUNT"] = str(len(settings))
    for i, (key, value) in enumerate(settings.items()):
        environment[f"GIT_CONFIG_KEY_{i}"] = key
        environment[f"GIT_CONFIG_VALUE_{i}"] = value
    result = subprocess.run(
        [git, *arguments], cwd=folder, env=environment, capture_output=True, check=False
    )
    if result.returncode != 0:
        raise GitHubError(result.stderr.decode("utf-8", "replace").strip() or "git failed.")
    output = result.stdout.decode("utf-8", "replace")
    return output.strip() if strip else output


def fetch(repo: Repo, ref: str | None = None, token: str | None = None) -> Path:
    """Download the latest commit, or the given ref, and return its folder."""
    folder = cache_home() / "repositories" / repo.owner.lower() / repo.name.lower()
    folder.mkdir(parents=True, exist_ok=True)
    if ref is not None and (ref.startswith("-") or ":" in ref):
        raise GitHubError(f"{ref} is not a valid branch, tag or commit.")
    (folder / ".git").mkdir(exist_ok=True)
    with _only_user(folder / ".git"):
        _download(repo, ref, token, folder)
    return folder


@contextmanager
def _only_user(git_folder: Path) -> Iterator[None]:
    """Let one command at a time change a downloaded copy, and undo what a stopped one left."""
    with open(git_folder / "repointel", "a+b") as lock:
        while not _try_lock(lock.fileno()):
            time.sleep(0.2)
        # Whoever made these is gone. The system released the lock above when it ended.
        for pattern in ("*.lock", "objects/pack/tmp_*", "objects/*/tmp_obj_*"):
            for left in git_folder.glob(pattern):
                with suppress(OSError):  # git explains it better if one is in the way
                    left.chmod(0o600)  # Windows doesn't delete read-only files
                    left.unlink()
        yield


def _try_lock(file: int) -> bool:
    """Lock an open file until it is closed."""
    try:
        if sys.platform == "win32":
            os.lseek(file, 0, os.SEEK_SET)
            msvcrt.locking(file, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        return False
    return True


def _download(repo: Repo, ref: str | None, token: str | None, folder: Path) -> None:
    run_git(folder, "init", "--quiet")

    def download(wanted: str) -> None:
        run_git(folder, "fetch", "--quiet", "--depth=1", "--no-tags", "--no-recurse-submodules",
                "--end-of-options", repo.clone_url, wanted, token=token)  # fmt: skip

    try:
        try:
            download(ref or "HEAD")
        except GitHubError as error:
            # Git can only ask for a commit by its full hash.
            if not (ref and _SHORT_HASH.fullmatch(ref) and _is_unknown_ref(str(error))):
                raise
            download(GitHub(token).full_hash(repo, ref) or ref)
    except GitHubError as error:
        raise GitHubError(_explain_fetch(repo, ref, str(error), bool(token))) from error
    # This copy belongs to the program, so nothing of the user's can be lost here.
    run_git(folder, "checkout", "--quiet", "--force", "--detach", "FETCH_HEAD")
    run_git(folder, "clean", "--quiet", "-ffdx")


def _is_unknown_ref(message: str) -> bool:
    lowered = message.lower()
    return "couldn't find remote ref" in lowered or "not our ref" in lowered


def _explain_fetch(repo: Repo, ref: str | None, message: str, has_token: bool) -> str:
    lowered = message.lower()
    if _is_unknown_ref(message):
        return f"{repo} has no branch, tag or commit called {ref}." if ref else f"{repo} is empty."
    refused = any(m in lowered for m in ("could not read username", "authentication failed"))
    if has_token and refused:  # GitHub answers "not found" when a valid token has no access
        return REJECTED
    if any(m in lowered for m in ("not found", "could not read username", "authentication failed")):
        return (
            f"{repo} doesn't exist or you don't have access."
            " For a private repository, set GITHUB_TOKEN or sign in with `gh auth login`."
        )
    return f"Could not download {repo}: {message}"


def origin(folder: Path) -> Repo | None:
    """The GitHub repository a local folder was cloned from."""
    try:
        url = run_git(folder, "remote", "get-url", "origin")
    except GitHubError:
        return None
    return _repo(_REMOTE.fullmatch(url))


@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    body: str
    comments: list[tuple[str, str]] = field(default_factory=list)  # (author, text)
    left_out: int = 0  # comments after the first ones


class GitHub:
    """The parts of GitHub's API this program uses."""

    def __init__(self, token: str | None, transport: httpx2.BaseTransport | None = None) -> None:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "repointel",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        # Redirects are off by default, so the token can't be carried to another host.
        self._http = httpx2.Client(base_url=API, headers=headers, timeout=30, transport=transport)

    def request(self, method: str, path: str, **arguments: Any) -> Any:
        try:
            response = self._http.request(method, path, **arguments)
        except httpx2.HTTPError as error:
            raise GitHubError(f"GitHub could not be reached: {error}") from error
        if response.is_success:
            try:
                return response.json()
            except ValueError as error:
                raise GitHubError("GitHub sent an answer that can't be read. Try again.") from error
        status = response.status_code
        if status == 401:
            raise GitHubError(REJECTED)
        limited = response.headers.get("x-ratelimit-remaining") == "0"
        if status == 429 or (status == 403 and limited):
            raise GitHubError(
                "GitHub's rate limit was reached. Wait, or set GITHUB_TOKEN for a higher limit."
            )
        if status in {301, 307, 308}:
            raise GitHubError("The repository was renamed or moved. Use its current URL.")
        if status in {404, 410}:
            raise GitHubError("not found, or you don't have access")
        try:
            detail = response.json().get("message", "")
        except ValueError:
            detail = ""
        raise GitHubError(f"GitHub returned an error ({status}). {detail}".strip())

    def full_hash(self, repo: Repo, short: str) -> str | None:
        """The hash of the commit that a shortened one stands for, or None if there is none."""
        try:
            return str(self.request("GET", f"/repos/{repo}/commits/{short}")["sha"])
        except GitHubError as error:
            if str(error).startswith(("not found", "GitHub returned an error (422)")):
                return None
            raise  # such as the rate limit, which says nothing about the commit

    def issue(self, repo: Repo, number: int) -> Issue:
        base = f"/repos/{repo}/issues/{number}"
        try:
            found = self.request("GET", base)
        except GitHubError as error:
            if str(error).startswith("not found"):
                raise GitHubError(f"Issue {number} of {repo}: {error}.") from error
            raise
        comments = []
        if found["comments"]:
            rows = self.request("GET", f"{base}/comments", params={"per_page": MAX_COMMENTS})
            comments = [
                ((row["user"] or {}).get("login", "unknown"), row["body"] or "") for row in rows
            ]
        left_out = max(0, found["comments"] - len(comments))
        return Issue(number, found["title"], found["body"] or "", comments, left_out)
