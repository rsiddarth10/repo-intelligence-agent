Verdict: PASS
Fingerprint: 40b01aa101a41dd5

## Criteria
- F005-AC1: met. `test_F005_AC1_*` in tests/test_evidence.py cover missing files, bounds, partly shown ranges, changed lines, unusual paths, lines beyond the search limits, and lists with many beginnings and endings. Weakening any of these checks makes them fail. In 10 real repositories the text shown by the tools matched the files on disk.
- F005-AC2: met. Tests cover no citations, wrong ones, right and wrong together, a second failure, and no retry for a verified answer. They check the number of requests and that the problems are sent. Real processes made exactly one correction round.
- F005-AC3: met. `test_F005_AC3_output_shows_cited_code_and_unverified_citations` checks that a repeated citation is listed once with its code, and an unverified one with its reason. The places lost in earlier reviews are now listed.
- F005-AC4: met. `test_F005_AC4_missing_evidence_is_marked` checks the terminal output. I saw the same in a real process with `--json`.
- F005-AC5: met. The tests check the whole object and a filled `problems` list, and fail on extra output. In real Windows processes stdout was one valid UTF-8 JSON object, also with non-ASCII text and when the correction request failed.
- F005-AC6: met. `test_F005_AC6_lookalikes_are_not_citations` covers hosts, ports, times, image tags, URLs and `Node.js:18`, and fails when the file type check is removed.

## Must fix
None.

The item of the third review is fixed. In real processes `- tax.py:4, 99: computes VAT`, `- tax.py:1, 4 and 99: the rate` and `See **tax.py:1 and 99**` now report line 99 and start one correction round.

## Notes
- Two plain numbers followed by a word still lose the second silently: `tax.py:1 and 99 use it`, `tax.py:1,99 call it`. This can't be told from `tax.py:4 and 5 others`; in quotes it works.
- Still silent beside a valid citation: `` `a.py:4-5` and lines 80-99 `` (works without the quotes), `` `a.py:4-5` (and `:99`) ``, `` `a.py:4` and `99` ``, `a.py:1, 4,and 99`, `a.py:1 as well as 99`.
- Not recognised: `a.py: lines 4-9`, `a.py (4-9)`, `a.py (L4-L9)`, `a.py at line 9`, `lines 4-9 of a.py`, `[a.py](a.py) lines 4-9`, and missing files of unlisted types (`gone.proto:3`).
- False alarms, all with an unquoted citation followed by a number: `tax.py:4 — 1.2 is the rate` is read as 4-1, `tax.py:4 — 404: missing` as 4-404, `tax.py:4, 10,000 rows` as also citing 10 and 0, and `tax.py:1-2, 4 and 40 others` as also citing 40. They cost a correction round and may stay marked.
- Extra evidence: `tax.py:4, 12:30` also cites line 12, and `tax.py:4, 5 and 6 times` lines 5 and 6.
- `docs.rs:443`, `example.sh:443` and `three.js:160` are read as missing files.
- Speed is fine: 600 citations in 19 KB take 0.06 s, 25,000 on one line 5.7 s. Only absurd input is slow (240 KB of `:1:1:1` 24 s, 200 KB of backticks over 40 s).
- A line number of more than 4300 digits still raises an uncaught ValueError. Not realistic.
- Changes the tests don't notice: dropping the repository's own file types, dropping backslash paths, a shorter terminal excerpt, and hiding unexpected errors in the correction round. The code is right today.
- Unverified answers exit with 0. The spec doesn't define this.
