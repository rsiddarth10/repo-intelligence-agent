Verdict: FAIL
Fingerprint: 04e9ffb2a8cc0ef9

## Criteria
- F006-AC1: not fully met. `test_F006_AC1_*` cover the listed URL forms, rejects, and an existing folder winning. Owners with an underscore are rejected (must fix 7).
- F006-AC2: not fully met. Updates and deletions work and are tested, and I confirmed force pushes, a changed default branch, file/folder swaps, light and annotated tags and full commits. Short commits fail (must fix 6). Tags, commits and `--ref` on `search` and `index` are untested (must fix 8).
- F006-AC3: not met. The token is not on command lines or in the cached repository, but it can be printed (must fix 3) and can go to another host after a redirect (must fix 4). The `gh` sign-in and passing the token on are untested (must fix 8).
- F006-AC4: behaviour met. The exactly-one rule is tested. The successful path for a local folder is untested (must fix 8); it worked in my run, also from a subfolder.
- F006-AC5: met. `test_F006_AC5_*` check the unpredictable marker, the shortening note, comments and left-out comments. A 30,000 character body with 80 comments was marked and shortened correctly.
- F006-AC6: met. `test_F006_AC4_AC6_investigate_an_issue_end_to_end` checks the requested parts and the evidence. In my run a false citation was marked NOT VERIFIED after one correction round.
- F006-AC7: not met. A rejected token gives a wrong message when downloading (must fix 5), and a missing repository can open a sign-in prompt instead of an error (must fix 2). The other cases gave clear messages and exit code 1.
- F006-AC8: met. The live test indexes a real repository and looks up a symbol. I did not rerun it, but fetched octocat/Hello-World anonymously, by branch and by full commit.

## Must fix
1. src/repointel/github.py:73 (`run_git` environment): inherited `GIT_DIR`, `GIT_WORK_TREE` and `GIT_INDEX_FILE` are kept, so `checkout --force` and `clean -ffdx` run on the user's own repository. This is data loss.
   - With `GIT_DIR` and `GIT_WORK_TREE` exported for a repository with a modified, a staged and an untracked file, `repointel chunks https://github.com/o/gd1` deleted all three, detached HEAD and left only the fetched files.
   - With only an ordinary post-commit hook in a linked worktree (git sets `GIT_DIR` and `GIT_INDEX_FILE` there), the user's worktree ended with a detached HEAD on the fetched commit and a replaced index.
   - Remove git's repository variables from the environment.
2. src/repointel/github.py:73: git can still prompt. `GIT_TERMINAL_PROMPT=0` does not turn off `GIT_ASKPASS`, `SSH_ASKPASS` or credential helpers. Against a fake github.com that answers 401 (as GitHub does for missing repositories), git ran the askpass program for a user name and password, with and without a token, and ran the configured helper. Git Bash login shells here set `SSH_ASKPASS=/mingw64/bin/git-askpass.exe`, and Git for Windows configures `credential.helper=manager`, so a mistyped repository name can open a dialog and wait. I did not start the real dialogs.
3. src/repointel/github.py:151: the token is printed when it contains a line break. With `GITHUB_TOKEN=$'SECRET\ntok'`, `investigate https://github.com/o/n --issue 3` prints `Error: GitHub could not be reached: Illegal header value b'Bearer SECRET\ntok'`. A token with a non-ASCII character raises an uncaught UnicodeEncodeError in `GitHub.__init__`. Check the token's characters first.
4. src/repointel/github.py:72: git carries the token across a redirect. A fake github.com answering `info/refs` with a 301 to `https://evil.example` made git send `x-access-token:<token>` to evil.example in both following POST requests, because the header is chosen once from the first URL. This needs github.com itself to redirect elsewhere, which I have not seen it do, but AC3 says only github.com. `http.followRedirects=false` closes it; renamed repositories then need a message like the API's.
5. src/repointel/github.py:112: a rejected token is reported as a missing repository. With an invalid `GITHUB_TOKEN`, `repointel chunks https://github.com/octocat/Hello-World` (public, real GitHub) says "doesn't exist or you don't have access. For a private repository, set GITHUB_TOKEN". An expired token therefore breaks every public repository with misleading advice.
6. src/repointel/github.py:99: short commits don't work, and the message is untrue. `--ref 7fd1a60` on octocat/Hello-World says "has no branch, tag or commit called 7fd1a60", while the full hash works. Resolve it, or say that the full hash is needed.
7. src/repointel/github.py:19: `https://github.com/alice_corp/n` is rejected as "not a folder or a GitHub URL". Enterprise managed users have an underscore in their name. `_REMOTE` already accepts it.
8. tests/test_github.py: parts of the criteria are untested. Each of these changes leaves the file's tests passing:
   - AC2: `--ref` only accepting branches; `--ref` ignored by `search` or `index`; no `git clean`; no `--force`.
   - AC3: the `gh` lookup removed or its command wrong; the token not passed from the CLI to `fetch`, from `fetch` to git, or to the API.
   - AC4: `--issue` ignoring a local folder's `origin`; the issue number fixed at 7; the description replaced by nothing.
   - AC5: `investigate` sending the issue without the untrusted-data wrapper.
   - AC7: `GitHubError` from an issue not caught by the CLI; timeouts not caught; status 429 not recognised.
   - Protections: hooks allowed; terminal prompts allowed.

## Notes
- Long paths: with a cache folder of the default length, a repository containing a 193 character path can't be used ("Filename too long"); 153 works. `core.longpaths=true` should help.
- Names that differ only in case: `A.py` and `a.py` become one entry, `A.py` with the content of `a.py`.
- One file name Windows doesn't allow (`nul/x`) makes the whole repository fail with git's "invalid path". A repository called `aux` fails too.
- A leftover `index.lock` blocks a cached repository until it is deleted by hand; git's message names the file. A file in use gives an error, and the next run recovers.
- Files with `working-tree-encoding=UTF-16` in `.gitattributes` silently disappear from the index.
- Origins not recognised: `ssh://git@ssh.github.com:443/o/n.git`, `ssh://git@github.com:22/...`, `git@github.com:/o/n`, `https://www.github.com/...`, `https://GitHub.com/...`. `https://GitHub.com/o/n` is also rejected as an argument.
- `https://github.com/o/.git` and names with non-ASCII letters pass the URL check and fail later.
- A 200 reply that isn't JSON, or an error whose JSON is a list, crashes with a traceback.
- `--issue` on a renamed repository stops with a clear message, although downloading it works.
- A 429 while downloading shows git's text and doesn't mention the rate limit.
- No code from a fetched repository ran: hooks in `nul/` and `dev/null/`, `.gitattributes` filters with a `.gitconfig`, `.lfsconfig`, symlinks, `.gitmodules`, and files called `git.exe`, `git-lfs.exe`, `sh.exe` and `gh.exe`.
