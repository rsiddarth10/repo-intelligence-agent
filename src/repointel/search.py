"""Find relevant chunks by keyword and by meaning."""

from dataclasses import dataclass

import numpy as np

from repointel.chunking import Chunk
from repointel.embedding import Embedder
from repointel.index import Index, words

CANDIDATES = 50  # taken from each ranking before they are combined
RRF_K = 60  # the usual constant for reciprocal rank fusion

STOP_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "i",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
    ]
)


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
    keyword_rank: int | None
    vector_rank: int | None


def keyword_ranking(index: Index, query: str, limit: int = CANDIDATES) -> list[int]:
    """Chunk ids ordered by BM25. A match in a symbol's name counts most."""
    unique = list(dict.fromkeys(words(query)))
    terms = [w for w in unique if w not in STOP_WORDS] or unique
    if not terms:
        return []
    match = " OR ".join(f'"{term}"' for term in terms)
    rows = index.db.execute(
        "SELECT rowid FROM chunk_words WHERE chunk_words MATCH ?"
        " ORDER BY bm25(chunk_words, 5.0, 2.0, 1.0), rowid LIMIT ?",
        (match, limit),
    )
    return [row[0] for row in rows]


def vector_ranking(
    index: Index, embedder: Embedder, query: str, limit: int = CANDIDATES
) -> list[int]:
    """Chunk ids ordered by cosine similarity."""
    ids, matrix = index.vectors()
    if not ids or not query.strip():
        return []
    scores = matrix @ embedder.embed_query(query)
    return [ids[i] for i in np.argsort(-scores, kind="stable")[:limit]]


def search(
    index: Index, query: str, embedder: Embedder | None = None, limit: int = 10
) -> list[Hit]:
    """Combine both rankings with reciprocal rank fusion."""
    keyword = {c: rank for rank, c in enumerate(keyword_ranking(index, query), 1)}
    vector = (
        {c: rank for rank, c in enumerate(vector_ranking(index, embedder, query), 1)}
        if embedder
        else {}
    )
    scores = {
        c: sum(1 / (RRF_K + ranking[c]) for ranking in (keyword, vector) if c in ranking)
        for c in keyword | vector
    }
    best = sorted(scores, key=lambda c: (-scores[c], c))[:limit]
    return [Hit(index.chunk(c), scores[c], keyword.get(c), vector.get(c)) for c in best]
