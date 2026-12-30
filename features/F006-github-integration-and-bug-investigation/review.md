Verdict: FAIL
Fingerprint: 9c12fac45fe2e7ba

## Criteria
- F006-AC1: met. `test_F006_AC1_*` cover the URL forms, rejects, and an existing folder winning. Owners with underscores and `GitHub.com` now work.
- F006-AC2: behaviour met. Tests cover updates, deletions, branches, tags, full and short commits, and `--ref` on every command. Short commits work on real GitHub. Passing the token for a short commit is untested (must fix 2).
- F006-AC3: met. Tests cover all three token sources, the scope, arguments, storage, malformed tokens and redirects. Against a fake github.com that redirects to another host, git no longer contacts that host.
- F006-AC4: met. `test_F006_AC4_*` cover the exactly-one rule, origins, and a description and a local folder's issue reaching Claude.
- F006-AC5: behaviour met, but nothing tests that the issue's body is given to Claude (must fix 2).
- F006-AC6: met. `test_F006_AC4_AC6_investigate_an_issue_end_to_end` checks the requested parts and the evidence, and skipping the citation check makes a test fail.
- F006-AC7: not met. With a short commit, the rate limit, a server error and a network failure are reported as a missing commit (must fix 1). The other cases are clear and tested; a refused token is now named, also on real GitHub.
- F006-AC8: met. The live test passes when run without a token.

## Must fix
1. src/repointel/github.py, `full_hash` (new in this commit): every API error is swallowed, so a commit that exists is reported as missing. I served a repository from a fake github.com and passed the short hash of its HEAD without a token. With the API answering 403 and `x-ratelimit-remaining: 0`, 500, or failing to connect, `fetch` says "o/ok has no branch, tag or commit called 8e0a2d8". Unauthenticated users share a low hourly limit per address, so the rate limit is realistic. Only treat "no such commit" (404 and 422) as missing and let the other errors through.
2. tests/test_github.py: these tests pass when the behaviour they should cover is broken.
   - AC5: removing `issue.body` from `issue_report` passes. The body is only checked on the `Issue` object, never in the report or prompt.
   - AC2/AC3: `GitHub(None).full_hash(...)` passes, although short commits of private repositories would stop working.
   - AC7: removing `GIT_ASKPASS=""` passes `test_F006_AC7_git_never_asks_for_a_password`. Git config keeps the single quotes around the `askpass` path, so the program can never start. Without the quotes the test fails as it should.
   - Hooks: removing `core.hooksPath` passes `test_F006_AC2_own_copy_is_restored_and_hooks_do_not_run`. The hook runs, but `git clean` deletes its `hook_ran` file. Writing the marker inside `.git` makes the test fail as it should.

## Earlier items
1. Inherited git variables: fixed. With `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR` and `GIT_OBJECT_DIRECTORY` set, and in a real post-commit hook of a linked worktree, the user's files, branch and index were unchanged.
2. Prompting: fixed. No askpass program or credential helper ran on a 401, including a helper configured for github.com. The askpass test is ineffective, see must fix 2.
3. Malformed token printed: fixed.
4. Token following redirects: fixed. Renamed repositories still work with git: github.com answers for docker/docker (now moby/moby) without a redirect.
5. Refused token: fixed.
6. Short commits: fixed, apart from must fix 1.
7. Owners with underscores: fixed.
8. Untested parts: fixed, apart from must fix 2.

## Notes
- Removing `GIT_TERMINAL_PROMPT`, `ssh -o BatchMode=yes` or `core.longpaths` isn't noticed by the tests. A 238 character path now works.
- `GIT_SSH_COMMAND` overrides a user's own SSH command or key setting. This matters only to people who rewrite github.com URLs to SSH.
- `GIT_CONFIG_COUNT` and `GIT_CONFIG_PARAMETERS` are now ignored for local folders too, so a `safe.directory` given that way no longer applies.
- A 429 while downloading still shows git's text without mentioning the rate limit.
- `git://github.com/...` origins are not recognised.
- Not changed since the first review: names that differ only in case become one entry, and one file name Windows doesn't allow makes the whole repository fail.
