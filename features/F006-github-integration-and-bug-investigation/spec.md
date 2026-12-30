# F006: GitHub integration and bug investigation

## Problem
The code people want to understand is often on GitHub, not on their disk, and bugs are reported as GitHub issues.

## Behaviour
Every command that takes a folder also takes a GitHub URL; the repository is downloaded to the user's cache and kept up to date. `repointel investigate <repo> "<bug>"` has Claude find the root cause, with checked evidence. `--issue <number>` uses a GitHub issue as the bug report.

## Acceptance criteria
- **F006-AC1** `https://github.com/owner/name` (also with `.git`, a trailing slash, or without `https://`) works wherever a folder does. An existing folder always wins, and other hosts or malformed URLs are rejected.
- **F006-AC2** Running again fetches the latest commit, and files deleted upstream disappear. `--ref` selects a branch, tag or commit.
- **F006-AC3** Private repositories work with `GITHUB_TOKEN`, `GH_TOKEN` or a `gh` sign-in. The token is sent only to github.com, and never appears in command lines, output, or files.
- **F006-AC4** `investigate` takes a description or `--issue`, and exactly one of them. For a local folder, the issue comes from the repository its `origin` points to.
- **F006-AC5** An issue's title, body and comments are given to Claude marked as untrusted data, and overlong text is shortened with a note.
- **F006-AC6** The result states cause, trigger and suggested change, and its citations are checked as in F005.
- **F006-AC7** A missing repository or issue, a rejected token, the rate limit and network failures each give a clear message and a non-zero exit code.
- **F006-AC8** A real public repository can be fetched and indexed. (live test)

## Out of scope
Writing to GitHub (pull requests are F007), other hosts, submodules and Git LFS content.
