Verdict: PASS
Fingerprint: 3986b4507caf5407

Confirmation review, of HEAD 6737251. It covers the changes since 85df6d9, which are only in `workspace.py` and `test_fix.py`. Other checks are from the first three reviews.

## Criteria
- F007-AC1: met. `test_F007_AC1_*` cover the request for a missing part and the failure afterwards, and fail when edits without effect count as changes.
- F007-AC2: met. `test_F007_AC2_*` cover line endings, missing final newlines, subfolders and attributes. `test_F007_AC2_links_made_by_the_setup_are_not_written_through` fails when the check for links out of the copy is removed, and when removal follows links. `test_F007_AC2_a_link_in_place_of_the_copy_is_not_followed` fails when either of the new checks is removed, and `test_F007_AC2_closing_removes_all_it_can` fails without the fallback in `close`.
- F007-AC3: met. `test_F007_AC3_*` cover unsafe paths and names, secrets, ignored and hidden files, links, case differences and content that isn't text.
- F007-AC4: met. `test_F007_AC4_*` cover the copy, credentials, git-hook variables, the time limit and the message without a test command. They now also fail when the `LC_ALL` handling is removed.
- F007-AC5: met. `test_F007_AC5_*` cover both runs, the reset between them, corrections, interruptions, read-only files and read-only folders. Undoing either read-only fix fails a test.
- F007-AC6: met. `test_F007_AC6_*` fails when the check is removed.
- F007-AC7: met. `test_F007_AC7_*` cover the new branch, the draft, the explanation, the token and the refusals. `test_F007_AC7_ignored_folders_and_strict_line_endings` fails without `--force`, and without `core.safecrlf=false`.
- F007-AC8: met. `test_F007_AC8_*` cover the file, the JSON, and failures to save or publish.

## Must fix
None.

All three items of the second review are fixed, and so are two notes of the third:
- With a junction or a folder link in place of the copy or the saved original, `apply` and `set_up` now stop, and the linked folder stays unchanged.
- With files held open, `close` removes everything else except the folders around them and an emptied read-only folder. It didn't follow junctions, folder links, file links or broken links to an outside folder. A second `close` after releasing the files removed the rest.

In the third review, links to an outside folder in many places inside the copy also led to no change outside.

## Notes
- If a command replaces the temporary folder that contains the copy (`repointel-...`) with a link, `close` follows it and empties the linked folder. A command would have to do this on purpose, so it doesn't block. Checking `self._parent` for a link at the start of `close` would prevent it.
- When the setup links a folder out of the copy and Claude proposes a file in it, the refusal comes after Claude's work and only the cause is shown. The proposal is lost.
- On Windows, deleting a read-only hard link clears the read-only attribute of the outside file it shares. Its content is not changed.
- From reading only, for Linux and macOS: links are unlinked and never followed, `chmod` is used only on real folders and on new files, and a file link at the target is replaced. A folder owned by another user, such as one made by Docker, makes the reset fail, and the result is then reported as unfinished.
- Ctrl+C during a correction discards the result, and with `--json` an interruption is reported only on stderr. Both are accepted.
- Not tried: real GitHub, the real Claude API, Linux and macOS.
