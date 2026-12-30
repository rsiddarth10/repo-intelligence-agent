"""Command line interface."""

import json
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from repointel import __version__
from repointel.agent import Agent, Usage, connect, explain_api_error
from repointel.chunking import chunk_file
from repointel.discover import DiscoveryError, source_files
from repointel.embedding import Embedder, LocalEmbedder, ModelUnavailable
from repointel.evidence import CheckedAnswer, answer
from repointel.github import GitHub, GitHubError, fetch, find_token, origin, parse_url
from repointel.graph import Graph
from repointel.index import Index, IndexUpdate, default_index_path
from repointel.investigate import investigation_prompt, issue_report
from repointel.search import search as run_search
from repointel.tools import CodeTools

app = typer.Typer(no_args_is_help=True, add_completion=False)

RepoPath = Annotated[str, typer.Argument(help="Folder or GitHub URL of the repository.")]
RefOption = Annotated[
    str | None, typer.Option("--ref", help="Branch, tag or commit, for a GitHub URL.")
]


def _fail(message: str) -> typer.Exit:
    typer.echo(f"Error: {message}", err=True)
    return typer.Exit(1)


def _repo_root(path: str, ref: str | None) -> Path:
    """The local folder for a path or GitHub URL, downloading it if needed."""
    if Path(path).is_dir():
        if ref:
            raise _fail("--ref only works with a GitHub URL. Check out the ref you want instead.")
        return Path(path).resolve()
    repo = parse_url(path)
    if repo is None:
        raise _fail(f"{path} is not a folder or a GitHub URL (https://github.com/owner/name).")
    typer.echo(f"Fetching {repo}", err=True)
    try:
        return fetch(repo, ref, find_token())
    except GitHubError as error:
        raise _fail(str(error)) from error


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
def chunks(path: RepoPath, ref: RefOption = None) -> None:
    """List the chunks a repository is split into."""
    try:
        for relative, source in source_files(_repo_root(path, ref)):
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
    path: str, no_vectors: bool, ref: str | None
) -> Iterator[tuple[Index, Embedder | None, IndexUpdate]]:
    """An index that matches the files on disk."""
    root = _repo_root(path, ref)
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
def index(path: RepoPath, no_vectors: NoVectors = False, ref: RefOption = None) -> None:
    """Build or update the index of a repository."""
    with _open_index(path, no_vectors, ref) as (opened, _, update):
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
    ref: RefOption = None,
) -> None:
    """Find code by keyword and meaning."""
    with _open_index(path, no_vectors, ref) as (opened, embedder, _):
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


@app.command()
def deps(
    path: RepoPath,
    file: Annotated[str, typer.Argument(help="A file, relative to the repository.")],
    ref: RefOption = None,
) -> None:
    """Show what a file imports and which files depend on it."""
    relative = file.replace("\\", "/").removeprefix("./")
    with _open_index(path, True, ref) as (opened, _, _):
        graph = Graph(opened.db)
        if not graph.has_file(relative):
            raise _fail(f"{relative} is not in the index.")
        found = graph.dependencies(relative)
    typer.echo(f"{relative} imports:")
    for line, target in found.imports:
        typer.echo(f"  {target} (line {line})")
    for module in found.external:
        typer.echo(f"  {module} ({'not found' if module.startswith('.') else 'external'})")
    typer.echo("Used by:")
    for distance, dependent in found.dependents:
        typer.echo(f"  {dependent} ({'direct' if distance == 1 else f'{distance} steps'})")


@app.command()
def refs(
    path: RepoPath,
    symbol: Annotated[str, typer.Argument(help="A name such as total or Cart.total.")],
    ref: RefOption = None,
) -> None:
    """Show where a symbol is defined and used."""
    with _open_index(path, True, ref) as (opened, _, _):
        graph = Graph(opened.db)
        definitions, references = graph.definitions(symbol), graph.references(symbol)
    if not definitions:
        raise _fail(f"No definition of {symbol} in the index.")
    typer.echo("Defined:")
    for d in definitions:
        typer.echo(f"  {d.path}:{d.start}-{d.end} {d.kind} {d.qualname}")
    typer.echo("Used:")
    for r in references:
        note = "" if r.linked else " (name match only)"
        if r.linked and len(definitions) > 1:
            note = " of " + " or ".join(f"{d.qualname} at {d.path}:{d.start}" for d in r.targets)
        where = f" in {r.scope}" if r.scope else ""
        typer.echo(f"  {r.path}:{r.line} {'call' if r.is_call else 'use'}{where}{note}")


class Effort(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"
    xhigh = "xhigh"


EffortOption = Annotated[Effort, typer.Option(help="How much Claude thinks. Higher costs more.")]

JsonOption = Annotated[bool, typer.Option("--json", help="Print the result as JSON.")]
EXCERPT_LINES = 8


@contextmanager
def _claude_errors() -> Iterator[None]:
    """Turn errors the user can act on into a short message."""
    try:
        yield
    except Exception as error:
        message = explain_api_error(error)
        if message is None:
            raise
        raise _fail(message) from error


def _step(step: str) -> None:
    typer.echo(f"  {step[:200]}", err=True)


def _print_answer(checked: CheckedAnswer, usage: Usage, as_json: bool) -> None:
    if as_json:
        evidence = [vars(e.citation) | {"code": e.code} for e in checked.evidence]
        report = {
            "answer": checked.text,
            "evidence": evidence,
            "problems": checked.problems,
            "usage": vars(usage),
        }
        typer.echo(json.dumps(report, indent=2, ensure_ascii=False))
        return
    typer.echo(checked.text)
    if checked.evidence:
        typer.echo(
            "\nEvidence (these lines exist and were read; judge for yourself what they show):"
        )
    for item in checked.evidence:
        lines = item.code.split("\n")
        typer.echo(f"\n{item.citation}")
        for number, line in enumerate(lines[:EXCERPT_LINES], item.citation.start):
            typer.echo(f"  {number:>5}  {line}")
        if len(lines) > EXCERPT_LINES:
            typer.echo(f"         ... {len(lines) - EXCERPT_LINES} more lines")
    if checked.problems:
        typer.echo("\nNOT VERIFIED:")
        for problem in checked.problems:
            typer.echo(f"  {problem}")
    typer.echo(f"{usage.input_tokens} tokens in, {usage.output_tokens} out", err=True)


@app.command()
def ask(
    path: RepoPath,
    question: Annotated[str, typer.Argument(help="A question about the code.")],
    effort: EffortOption = Effort.medium,
    no_vectors: NoVectors = False,
    ref: RefOption = None,
    as_json: JsonOption = False,
) -> None:
    """Answer a question about the code. Sends the excerpts it reads to the Claude API."""
    with _open_index(path, no_vectors, ref) as (opened, embedder, _), _claude_errors():
        tools = CodeTools(opened, embedder)
        agent = Agent(connect(), tools, effort=effort, on_step=_step)
        _print_answer(answer(agent, question), agent.usage, as_json)


def _report_from_issue(path: str, number: int) -> str:
    repo = origin(Path(path)) if Path(path).is_dir() else parse_url(path)
    if repo is None:
        raise _fail("--issue needs a GitHub URL, or a folder whose origin is on GitHub.")
    try:
        return issue_report(GitHub(find_token()).issue(repo, number))
    except GitHubError as error:
        raise _fail(str(error)) from error


@app.command()
def investigate(
    path: RepoPath,
    bug: Annotated[str | None, typer.Argument(help="What goes wrong, or use --issue.")] = None,
    issue: Annotated[int | None, typer.Option(min=1, help="A GitHub issue number.")] = None,
    effort: EffortOption = Effort.high,
    no_vectors: NoVectors = False,
    ref: RefOption = None,
    as_json: JsonOption = False,
) -> None:
    """Find the root cause of a bug. Sends the excerpts it reads to the Claude API."""
    if (issue is None) == (not (bug or "").strip()):
        raise _fail("Describe the bug or give --issue, one of the two.")
    report = _report_from_issue(path, issue) if issue is not None else bug or ""
    with _open_index(path, no_vectors, ref) as (opened, embedder, _), _claude_errors():
        agent = Agent(connect(), CodeTools(opened, embedder), effort=effort, on_step=_step)
        checked = answer(agent, investigation_prompt(report))
        _print_answer(checked, agent.usage, as_json)
