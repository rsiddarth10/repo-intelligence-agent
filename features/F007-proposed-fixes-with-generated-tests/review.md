Verdict: FAIL
Fingerprint: 908b2e245f7ad727

## Criteria
- F007-AC1: not met. The request for a missing part and the failure afterwards work and are tested (`test_F007_AC1_*`), but an edit that changes nothing counts as the source change (Must fix 5).
- F007-AC2: not met. The user's files stay untouched, and CRLF, missing final newlines, new, empty and non-ASCII files apply with `core.autocrlf` true, false and input. The patch does not apply for a subfolder of a repository, or for files marked `-diff` or `binary` (Must fix 1 and 2). Neither case has a test.
- F007-AC3: partly met. Secrets, ignored files, dot-folders, outside paths and hidden existing files are refused, and removing any of those checks fails a test. Names that Windows or git can't store are accepted and then end the run (Must fix 6).
- F007-AC4: met. `test_F007_AC4_*` fail when the command runs in the user's folder, or gets the credentials or git-hook variables, and cover the time limit and the "not run" message. The default of 600 seconds itself is untested.
- F007-AC5: not met. The order of the runs, two corrections, the output and the exit code are tested, but a fix without effect can be reported as verified (Must fix 3), and an API error during a correction discards everything (Must fix 4).
- F007-AC6: met. `test_F007_AC6_*` fails when the check is removed, and the `{tests}` runs fail when the exception is removed.
- F007-AC7: met apart from Must fix 3, which lets an unproven fix be published. `test_F007_AC7_*` fail when the pull request isn't a draft, the push goes to main, the token isn't passed to the push, or names and issue numbers aren't neutralised.
- F007-AC8: met. `test_F007_AC8_*` fail when the patch or the verification is left out of the JSON, and cover failures to save and publish.

## Must fix
1. src/repointel/workspace.py:83 (`patch`): for a subfolder of a git repository (`repointel fix ./packages/app "..."`), paths in the patch are relative to the subfolder. `git apply` there prints nothing, exits 0 and changes nothing (`-v` shows "Skipped patch"). At the top it fails with "No such file or directory". Only `--directory=packages/app` works, and nothing says so.
2. src/repointel/workspace.py:45: the copy's attributes don't override `-diff` or `binary`. With `cart.py -diff` in `.gitattributes`, the patch says "Binary files a/cart.py and b/cart.py differ", so the fix isn't in it and `git apply` refuses it. The command still says "Verified" and exits 0. A new file containing a NUL character has the same result.
3. src/repointel/fix.py:80 (`verify`) and workspace.py:68 (`apply`): files written by the run without the fix are still there in the run with it. A golden-file test that writes its expected file and fails the first time (as pytest-regressions does) passes the second time, whatever the fix does. Changing `sum(items[1:])` to `sum(list(items[1:]))` was reported as "Verified", exited 0 and was opened as a pull request with `--pr`. The two runs must start from the same state.
4. src/repointel/fix.py:112 (`propose_fix`): if the Claude API fails during a correction (connection, rate limit, answer cut off), only the error is shown. The cause, the proposal and the test output that already exist are lost, and `--output` isn't written. AC5 asks for what remains unproven to be reported.
5. src/repointel/fix.py:73 (`_missing`): `edit_file` with `new_text` equal to `old_text`, or an edit that is later undone, counts as a source change. Without `--test-command`, the command prints a patch with only a test and exits 0. AC1 requires asking once and then failing.
6. src/repointel/changes.py:65 (`_require_editing`) and :99 (`create_file`): on Windows these are accepted and then stop the command after Claude's work, with everything lost: `aux.py`, `tests/con.py`, `NUL.txt`, `lpt1`, `tests/x.` ("invalid path" or "did not match any files"), and `Tests/test_cart.py` when the folder is called `tests`. `tests/test_a.py` and `tests/Test_a.py` together silently overwrite each other. Content with a lone surrogate ends in a UnicodeEncodeError traceback. Claude should get a tool error instead.

## Notes
- An OSError while publishing (such as a full disk) isn't caught. With `--json`, the finished result is lost.
- `--test-command ""` runs an empty command, uses both corrections, says NOT VERIFIED and exits 0.
- If the test command itself runs `git add -A`, the result is "Verified" with an empty patch, because the patch is compared with the copy's index.
- A file in the folder that another program has locked ends in a PermissionError traceback, before Claude is called.
- With `core.autocrlf` and `core.safecrlf` both true, the commit for `--pr` fails. The patch is still shown.
- Windows junctions in a git repository are followed when copying, so files from outside end up in the temporary copy. They don't get into the patch. A junction to a folder inside the repository can be written through.
- From reading only: two runs on the same GitHub repository share one download, so another run with a different `--ref` can change the commit the pull request is based on. The test command gets `LC_ALL=C`, which can change results on Linux. The test command is published in the pull request, so the README could warn against putting passwords in it.
- No test fails without `--no-ext-diff` in the patch or `--force` when adding files to the commit.
- README: the described behaviour matches, except that "the tests must fail without the fix and pass with it" is not enough proof because of Must fix 3. `chunks` doesn't build or use the index, although the table says the other commands do.
- Not tried: real GitHub, the real Claude API, Linux and macOS.
