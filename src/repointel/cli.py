"""Command line interface."""

import typer

from repointel import __version__

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """Ask questions about a code repository."""


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)
