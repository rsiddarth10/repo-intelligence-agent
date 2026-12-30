Verdict: FAIL
Fingerprint: 4d6a860e27e03c0d

## Criteria
- F005-AC1: not met. Index membership and line bounds are checked and tested, but some citations are misread (must fix 1 and 2), and changed lines still count as shown (must fix 4). "All of those lines" is untested (must fix 5).
- F005-AC2: not met. The single retry works and is tested, but correct answers are sent back (1, 2) and wrong ones are not (2, 3). The mixed case is untested (5).
- F005-AC3: not met. Verified citations are listed once with code from disk (tested), but some unverified citations are not listed (2, 3), and invented ones are (1).
- F005-AC4: met. `test_F005_AC4_missing_evidence_is_marked` checks the terminal output after two answers without citations. I saw the same in a real process, also with `--json`.
- F005-AC5: behaviour met, `problems` untested (5). In a real Windows process with redirected output, stdout was one valid UTF-8 JSON object, including Polish, Japanese and emoji text. Progress went to stderr. An API error gave exit code 1 and empty stdout.
- F005-AC6: met. `test_F005_AC6_lookalikes_are_not_citations` covers hosts, ports, times, image tags and URLs, and fails when the file type check is removed.

## Must fix
1. src/repointel/evidence.py:13, correct citations in the requested format are reported as wrong. When a quoted path contains a character outside `[\w./-]`, `_PLAIN` also matches inside the quotes: it backtracks from `10-20` to `10`, because `-` may follow. With all lines read, `` `app/[id]/page.tsx:10-20` `` is verified and also gives "/page.tsx:10: there is no such file in the index". The same happens for `app/(shop)/page.tsx`, `src/routes/+page.ts`, `packages/@acme/a.ts`, `src/$lib/u.ts` and `my notes.md`. Every such answer costs a needless correction round and still ends with NOT VERIFIED. Unquoted, these paths give only the false problem.
2. src/repointel/evidence.py:13, a plain citation followed by a colon is cut short or missed. In a 5-line file that was read, `- tax.py:4-99: computes VAT` is reported as verified `tax.py:4`, with no problem and no retry, so a wrong range passes. `tax.py:4: computes VAT` is not recognised: the answer is sent back and then marked "the answer cites no code".
3. src/repointel/evidence.py:12-13, further places in a list are silently dropped. `See tax.py:4-5, 80-99.` (plain) verifies 4-5 and never mentions 80-99. `` `tax.py:4-5, a/b.py:99` `` and `` `tax.py:4-5; a/b.py:99` `` (two files in one pair of quotes) are not recognised at all. Next to another valid citation they would vanish without a word.
4. src/repointel/evidence.py:76-81, code Claude never saw is presented as read. `shown` holds only line numbers. I had Claude read `tax.py` 1-5 and replaced the file's content before the answer arrived. `tax.py:4-5` was verified and printed `# totally` / `# different` under "these lines exist and were read". Editing files while `ask` runs is ordinary use. Comparing with the text that was shown would fix it.
5. tests/test_evidence.py, parts of the criteria are untested. Each of these changes leaves test_evidence.py and test_agent.py passing:
   - AC1: `issuperset(wanted)` to `issuperset([citation.start])`. No test cites a range that was only partly shown.
   - AC2: `if not checked.problems` to `if checked.evidence`. No test requires a retry when some citations are right and others wrong.
   - AC5: `"problems": checked.problems` to `"problems": []`. The JSON test only has an empty list.

## Notes
- Lines over 500 characters are cut for Claude but count as fully shown. A 900-character line whose hidden end called `dangerous()` was verified for that claim. Comparing shown text (item 4) could cover this too.
- A missing file whose type is neither built in nor in the repository is ignored, not reported: `gone.rb:3`, `gone.xml:3`, `Dockerfile:3`, `.env:3`. This is the price of AC6, but beside a valid citation it hides an invented file.
- Not recognised: `tax.py#L4-L5`, `` `tax.py`:4-5 ``, `` `tax.py: 4-5` ``, `tax.py (lines 4-5)`, `tax.py:10:5`. Alone they cause a retry; beside a valid citation they are silent.
- `Node.js:18` is read as a citation of a missing file.
- A line number of more than 4300 digits raises an uncaught ValueError. Not realistic.
- If the correction request fails, the first answer is lost and only the error is shown.
- Other changes the tests don't notice: marking lines beyond the find_text and search_code limits as shown (the code is right today), a shorter terminal excerpt, and dropping the repository's own file types.
- Unverified answers exit with 0. The spec doesn't define this.
- The spare last line removed in tools.py is needed for correct bounds and is in scope.
