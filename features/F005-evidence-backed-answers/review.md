Verdict: FAIL
Fingerprint: df96f896d4db561a

## Criteria
- F005-AC1: met. Tests cover missing files, bounds, partly shown ranges and changed lines; weakening any of these checks makes them fail. Text shown by search_code, find_text and read_file matched the file on disk in 10 real repositories, and with CRLF, BOM, Latin-1, form feeds and lone CR.
- F005-AC2: not met. The single correction round works and is tested, also for right and wrong citations together. But an answer whose wrong place is overlooked (must fix 1) is not sent back.
- F005-AC3: not met. Verified citations are listed once with their code, and problems with a reason (tested), but the places in must fix 1 are listed nowhere.
- F005-AC4: met. `test_F005_AC4_missing_evidence_is_marked` checks the terminal output. I saw the same in a real process, also with `--json`.
- F005-AC5: met. The tests check the whole object and a filled `problems` list, and fail on extra output. In real Windows processes stdout was one valid UTF-8 JSON object, also with non-ASCII text.
- F005-AC6: met. `test_F005_AC6_lookalikes_are_not_citations` covers hosts, ports, times, image tags, URLs and `Node.js:18`, and fails when the file type check is removed.

## Must fix
1. src/repointel/evidence.py:14-17, an ordinary list "a, b and c" still loses places silently, also inside quotes. `_FURTHER` accepts a single number only before punctuation or the end of a line, so a number followed by " and" ends the list, and everything after it is dropped too. In a 5-line file that was read, `Used in tax.py:1, 4 and 99.` shows `tax.py:1` as verified, with no NOT VERIFIED section and no correction round. Line 4 is not listed and the wrong line 99 is not mentioned. In a 4-line file:
   - `` `crlf.py:1, 3 and 99` `` gives only `crlf.py:1`
   - `crlf.py:1-2, 3 and 80-99.` gives only `crlf.py:1-2`
   - `crlf.py:1, 2, 3 and 99` gives only lines 1 and 2

   `1, 4, and 99.` (with a comma) and `1-2, 3-4 and 80-99.` work. This is what remains of item 3 of the first review. The tests have no list with a single number before "and".

## Earlier items
1. Unusual paths: fixed. Quoted, plain, in brackets and in lists.
2. Colon after a citation: fixed. `- tax.py:4-99: computes VAT` is now reported, and `tax.py:4: ...` is verified.
3. Lists: partly fixed. `tax.py:4-5, 80-99.` and two files in one pair of quotes work; see must fix 1.
4. Changed files: fixed. The change is reported, and reading the file again in the correction round verifies the new text.
5. Untested parts: fixed. All three changes now make tests fail.

## Notes
- Shortened places are silent beside a valid citation: `` `a.py:4-5`, `80-99` ``, `` `a.py:4-5` and `:80-99` ``, `a.py:4 or 99`, `a.py:4 and lines 80-99`. The first review should have mentioned the first two.
- `a.py:4 - 99`, `4—99`, `4..99`, `4 to 99` and a non-breaking hyphen count as line 4 only.
- Not recognised, so silent beside a valid citation: `**a.py**:4`, `` **`a.py`**:4 ``, `_a.py:4_`, `a.py lines 4-9`, `a.py#4-9`, and missing files of unlisted types (`gone.proto:3`, `gone.tf:3`, `go.sum:3`, `LICENSE:3`).
- Read as citations of missing files: `react.js:18`, `three.js:160`, `docs.rs:443`, `example.sh:443`, `s.c:4`.
- Slow only on extreme input: 600 citations in 19 KB take 0.07 s and 500 on one line 0.12 s. But 250 KB with 25,000 citations on one line takes over a minute, as does 240 KB of `:1:1:1`.
- A line number of more than 4300 digits still raises an uncaught ValueError. Not realistic.
- If the correction request fails with an API error rather than an AgentError, the first answer is still lost (exit code 1).
- Changes the tests don't notice: marking lines beyond the find_text and search_code limits as shown, a shorter terminal excerpt, dropping the repository's own file types, and dropping backslash paths. The code is right today.
