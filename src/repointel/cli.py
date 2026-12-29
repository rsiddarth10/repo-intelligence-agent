"""Command line interface."""

import sys
from pathlib import Path
from typing import Annotated

import typer

from repointel import __version__
from repointel.chunking import chunk_file
from repointel.discover import DiscoveryError, source_files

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
