Verdict: FAIL
Fingerprint: 07f89049664b95d2

## Criteria
- F002-AC1: met. `tests/test_search.py` makes any second parse fail, counts embedded texts, and checks that only the edited file is processed and deleted names vanish.
- F002-AC2: **not met**. Splitting identifiers works and is tested. "An exact identifier ranks its definition first" fails on ordinary code (see Must fix 1). The test misses it because every definition in it is as short as its competitors.
- F002-AC3: met. `test_F002_AC3_both_rankings_contribute` uses enough filler files that dropping either ranking, or the fusion, would fail it.
- F002-AC4: **partly met**. No query crashed, including operators, NUL, emoji and 20,000 terms. In the default mode a query of only punctuation prints unrelated chunks instead of "No matches." (see Must fix 2). The no-match test covers only `--no-vectors`.
- F002-AC5: met. Tests interrupt a run and check that each text is embedded once, and that a new model name re-embeds everything.
- F002-AC6: met. The test fails if the CLI loads the model with `--no-vectors`, for both commands.
- F002-AC7: met. The test lists the repository after indexing and finds the database in the cache folder.
- F002-AC8: met. The live test passed in this review; it also checks that keyword search finds nothing for the query.

## Must fix
1. `src/repointel/search.py:73` (the BM25 query in `keyword_ranking`): an exact identifier often does not rank its definition first. BM25 penalises long chunks and scores a name that merely contains the word like the name itself. Reproduced with `search(index, query)`, no embedder:
   - `def parse(source)` with a 40-line body, `def parse_line(s)` and a short caller `use()`: query `parse` gives `parse_line`, `use`, `parse`.
   - `def cart_total(source)` with a 40-line body, a two-line `test_cart_total` and a two-line `caller`: query `cart_total` gives `test_cart_total`, `caller`, `cart_total`.
   - In this repository, 8 of the 66 uniquely named symbols under `src` do not come first, including `words`, `chunks`, `update`, `Symbol` and `Chunk`.

   The default mode is affected too: `repointel search <repo> parse` with the real model also puts `parse_line` first. Test the fix with a long definition against short callers and similar names, in both modes.
2. `src/repointel/search.py:85` (`vector_ranking`): only blank queries are skipped. `repointel search <repo> "!!!"` embeds the punctuation and prints up to 10 unrelated chunks as results. It should say "No matches.", as it does with `--no-vectors` and for an empty query.

## Notes
- In the default mode a word that appears nowhere (`zebra`) also returns the nearest chunks, never "No matches.". Nearest-neighbour search has no natural cut-off, so either show that such results matched by meaning only, or say in the spec that this applies to keyword search.
- `src/repointel/index.py:113`: the write transaction stays open while all changed files are parsed. A second `repointel` command on the same repository that needs to write waits 5 seconds, then fails with a `database is locked` traceback. A longer timeout and a readable error would help.
- `src/repointel/index.py:97`: a damaged index file ends in a `DatabaseError: file is not a database` traceback. The index can be rebuilt, so recreate it or tell the user to delete it.
