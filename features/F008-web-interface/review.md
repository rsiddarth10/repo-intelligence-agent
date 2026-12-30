Verdict: FAIL
Fingerprint: 2caca4d3ceb66c0d

Second review, of HEAD 02f646f. It covers the changes since 62977f5 and repeats the three failures of the first review. Criteria without changes are taken from the first review. Tried on Windows with a real server; the Linux and macOS code was judged by reading only.

## Criteria
- F008-AC1: met. Unchanged since the first review.
- F008-AC2: met. Unchanged, except that arguments now go through a file. The three commands that need no Claude ran for real in the tests.
- F008-AC3: not met, because temporary files can stay behind. See Must fix. Ending processes now works: `test_F008_AC3_stopping_ends_processes_whose_parent_is_gone` fails without the job object, `test_F008_AC3_a_stopped_download_leaves_nothing_in_the_way` fails when lock files stay, and `test_F008_AC3_downloads_of_the_same_repository_take_turns` fails without the lock.
- F008-AC4: met. The checks are unchanged. The arguments file is in a folder that only the user can open, and `--` still precedes the text.
- F008-AC5: met. The new page test covers Enter in a field of a Claude tool, and that Enter still works in Search.
- F008-AC6: met. Unchanged.
- F008-AC7: met. Unchanged.
- F008-AC8: met. Texts of 33,000 and 99,000 characters reach the command. `test_F008_AC8_a_command_that_cant_start_is_reported` fails when the error is hidden.
- F008-AC9: met. Unchanged; the gates cover the rebuilt page.

## Must fix
- `src/repointel/ui.py:130-142`: Ctrl+C soon after closing the page or pressing Stop leaves the temporary copy of the repository behind for good. The request's thread has already taken the command out of `_running`, so `close` has nothing to wait for. The program exits and ends that daemon thread in the middle of `_remove`. Reproduced in 5 of 5 tries with a repository of 3,000 small files: `fix` with a running test command, close the connection, Ctrl+C after 0.5 to 2.5 seconds. Between 872 and 4,899 entries stayed. `close` has to wait for commands that another thread is ending. The first version also left files; the first review missed it because it used a tiny repository.
- `src/repointel/github.py:139-140`: stopping a download leaves git's partial pack in the cached copy, `.git/objects/pack/tmp_pack_*`. The next download succeeds but doesn't remove it, so each stopped download can add a file of up to the size of the repository. Reproduced: 21 MB stayed after closing the connection, and was still there after the next successful run. Only `.git/*.lock` is removed. The first review didn't report this.

## Fixed since the first review
- A download stopped with `index.lock` or `shallow.lock` present: the next run on the same URL succeeds. Three runs at once on one URL all succeeded.
- A process whose parent has exited: it and the temporary folder were gone within 1 second, in 2 of 2 tries, without a traceback.
- Long text: see AC8.
- Ctrl+C with the page still open left nothing in 3 of 3 tries with 3,000 files.

## Linux and macOS, from reading
- SIGTERM becomes `SystemExit` in the command, which runs the `finally` in `Workspace.run` and kills the test command's session. That comes before the slow removal of the copy, so the 5 seconds are enough for it. SIGKILL to the group then ends git and its helpers. This path looks right.
- A test or setup command that has finished but left a background process in its own session isn't followed: `Workspace.run` kills the session only while the command itself is running. Such a process survives Stop. It is the same in the terminal, and Windows ends it.
- If the command is busy in native code for more than 5 seconds, SIGKILL ends it without its cleanup. No test command runs at that time.

## Notes
- Suspected, not confirmed: `left.unlink()` can raise `PermissionError` on Windows while a git process of a just-stopped command still holds the file. `_repo_root` catches only `GitHubError`, so that would be a traceback.
- Suspected, not confirmed: on Linux and macOS, closing the terminal window ends the server without its cleanup, and a running test command would go on.
- While waiting for another download of the same repository, the page shows only "Fetching owner/name".
- Not tried: real GitHub, the real Claude API, Linux and macOS.
