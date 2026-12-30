Verdict: FAIL
Fingerprint: c0789d71b0dd9ed9

## Criteria
- F005-AC1: met. Tests cover missing files, bounds, partly shown ranges and changed lines; weakening any of these checks makes them fail. In 10 real repositories the text shown by the tools matched the files on disk, with no false "file changed".
- F005-AC2: not met. The single correction round works and is tested, but an answer whose wrong place is overlooked (must fix 1) is not sent back.
- F005-AC3: not met. Verified citations are listed once with their code, and problems with a reason (tested), but the places in must fix 1 are listed nowhere.
- F005-AC4: met. `test_F005_AC4_missing_evidence_is_marked` checks the terminal output. I saw the same in a real process with `--json`.
- F005-AC5: met. The tests check the whole object and a filled `problems` list, and fail on extra output. In real Windows processes stdout was one valid UTF-8 JSON object, also with non-ASCII text.
- F005-AC6: met. `test_F005_AC6_lookalikes_are_not_citations` covers hosts, ports, times, image tags, URLs and `Node.js:18`, and fails when the file type check is removed.

## Must fix
1. src/repointel/evidence.py:20, the last single number of a plain list is dropped when a colon or closing `**` follows. The characters allowed after it lack `:` and `*`, although `_END` has both. Real `ask` runs on a 5-line file that was read:
   - `- tax.py:4, 99: computes VAT` shows `tax.py:4` as verified, with no NOT VERIFIED section and no correction round
   - `- tax.py:1, 4 and 99: the rate` with `--json` gives evidence for 1 and 4 and `"problems": []`
   - `See **tax.py:1 and 99**` shows only `tax.py:1`

   A bullet with a colon and a list of lines are both ordinary, and were items 2 and 3 of the first review; here they meet. In quotes (`` - `tax.py:1, 4 and 99`: the rate ``) it works. In a temporary copy, adding `*` and `:` to that character set fixed all three forms, and tests/test_evidence.py still passed. The tests have no list followed by either.

## Earlier item
- "a, b and c" at the end of a sentence or line, in brackets or in quotes: fixed. `Used in tax.py:1, 4 and 99.` now lists 1 and 4, reports 99 and starts the correction round.

## Notes
- In running text the last single number is still dropped silently when a word, `(`, a dash, `|`, `!` or `?` follows: `tax.py:1, 4 and 99 use it`, `tax.py:1, 99 (bad)`. Before a word this is ambiguous (`a.py:4 and 5 others`), so I don't block on it. Such forms were in my second set of probes, but I didn't report them.
- The opposite mistake: `tax.py:4, 5 and 6 times` also cites line 5.
- Still silent beside a valid citation: `` `a.py:4` or `:99` ``, `` `a.py:4` / `:99` ``, `` **`a.py:4`**, **`:99`** ``, `` `a.py:4` and `99` ``, `a.py lines 4-9`, `a.py#4-9`, and missing files of unlisted types (`gone.proto:3`, `gone.tf:3`).
- `_a.py:4-5_` is now reported as a missing file `_a.py:4`. `three.js:160`, `docs.rs:443` and `example.sh:443` are also read as missing files.
- Speed is fine: 600 citations in 19 KB take 0.06 s, 25,000 on one line 5.6 s. Only absurd input is slow (240 KB of `:1:1:1` 28 s, 200 KB of backticks over 40 s).
- A line number of more than 4300 digits still raises an uncaught ValueError. Not realistic.
- If the correction request fails with an API error, the first answer is still lost (exit code 1).
- Changes the tests don't notice: marking lines beyond the find_text and search_code limits as shown, a shorter terminal excerpt, dropping the repository's own file types, and dropping backslash paths. The code is right today.
