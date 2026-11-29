"""BABELITH command-line interface."""

from pathlib import Path

import typer

from babelith import __version__
from babelith.doctor.models import CheckStatus
from babelith.doctor.run import render_text, run_doctor
from babelith.util.paths import default_workspace

app = typer.Typer(no_args_is_help=True, add_completion=False)

EXIT_DEPENDENCY = 3
REPO_ROOT = Path(__file__).resolve().parents[2]


@app.callback()
def main() -> None:
    """BABELITH: dublagem e legendagem local de aulas."""


@app.command()
def version() -> None:
    """Imprime a versão do pacote."""
    typer.echo(__version__)


@app.command()
def doctor(
    json_output: bool = typer.Option(False, "--json", help="Emite o relatório em JSON."),
    runtimes: bool = typer.Option(False, "--runtimes", help="Executa o probe de cada runtime."),
) -> None:
    """Verifica o ambiente (Python, FFmpeg, GPU, disco, pastas sincronizadas)."""
    report = run_doctor(default_workspace(), REPO_ROOT, include_runtimes=runtimes)
    typer.echo(report.model_dump_json(indent=2) if json_output else render_text(report))
    if any(c.status is CheckStatus.FAIL for c in report.checks):
        raise typer.Exit(EXIT_DEPENDENCY)
