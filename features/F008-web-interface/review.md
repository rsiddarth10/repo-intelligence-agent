Verdict: PASS
Fingerprint: 181f69c81ad854a4

Third review, of HEAD 58d0e26. It covers the changes since 02f646f, which are in `ui.py`, `github.py`, `cli.py` and their tests. Criteria without changes are taken from the first two reviews. Tried on Windows with a real server; the Linux and macOS code was judged by reading only.

## Criteria
- F008-AC1: met. `test_F008_AC1_*` cover the address, the browser, the options and a used port.
- F008-AC2: met. `test_F008_AC2_*` cover the arguments of all six commands and run `search`, `deps` and `refs` for real. The page tests cover the forms and results.
- F008-AC3: met. `test_F008_AC3_closing_waits_for_a_command_that_is_being_stopped` fails when `close` doesn't wait. `test_F008_AC3_a_stopped_download_leaves_nothing_in_the_way` fails when partial packs, partial objects or lock files stay, and when read-only files aren't handled. The tests for processes and temporary folders were checked in the earlier reviews. What a stopped download leaves in the cache is removed later, see Notes.
- F008-AC4: met. `test_F008_AC4_*` cover the secret, the host name, options, other files and the content policy; the page test covers HTML.
- F008-AC5: met. The page tests cover the text about cost, opening a tool, and Enter in a field.
- F008-AC6: met. `test_F008_AC6_*` and the page test cover pull requests, files, the warning and the test command.
- F008-AC7: met. `test_F008_AC7_json_output` checks all three commands.
- F008-AC8: met. `test_F008_AC8_*` cover the message, a result before an error, long text and a command that can't start.
- F008-AC9: met. The first review built a wheel and rebuilt the page with identical files. CI and the gates compare them.

## Must fix
None.

Both items of the second review are fixed:
- Ctrl+C 0.5, 1, 1.5, 2 and 2.5 seconds after closing the page, with a repository of 3,000 files and a running test command: nothing stayed in 5 of 5 tries, and the server ended within 2 seconds. The same holds with the page still open, and with Ctrl+C right after the request was sent (one try each).
- A download stopped while the pack was growing (2 tries) and one stopped during the checkout: the next run succeeded and removed all leftovers. Three runs at once on one URL succeeded.

No deadlock found: `close` waits without holding the lock, commands are stopped outside it, and a request that arrives during closing is refused. All 129 tests of `test_ui.py` and `test_github.py` pass.

## Notes
- After a stopped download, the partial pack stays in the program's own cache until the same repository is used again. It can be as large as the repository, but it no longer adds up.
- A second Ctrl+C, SIGTERM or SIGHUP during closing interrupts the cleanup. From reading only: some terminals may send SIGHUP twice when their window is closed. Ignoring these signals once closing has begun would prevent it.
- `close` gives up after 60 seconds, so a folder that can't be removed doesn't block the exit.
- From reading, for Linux and macOS: a test or setup command that has finished but left a background process in its own session isn't followed, so that process survives Stop. It is the same in the terminal.
- Not tried: real GitHub, the real Claude API, a screen reader, Linux and macOS.
