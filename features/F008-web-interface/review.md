Verdict: FAIL
Fingerprint: e06ad70ac98ee188

Review of HEAD 62977f5. Behaviour was tried on Windows with a real server, real commands and headless Chrome. Linux and macOS were judged by reading only. Tests were checked by breaking the code in a copy.

## Criteria
- F008-AC1: met. `test_F008_AC1_*` in `tests/test_ui.py` fail when the server listens on all addresses, when `--no-browser` is ignored, and when a used port is shared (that run hung until the time limit).
- F008-AC2: met. `test_F008_AC2_*` in `tests/test_ui.py` cover the arguments of all six commands and run `search`, `deps` and `refs` for real. The page tests of the same name fail when the branch, effort, issue or `no_vectors` is dropped. A GitHub URL was tried by hand against a local repository. See the third item under Must fix for long texts.
- F008-AC3: not met. Progress, Stop, a closed page and Ctrl+C work for an ordinary command, and `test_F008_AC3_*` fail when only the main process is killed or the temporary folder isn't passed on. Commands that use GitHub or start processes of their own are not ended cleanly. See the first two items under Must fix.
- F008-AC4: met. `test_F008_AC4_*` fail without the check of the secret, of the host name, without `--`, without `-P`, with options as separate arguments, and with a weaker content policy. The page test fails when text or code is inserted as HTML. In Chrome, HTML in code and in an answer was shown as text.
- F008-AC5: met. The page test fails when the text about cost is removed and when opening a tool starts it.
- F008-AC6: met. `test_F008_AC6_*` in `tests/test_ui.py` covers `pr` and `output`; the page test covers the warning and that a test command is sent only if typed.
- F008-AC7: met. `test_F008_AC7_json_output` checks the content for all three commands.
- F008-AC8: not met for long texts, see the third item under Must fix. Otherwise `test_F008_AC8_*` and the page tests fail when the error is hidden, cut, or replaces the result.
- F008-AC9: met. A wheel built from a copy contains the page, and rebuilding the page gave identical files. CI rebuilds it and checks for differences. `test_F008_AC9_*` checks that the page is served from the package.

## Must fix
- `src/repointel/ui.py:121-125` with `src/repointel/github.py:134`: stopping during a GitHub download makes that repository unusable. The kill leaves `.git/index.lock` in the cached copy, outside the temporary folder. Every later command on that URL, in the page and the terminal, fails with "index.lock: File exists" until the user deletes the file. Reproduced in 2 of 2 tries: run `refs` on a GitHub URL that isn't cached, close the connection during the checkout, then run it again.
- `src/repointel/ui.py:121-125` with `src/repointel/workspace.py:148-176`: Stop doesn't end everything the command started.
  - Linux and macOS, from reading: `Workspace.run` starts the test or setup command in a session of its own. `kill_tree` kills only the process group of the `repointel` command, with SIGKILL, so its own cleanup doesn't run either. The repository's test command goes on after Stop, a closed page or Ctrl+C.
  - Windows, reproduced: `taskkill /T` misses a process whose parent has exited, such as a daemon started by a test command. After Stop, that process was still running 25 seconds later. The whole temporary copy of the repository stayed, and `TemporaryDirectory` ended in a `RecursionError` that filled the terminal with about 340 KB of traceback.
  - The AC3 test uses a direct child in the same group, so it finds neither.
- `src/repointel/ui.py:298`: a long text gives a wrong error on Windows. `Popen` fails with an `OSError` when the command line exceeds about 32,000 characters, and `except OSError` treats that as a closed page. The reply is empty, so the page says "The connection to repointel was lost. Is it still running?". Reproduced with texts of 33,000 and 99,000 characters; 20,000 works. Pasting a log into Investigate or Fix is enough, and `MAX_REQUEST` allows it. The same handler hides any other failure to start the command or create the temporary folder.

## Notes
- Errors in option values come as a drawn box in the steps, and the page only says "stopped unexpectedly (exit code 2)". The page's own fields hardly allow such values.
- `search --limit` is accepted by the server, but the page has no field for it.
- Pressing Enter in the issue number or test command field submits the form, and so starts a paid run without a click on the button.
- After Stop, the keyboard focus is lost, because the Stop button disappears. The page says "1 steps".
- When a client disconnects during a refusal, a traceback appears in the terminal.
- Not covered by a test: reading the unread body before a refusal, and the text that says which of several definitions a reference belongs to. Removing either one passes.
- Suspected, not confirmed: on Linux and macOS, two threads that end the same process at once can make `killpg` raise, and `Runs.close` would then skip the remaining commands. Closing the terminal window instead of pressing Ctrl+C may leave commands running. Two tools on the same GitHub URL at the same time share one cached copy and can collide.
- The README matches the behaviour.
- Not tried: real GitHub, the real Claude API, a screen reader, Linux and macOS.
