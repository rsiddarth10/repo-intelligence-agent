Verdict: FAIL
Fingerprint: dd86c10c81f41773

Second review, of HEAD 12a07a3. It covers the changes since 4038e78 and what they affect. Other checks are from the first review.

## Criteria
- F007-AC1: met. `test_F007_AC1_*` cover the request for a missing part and the failure afterwards, and fail when edits without effect count as changes.
- F007-AC2: not met in one case: a new file can be written outside the temporary copy (Must fix 3). The patch now applies for subfolders (also with spaces, brackets, quotes and non-ASCII names, CRLF and empty new files) and for files marked `-diff`, `binary` or `working-tree-encoding`. Undoing any of these fixes fails a test.
- F007-AC3: met. Reserved names, trailing dots, long paths, junctions, names that differ only in case, NUL and lone surrogates are refused, and `test_F007_AC3_*` fail when the case or link check is removed.
- F007-AC4: met. `test_F007_AC4_*` now also cover the default time limit and an empty command.
- F007-AC5: met, except that a proposal for a read-only file is lost (Must fix 2). `test_F007_AC5_*` fail when the copy isn't reset before a run, when the state after the setup isn't kept, and when an interruption or the last verification isn't passed on.
- F007-AC6: met. `test_F007_AC6_*`.
- F007-AC7: not met. A verified fix to a tracked file in an ignored folder can't be published (Must fix 1). No test covers it.
- F007-AC8: met. `test_F007_AC8_*` also cover an OSError while publishing.

## Must fix
1. src/repointel/pull_request.py:69: `git add` lost its `--force`. If the fix edits a tracked file inside an ignored folder (`gen/` in `.gitignore`, `gen/cart.py` committed with `git add -f`), git refuses with "The following paths are ignored by one of your .gitignore files: gen". The fix is verified, but `--pr` always fails and no pull request is opened. This is new in 12a07a3. My earlier note that no test needs `--force` asked for a test, not for its removal.
2. src/repointel/workspace.py:94 (`apply`): copying keeps the read-only attribute, so writing the change to a read-only file raises PermissionError. With `cart.py` read-only, as Perforce or lockable Git LFS files are, the command shows the cause and "Permission denied" and exits 1. The proposal Claude finished is lost, and `--output` isn't written.
3. src/repointel/workspace.py:94 (`apply`): it writes through links that `--setup-command` made. After `mklink /J tests <folder outside>`, a proposed `tests/test_a.py` is created in the outside folder and stays there. This needs a setup that links in a folder missing from the copy, such as a submodule, but it then changes the user's own files. A path that leads outside the copy must be refused.

## Fixed since the first review
All six earlier findings. I repeated their reproductions or checked the tests that cover them.

## Notes
- If the first run leaves a read-only folder, or a process that still holds a file open, the reset fails on Windows. The proposal and patch are kept and the exit code is 1, but the text says "the tests were not run. Use --test-command to run them", although they were.
- From reading only: on Linux and macOS, `_unlink` calls `chmod` after a PermissionError, and that follows a symbolic link, so the mode of a file outside the copy could change. It needs a link inside a read-only folder.
- Ctrl+C during a correction still discards the result, because only `Exception` is caught.
- With `--json`, an interruption is reported only on stderr.
- No test fails when the `LC_ALL` handling or `core.safecrlf=false` is removed.
- Accepted as is: two simultaneous runs share one GitHub download, and the test command is quoted in the pull request. The README mentions the second.
- README: the changed parts match the behaviour.
- Not tried: real GitHub, the real Claude API, Linux and macOS.
