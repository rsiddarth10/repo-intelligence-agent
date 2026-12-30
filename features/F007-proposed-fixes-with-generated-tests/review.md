Verdict: PASS
Fingerprint: 3c2b9a739d5ac0fc

Third review, of HEAD 85df6d9. It covers the changes since 12a07a3 and what they affect. Other checks are from the first two reviews.

## Criteria
- F007-AC1: met. `test_F007_AC1_*` cover the request for a missing part and the failure afterwards, and fail when edits without effect count as changes.
- F007-AC2: met. `test_F007_AC2_*` cover line endings, missing final newlines, subfolders and attributes. `test_F007_AC2_links_made_by_the_setup_are_not_written_through` fails when the check for links out of the copy is removed, and when removal follows links.
- F007-AC3: met. `test_F007_AC3_*` cover unsafe paths and names, secrets, ignored and hidden files, links, case differences and content that isn't text.
- F007-AC4: met. `test_F007_AC4_*` cover the copy, credentials, git-hook variables, the time limit and the message without a test command. They now also fail when the `LC_ALL` handling is removed.
- F007-AC5: met. `test_F007_AC5_*` cover both runs, the reset between them, corrections, interruptions, read-only files and read-only folders. Undoing either read-only fix fails a test.
- F007-AC6: met. `test_F007_AC6_*` fails when the check is removed.
- F007-AC7: met. `test_F007_AC7_*` cover the new branch, the draft, the explanation, the token and the refusals. `test_F007_AC7_ignored_folders_and_strict_line_endings` fails without `--force`, and without `core.safecrlf=false`.
- F007-AC8: met. `test_F007_AC8_*` cover the file, the JSON, and failures to save or publish.

## Must fix
None.

All three items of the second review are fixed.

I put junctions, folder links, file links and broken links to an outside folder into the copy, also inside read-only folders and in place of a real file and folder. Writing, resetting and closing left the outside folder unchanged, including its attributes and times.

## Notes
- If the setup or test command replaces the copy's top folder itself with a link, the next reset follows it: it deletes what is in the linked folder and puts the copy's files there. No ordinary command does this, and the command has the user's rights anyway, so it doesn't block. Because the damage would be large, `_mirror` should refuse a `target` that is a link or junction.
- When the setup links a folder out of the copy and Claude proposes a file in it, the refusal comes after Claude's work and only the cause is shown. The proposal is lost.
- `close` now stops at the first file it can't delete, such as one that a leftover process holds open. The rest of the copy, which can include an untracked `.env`, then stays in the temporary folder. Before, the rest was still removed.
- On Windows, deleting a read-only hard link clears the read-only attribute of the outside file it shares. Its content is not changed.
- From reading only, for Linux and macOS: links are unlinked and never followed, `chmod` is used only on real folders and on new files, and a file link at the target is replaced. A folder owned by another user, such as one made by Docker, makes the reset fail, and the result is then reported as unfinished.
- Ctrl+C during a correction discards the result, and with `--json` an interruption is reported only on stderr. Both are accepted.
- Not tried: real GitHub, the real Claude API, Linux and macOS.
