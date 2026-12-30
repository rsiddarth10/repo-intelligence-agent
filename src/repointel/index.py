"""A repository's index: files, symbols, chunks and vectors in one SQLite file."""

import hashlib
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Self

import numpy as np

from repointel.chunking import Chunk, chunk_file
from repointel.discover import source_files
from repointel.embedding import Embedder, Vectors, cache_home
from repointel.graph import Resolver
from repointel.parsing import Symbol

# Increase when the tables or the way files are chunked change; old indexes are then rebuilt.
SCHEMA_VERSION = "6"
EMBED_BATCH = 64

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE files (path TEXT PRIMARY KEY, sha TEXT NOT NULL, language TEXT);
CREATE TABLE symbols (
    path TEXT NOT NULL, name TEXT NOT NULL, qualname TEXT NOT NULL, kind TEXT NOT NULL,
    start INTEGER NOT NULL, "end" INTEGER NOT NULL, signature TEXT NOT NULL,
    is_local INTEGER NOT NULL
);
CREATE INDEX symbols_by_path ON symbols (path);
CREATE INDEX symbols_by_name ON symbols (name);
CREATE TABLE imports (
    path TEXT NOT NULL, line INTEGER NOT NULL, module TEXT NOT NULL, names TEXT NOT NULL
);
CREATE INDEX imports_by_path ON imports (path);
CREATE TABLE links (
    path TEXT NOT NULL, line INTEGER NOT NULL, module TEXT NOT NULL, target TEXT,
    part TEXT NOT NULL  -- the name imported from the module, where that is a file itself
);
CREATE TABLE bindings (
    path TEXT NOT NULL, local TEXT NOT NULL, module TEXT NOT NULL, original TEXT NOT NULL,
    scope TEXT NOT NULL
);
CREATE INDEX bindings_by_path ON bindings (path);
CREATE INDEX links_by_path ON links (path);
CREATE INDEX links_by_target ON links (target);
CREATE TABLE uses (
    path TEXT NOT NULL, line INTEGER NOT NULL, name TEXT NOT NULL, is_call INTEGER NOT NULL,
    scope TEXT NOT NULL, access TEXT NOT NULL, holder TEXT NOT NULL
);
CREATE INDEX uses_by_path ON uses (path);
CREATE INDEX uses_by_name ON uses (name);
CREATE TABLE chunks (
    -- Ids are never reused: a slow embedding run must not write to a chunk added since.
    id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL, start INTEGER NOT NULL, "end" INTEGER NOT NULL,
    kind TEXT NOT NULL, name TEXT NOT NULL, text TEXT NOT NULL, vector BLOB
);
CREATE INDEX chunks_by_path ON chunks (path);
CREATE VIRTUAL TABLE chunk_words USING fts5 (name, path, body, tokenize = "unicode61 tokenchars '_'");
"""

_WORD = re.compile(r"\w+")
_PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def words(text: str) -> list[str]:
    """Lower-case words, with identifiers also split into their parts."""
    found: list[str] = []
    for word in _WORD.findall(text):
        found.append(word.lower())
        parts = _PART.findall(word) if word.isascii() else []
        if len(parts) > 1:
            found.extend(part.lower() for part in parts)
    return found


@dataclass(frozen=True)
class IndexUpdate:
    changed: int
    removed: int
    embedded: int


def default_index_path(root: Path) -> Path:
    resolved = root.resolve()
    digest = hashlib.sha256(str(resolved).encode()).hexdigest()[:16]
    return cache_home() / "indexes" / f"{resolved.name}-{digest}.db"


class Index:
    def __init__(self, root: Path, database: Path | None = None) -> None:
        self.root = root.resolve()
        self.database = database or default_index_path(root)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.db = self._connect()
        self._matrix: tuple[list[int], Vectors] | None = None
        if self._meta("schema") != SCHEMA_VERSION:
            self._create()

    def _connect(self) -> sqlite3.Connection:
        # Another command may be updating the same index, so wait for it.
        db = sqlite3.connect(self.database, timeout=60)
        try:
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlite3.OperationalError:
            raise
        except sqlite3.DatabaseError:
            # Not a database any more. It only holds derived data, so start again.
            db.close()
            self.database.unlink()
            db = sqlite3.connect(self.database, timeout=60)
        return db

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.db.close()

    def _create(self) -> None:
        tables = self.db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'chunk_words_%'"
            " AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        for (table,) in tables:
            self.db.execute(f'DROP TABLE "{table}"')
        self.db.executescript(SCHEMA)
        self._set_meta("schema", SCHEMA_VERSION)
        self.db.commit()

    def _meta(self, key: str) -> str | None:
        try:
            row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        except sqlite3.OperationalError:
            return None  # a new database has no tables yet
        return row[0] if row else None

    def _set_meta(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))

    def update(
        self,
        embedder: Embedder | None = None,
        progress: Callable[[int, int], None] = lambda done, total: None,
    ) -> IndexUpdate:
        """Bring the index in step with the files on disk."""
        known = dict(self.db.execute("SELECT path, sha FROM files"))
        seen: set[str] = set()
        changed = 0
        with self.db:  # one transaction: readers never see half an update
            for path, source in source_files(self.root):
                seen.add(path)
                sha = hashlib.sha256(source).hexdigest()
                if known.get(path) != sha:
                    self._remove(path)
                    self._add(path, sha, source)
                    changed += 1
            removed = known.keys() - seen
            for path in removed:
                self._remove(path)
            if changed or removed:
                self._link()
        embedded = self._embed(embedder, progress) if embedder else 0
        if changed or removed or embedded:
            self._matrix = None
        return IndexUpdate(changed, len(removed), embedded)

    def _remove(self, path: str) -> None:
        self.db.execute(
            "DELETE FROM chunk_words WHERE rowid IN (SELECT id FROM chunks WHERE path = ?)", (path,)
        )
        for table in ("chunks", "symbols", "imports", "uses", "bindings", "files"):
            self.db.execute(f"DELETE FROM {table} WHERE path = ?", (path,))

    def _add(self, path: str, sha: str, source: bytes) -> None:
        parsed = chunk_file(path, source)
        self.db.execute("INSERT INTO files VALUES (?, ?, ?)", (path, sha, parsed.language))
        self.db.executemany(
            "INSERT INTO symbols VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (path, s.name, s.qualname, s.kind, s.start, s.end, s.signature, s.is_local)
                for s in parsed.symbols
            ],
        )
        self.db.executemany(
            "INSERT INTO imports VALUES (?, ?, ?, ?)",
            [(path, i.line, i.module, " ".join(i.names)) for i in parsed.imports],
        )
        self.db.executemany(
            "INSERT INTO bindings VALUES (?, ?, ?, ?, ?)",
            [(path, b.local, b.module, b.original, b.scope) for b in parsed.bindings],
        )
        self.db.executemany(
            "INSERT INTO uses VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(path, u.line, u.name, u.is_call, u.scope, u.access, u.holder) for u in parsed.uses],
        )
        for c in parsed.chunks:
            row = self.db.execute(
                'INSERT INTO chunks (path, start, "end", kind, name, text) VALUES (?, ?, ?, ?, ?, ?)',
                (path, c.start, c.end, c.kind, c.name, c.text),
            )
            self.db.execute(
                "INSERT INTO chunk_words (rowid, name, path, body) VALUES (?, ?, ?, ?)",
                (row.lastrowid, *(" ".join(words(t)) for t in (c.name, path, c.text))),
            )

    def _link(self) -> None:
        """Resolve every import again, because a new file can satisfy an old import."""
        files = {path for (path,) in self.db.execute("SELECT path FROM files")}
        resolver = Resolver(files, self._go_modules(files))
        self.db.execute("DELETE FROM links")
        for path, line, module, names in self.db.execute("SELECT * FROM imports").fetchall():
            found = resolver.resolve(path, module, tuple(names.split()))
            targets: list[tuple[str | None, str]] = [*found.items()]
            self.db.executemany(
                "INSERT INTO links VALUES (?, ?, ?, ?, ?)",
                [(path, line, module, *target) for target in targets or [(None, "")]],
            )

    def _go_modules(self, files: set[str]) -> dict[str, str]:
        """Module path of each go.mod, by the folder it is in."""
        modules = {}
        for path in files:
            if PurePosixPath(path).name == "go.mod":
                rows = self.db.execute(
                    "SELECT text FROM chunks WHERE path = ? ORDER BY start", (path,)
                )
                text = "\n".join(row[0] for row in rows)
                if match := re.search(r"^module\s+(\S+)", text, re.MULTILINE):
                    modules[str(PurePosixPath(path).parent)] = match[1].strip('"')
        return modules

    def _embed(self, embedder: Embedder, progress: Callable[[int, int], None]) -> int:
        with self.db:
            if self._meta("model") != embedder.name:
                self.db.execute("UPDATE chunks SET vector = NULL")
                self._set_meta("model", embedder.name)
        # Similar lengths together, because a batch is padded to its longest text.
        pending = self.db.execute(
            "SELECT id, path, name, text FROM chunks WHERE vector IS NULL ORDER BY length(text)"
        ).fetchall()
        for start in range(0, len(pending), EMBED_BATCH):
            batch = pending[start : start + EMBED_BATCH]
            vectors = embedder.embed_documents([f"{p} {n}\n{t}" for _, p, n, t in batch])
            with self.db:  # committed per batch, so an interrupted run can resume
                self.db.executemany(
                    "UPDATE chunks SET vector = ? WHERE id = ?",
                    [
                        (vector.tobytes(), row[0])
                        for vector, row in zip(vectors, batch, strict=True)
                    ],
                )
            progress(start + len(batch), len(pending))
        return len(pending)

    def chunk(self, chunk_id: int) -> Chunk | None:
        """The chunk, or None if another command has replaced it since it was ranked."""
        row = self.db.execute(
            'SELECT path, start, "end", kind, name, text FROM chunks WHERE id = ?', (chunk_id,)
        ).fetchone()
        return Chunk(*row) if row else None

    def symbols(
        self, where: str = "1", values: tuple[object, ...] = ()
    ) -> list[tuple[str, Symbol]]:
        rows = self.db.execute(
            'SELECT path, name, qualname, kind, start, "end", signature, is_local FROM symbols'
            f" WHERE {where} ORDER BY path, start",
            values,
        )
        return [(path, Symbol(*rest)) for path, *rest in rows]

    def vectors(self) -> tuple[list[int], Vectors]:
        """Chunk ids and their vectors, one row each."""
        if self._matrix is None:
            rows = self.db.execute(
                "SELECT id, vector FROM chunks WHERE vector IS NOT NULL ORDER BY id"
            ).fetchall()
            matrix = np.frombuffer(b"".join(v for _, v in rows), dtype=np.float32)
            self._matrix = ([i for i, _ in rows], matrix.reshape(len(rows), -1 if rows else 0))
        return self._matrix
