Verdict: PASS
Fingerprint: 5e6c5d5786931e22

## Criteria
All tests are in `tests/test_chunking.py`.

- F001-AC1: met. The tests compare exact names, kinds and line ranges for all five languages, plus decorators, comments, JavaScript expressions and declarations without a body. They would fail on a wrong name, kind or range.
- F001-AC2: met. The tests cover a function exactly at the limit, a long one, and a nested one.
- F001-AC3: met. `test_F001_AC3_chunks_cover_every_line_once` checks text, overlap and coverage on ten sources.
- F001-AC4: met. The tests cover syntax errors, invalid UTF-8, an unknown language, deep nesting and a time limit on extreme files.
- F001-AC5: met. The tests cover ignored files, git failures, a `git` program planted in the repository, links, binary, oversized and minified files, secret and lock file names, and private keys by content, including hostile input.
- F001-AC6: met. The tests check the exact output, and the exit code and message for a missing folder.

Beyond the tests, 7,035 source files from installed Python and Node packages were chunked without an error, a gap, an overlap or a split function that fits the limit; the slowest took 0.2 s. A newly generated SSH key under an ordinary file name was left out.

## Must fix
None.

## Notes
- Both findings from the previous review are fixed. The file that hung the command now finishes in under a second.
- A member on the same line as its class takes the class's comment: in `/** doc */` / `declare class K { m(): void; }`, `K.m` is reported as starting at the comment.
- When a function starts on the line where another ends (`}, b = () => {`), its first line goes to the previous chunk. Chunks are whole lines, so this can only be avoided by merging the two.
- Functions assigned in Python (`f = lambda: 1`) and Go (`var F = func() {}`), and Java annotation elements, are not reported.
- Git submodules are left out without a message.
