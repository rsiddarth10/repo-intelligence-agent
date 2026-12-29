"""Find relevant chunks by keyword and by meaning."""

import re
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

_NAME = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*")


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
    keyword_rank: int | None
    vector_rank: int | None
    shares_words: bool  # false when only the meaning is similar


def _terms(query: str) -> list[str]:
    """The words worth matching: all of them if the query has nothing but stop words."""
    unique = list(dict.fromkeys(words(query)))
    return [w for w in unique if w not in STOP_WORDS] or unique


def keyword_ranking(index: Index, query: str, limit: int = CANDIDATES) -> list[int]:
    """Chunk ids ordered by BM25. A match in a symbol's name counts most."""
    terms = _terms(query)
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


def _identifiers(query: str) -> list[str]:
    """Names the query clearly refers to: `Cart.total`, `cart_total`, `getTotal`, or a lone word."""
    names = _NAME.findall(query)
    if len(names) == 1 and names[0] == query.strip():
        return names
    return [n for n in names if "." in n or "_" in n.strip("_") or re.search(r"[a-z][A-Z]", n)]


def defining_chunks(index: Index, query: str) -> list[int]:
    """Chunks that define a symbol the query names exactly, or else ignoring case."""
    found: list[int] = []
    for name in _identifiers(query):
        for collation in ("BINARY", "NOCASE"):
            rows = index.db.execute(
                "SELECT chunks.id FROM symbols JOIN chunks ON chunks.path = symbols.path"
                ' AND symbols.start BETWEEN chunks.start AND chunks."end"'
                f" WHERE symbols.name = ?2 COLLATE {collation}"
                " AND substr('.' || symbols.qualname, -length(?1) - 1) = '.' || ?1"
                f" COLLATE {collation}"
                " ORDER BY symbols.path, symbols.start",
                (name, name.rpartition(".")[2]),
            ).fetchall()
            found += [row[0] for row in rows]
            if rows:
                break
    return list(dict.fromkeys(found))


def search(
    index: Index, query: str, embedder: Embedder | None = None, limit: int = 10
) -> list[Hit]:
    """Definitions of a symbol named in the query, then reciprocal rank fusion of both rankings."""
    if not words(query):
        return []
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
    for c in defining_chunks(index, query):
        scores[c] = scores.get(c, 0) + 1  # more than both rankings can add up to
    best = sorted(scores, key=lambda c: (-scores[c], c))[:limit]
    terms = set(_terms(query))
    hits = []
    for c in best:
        chunk = index.chunk(c)
        if chunk is None:
            continue
        shares = not terms.isdisjoint(words(f"{chunk.name} {chunk.path} {chunk.text}"))
        hits.append(Hit(chunk, scores[c], keyword.get(c), vector.get(c), shares))
    return hits
