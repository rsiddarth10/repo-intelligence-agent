"""Publish a verified fix as a draft pull request."""

import re
import secrets
import shutil
import tempfile
from pathlib import Path
from urllib.parse import quote

from repointel.fix import Fix
from repointel.github import GitHub, GitHubError, Repo, run_git

BODY = """\
{description}

## Cause
{cause}

## Verification
`{command}` failed with only the new tests, and passed with the fix.

---
Written by Claude through repointel. \
Please review it like any other change.{closes}
"""


def _quiet(text: str) -> str:
    """Stop @names in generated text from notifying people, and `fixes #1` from closing issues."""
    text = re.sub(r"@(?=[A-Za-z0-9])", "@\u200b", text)
    text = re.sub(r"\b(GH-|(?:issues|pull|discussions)/)(?=\d)", "\\1\u200b", text, flags=re.I)
    return re.sub(r"#(?=\d)", "#\u200b", text)


def base_branch(github: GitHub, repo: Repo, ref: str | None) -> str:
    """The branch a pull request would go to. Fails if one can't be opened."""
    details = github.request("GET", f"/repos/{repo}")
    if not details.get("permissions", {}).get("push", True):
        raise GitHubError(f"You don't have permission to push a branch to {repo}.")
    base: str = ref or details["default_branch"]
    try:
        github.request("GET", f"/repos/{repo}/branches/{quote(base)}")
    except GitHubError as error:
        if not str(error).startswith("not found"):
            raise
        raise GitHubError(
            f"A pull request needs a branch as its base, and {base} isn't one."
        ) from error
    return base


def open_pull_request(
    github: GitHub, repo: Repo, folder: Path, base: str, fix: Fix,
    title: str, issue: int | None, token: str | None,
) -> str:  # fmt: skip
    """Push one commit to a new branch and return the pull request's URL."""
    if not fix.verified or fix.verification is None:
        raise GitHubError("Only a verified fix can become a pull request.")
    branch = f"repointel/{f'issue-{issue}' if issue else 'fix'}-{secrets.token_hex(4)}"
    subject = _quiet(" ".join(title.split()))[:72]
    parent = Path(tempfile.mkdtemp(prefix="repointel-pr-"))
    tree = parent / "tree"
    try:
        run_git(folder, "worktree", "add", "--quiet", "--detach", str(tree), "HEAD")
        for path, content in fix.changes.items():
            target = tree / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        run_git(tree, "-c", "core.safecrlf=false", "add", "--force", "--", *fix.changes)
        run_git(tree, "commit", "--quiet", "--no-gpg-sign", "-m", subject)
        run_git(tree, "push", "--quiet", repo.clone_url, f"HEAD:refs/heads/{branch}", token=token)
    except GitHubError as error:
        raise GitHubError(f"The fix could not be pushed to {repo}: {error}") from error
    finally:
        shutil.rmtree(parent, ignore_errors=True)
        run_git(folder, "worktree", "prune")
    body = BODY.format(
        description=_quiet(fix.description),
        cause=_quiet(fix.cause.text),
        command=fix.verification.command.replace("`", "'"),
        closes=f"\n\nFixes #{issue}" if issue else "",
    )
    fields = {"title": subject, "body": body, "head": branch, "base": base, "draft": True}
    try:
        created = github.request("POST", f"/repos/{repo}/pulls", json=fields)
    except GitHubError as error:
        raise GitHubError(
            f"The branch {branch} was pushed, but the pull request could not be opened: {error}"
        ) from error
    return str(created["html_url"])
