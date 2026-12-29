"""Command line interface."""

import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import typer

from repointel import __version__
from repointel.chunking import chunk_file
from repointel.discover import DiscoveryError, source_files
from repointel.embedding import Embedder, LocalEmbedder, ModelUnavailable
from repointel.index import Index, IndexUpdate, default_index_path
from repointel.search import search as run_search

app = typer.Typer(no_args_is_help=True, add_completion=False)

RepoPath = Annotated[Path, typer.Argument(help="Folder of the repository.")]


def _fail(message: str) -> typer.Exit:
    typer.echo(f"Error: {message}", err=True)
    return typer.Exit(1)


def _repo_root(path: Path) -> Path:
    if not path.is_dir():
        raise _fail(f"{path} is not a folder.")
    return path.resolve()


@app.callback()
def main() -> None:
    """Ask questions about a code repository."""
    # Source code contains characters that legacy Windows code pages can't print.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


@app.command()
def chunks(path: RepoPath) -> None:
    """List the chunks a repository is split into."""
    try:
        for relative, source in source_files(_repo_root(path)):
            for chunk in chunk_file(relative, source).chunks:
                location = f"{chunk.path}:{chunk.start}-{chunk.end}"
                typer.echo(f"{location} {chunk.kind} {chunk.name}".rstrip())
    except DiscoveryError as error:
        raise _fail(str(error)) from error


NoVectors = Annotated[
    bool, typer.Option("--no-vectors", help="Keyword search only; skips the embedding model.")
]


def _progress(done: int, total: int) -> None:
    typer.echo(f"\rEmbedding {done}/{total} chunks", nl=done == total, err=True)


@contextmanager
def _open_index(
    path: Path, no_vectors: bool
) -> Iterator[tuple[Index, Embedder | None, IndexUpdate]]:
    """An index that matches the files on disk."""
    root = _repo_root(path)
    try:
        embedder = None if no_vectors else LocalEmbedder()
    except ModelUnavailable as error:
        raise _fail(
            "The embedding model could not be loaded. It is downloaded on first use, so check your"
            f" connection, or use --no-vectors for keyword search only. ({error})"
        ) from error
    try:
        index = Index(root)
        update = index.update(embedder, _progress)
    except DiscoveryError as error:
        raise _fail(str(error)) from error
    except sqlite3.DatabaseError as error:
        raise _fail(
            f"The index can't be used ({error}). If no other command is using it, delete"
            f" {default_index_path(root)} and try again."
        ) from error
    with index:
        yield index, embedder, update


@app.command()
def index(path: RepoPath, no_vectors: NoVectors = False) -> None:
    """Build or update the index of a repository."""
    with _open_index(path, no_vectors) as (opened, _, update):
        typer.echo(
            f"{update.changed} files indexed, {update.removed} removed,"
            f" {update.embedded} chunks embedded"
        )
        typer.echo(f"Index: {opened.database}")


@app.command()
def search(
    path: RepoPath,
    query: Annotated[str, typer.Argument(help="What to look for.")],
    limit: Annotated[int, typer.Option("--limit", "-n", min=1, max=50)] = 10,
    no_vectors: NoVectors = False,
) -> None:
    """Find code by keyword and meaning."""
    with _open_index(path, no_vectors) as (opened, embedder, _):
        hits = run_search(opened, query, embedder, limit)
    if not hits:
        typer.echo("No matches.")
    for hit in hits:
        chunk = hit.chunk
        note = "" if hit.shares_words else "  (similar meaning, no shared words)"
        typer.echo(
            f"{chunk.path}:{chunk.start}-{chunk.end} {chunk.kind} {chunk.name}".rstrip() + note
        )
        preview = [line for line in chunk.text.split("\n") if line.strip()][:3]
        typer.echo("".join(f"    {line[:120]}\n" for line in preview))
