Verdict: PASS
Fingerprint: 4fb9bf836cbd1eca

## Criteria
All tests are in `tests/test_search.py`. The full suite and the live test passed.

- F002-AC1: met. Any second parse fails the test, embedded texts are counted, and only the edited file is processed.
- F002-AC2: met. Tests put long definitions against short callers and similar names, in both modes. With the real model, all 170 uniquely named symbols in this repository also rank first, in both modes.
- F002-AC3: met. The filler files make the test fail if either ranking or the fusion is dropped.
- F002-AC4: met. Tests cover operators, punctuation, a 100,000-character query, "No matches." and the label. The label test has more matching chunks than the keyword ranking keeps, so the earlier bug would fail it. On typer, click and rich, 12 queries at a limit of 50 now give 48 labels, the 159 from before minus the 111 that were false.
- F002-AC5: met. Each text is embedded once across an interruption, and a new model name re-embeds everything.
- F002-AC6: met. The test fails if either command loads the model with `--no-vectors`.
- F002-AC7: met. The repository is listed after indexing and the database is in the cache folder.
- F002-AC8: met. The live test passed.
- F002-AC9: met. Tests rebuild a damaged file, check the 60-second wait setting, and edit a file during another command's embedding. By hand, four rounds of three simultaneous first runs succeeded and a damaged index was rebuilt through the CLI. A real command waited out a 12-second lock in the previous review; that code is unchanged.

## Must fix
None.

## Notes
- `src/repointel/index.py` (`chunk`): if another command re-indexes a file between ranking and reading the results, the chunk id is gone and `Chunk(*row)` raises a `TypeError`. Found by reading, not reproduced; the window is very short. Skipping missing chunks would close it.
- In larger repositories, chunks in both top-50 lists can fill the default 10 results: none of the 120 results checked in the previous review was found by meaning alone. This follows from the fusion method.
