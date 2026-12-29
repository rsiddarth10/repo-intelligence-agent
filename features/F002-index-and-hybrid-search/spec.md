# F002: Index and hybrid search

## Problem
Keyword search misses code that says the same thing in other words. Vector search misses exact identifiers. Finding the right code reliably needs both, over an index that stays in step with the files.

## Behaviour
`repointel index <path>` builds or updates the index. `repointel search <path> "<query>"` updates the index if files changed, then prints the best chunks with their location, using BM25 and embeddings together. The index lives in the user's cache folder, not in the repository. Embeddings are computed locally.

## Acceptance criteria
- **F002-AC1** Indexing twice without changes does no parsing or embedding. After edits, only changed files are processed, and deleted files disappear from results.
- **F002-AC2** Keyword search matches parts of identifiers: `cart total` finds `getCartTotal` and `cart_total`, and an exact identifier ranks its definition first.
- **F002-AC3** Hybrid results combine both rankings: a chunk found only by keywords and a chunk found only by meaning both appear, and a chunk ranked well by both comes ahead of them.
- **F002-AC4** Any query text is safe, including quotes, operators and only punctuation; a query without words, or a keyword-only query with no matches, says so. Results found only by meaning are labelled, because the nearest code may still be unrelated.
- **F002-AC5** An interrupted embedding run resumes without redoing finished work, and changing the embedding model re-embeds everything.
- **F002-AC6** `--no-vectors` indexes and searches by keyword only, without loading the model.
- **F002-AC7** Indexing writes nothing inside the repository.
- **F002-AC8** With the real embedding model, a query that shares no words with the code still finds the right function. (live test)

- **F002-AC9** A second command waits while another updates the same index, and an index file that is no longer a database is rebuilt.

## Out of scope
Reranking models, hosted vector databases, and approximate nearest neighbour search (exact search is fast enough for one repository).
