"""BABELITH command-line interface."""

import typer

from babelith import __version__

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """BABELITH: dublagem e legendagem local de aulas."""


@app.command()
def version() -> None:
    """Imprime a versão do pacote."""
    typer.echo(__version__)
