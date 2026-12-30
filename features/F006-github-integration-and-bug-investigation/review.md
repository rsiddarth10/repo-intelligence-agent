Verdict: PASS
Fingerprint: 503e220f99652704

## Criteria
- F006-AC1: met. `test_F006_AC1_*` in tests/test_github.py cover the URL forms, rejects, a command given a URL, and an existing folder winning.
- F006-AC2: met. `test_F006_AC2_*` cover updates, deletions, branches, tags, full and short commits, and `--ref` on every command. They fail when the token isn't passed on for a short commit, and when `git clean` or `--force` is removed. Short commits also work on real GitHub.
- F006-AC3: met. `test_F006_AC3_*` cover the three token sources, the scope, arguments, storage, malformed tokens and redirects.
- F006-AC4: met. `test_F006_AC4_*` cover the exactly-one rule, origins, and a description and a local folder's issue reaching Claude.
- F006-AC5: met. `test_F006_AC5_*` cover title, body, comments, the unpredictable marker and the shortening note. Dropping the body from the report now fails a test.
- F006-AC6: met. `test_F006_AC6_investigate_an_issue_end_to_end` fails when the cause, trigger or suggested change is no longer asked for, when the investigation prompt isn't used, when the citation check is skipped, and when a correct citation is refused. Refusing wrong citations is shared code that the F005 tests cover.
- F006-AC7: met. `test_F006_AC7_*` and the refusals in `test_F006_AC2_tags_and_commits` cover each failure. I also ran a short commit through the CLI with the API answering 401, 403, 404, 409, 422, 429, 500, a redirect or HTML, and with no connection or a timeout. Each gave a fitting message and exit code 1, and only 404 and 422 said that the commit doesn't exist.
- F006-AC8: met. The live test passes without a token.

## Must fix
None.

Both items of the second review are fixed:
- Undoing the `full_hash` fix, or treating 404 or 422 as another error, fails a test.
- Each of these changes now fails a test: dropping the issue body, not passing the token for a short commit, and removing the askpass, credential helper, hooks, terminal prompt, `BatchMode` or `core.longpaths` setting.

The third review covered the changes from 14da0a1 to ed76d04 and what they affect. This confirmation is for HEAD 76c5a00, where the only change in src, tests and factory is the new name of the AC6 test. Other checks are from the earlier reviews.

## Notes
- A 429 while git downloads still shows git's text without mentioning the rate limit.
- A short commit of a renamed repository stops with "renamed or moved. Use its current URL", although a branch or full hash works.
- `GIT_SSH_COMMAND` overrides a user's own SSH command or key setting. This matters only to people who rewrite github.com URLs to SSH.
- `GIT_CONFIG_COUNT` and `GIT_CONFIG_PARAMETERS` are ignored for local folders too, so a `safe.directory` given that way doesn't apply.
- `git://github.com/...` origins are not recognised.
- On Windows, names that differ only in case become one entry, and one file name Windows doesn't allow makes the whole repository fail.
- The live test fails when an invalid `GITHUB_TOKEN` is set.
- Not tried: a real private repository, the real `gh` sign-in, and Linux or macOS.
