"""BABELITH command-line interface."""

from pathlib import Path

import typer

from babelith import __version__
from babelith.cli.common import (
    EXIT_DEPENDENCY,
    REPO_ROOT,
    ensure_utf8_output,
    workspace_option,
)
from babelith.cli.import_cmd import import_command
from babelith.doctor.models import CheckStatus
from babelith.doctor.run import render_text, run_doctor
from babelith.util.paths import default_workspace

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main(
    ctx: typer.Context,
    workspace: Path | None = typer.Option(
        None, "--workspace", help="Workspace (padrão: BABELITH_WORKSPACE ou %LOCALAPPDATA%)."
    ),
) -> None:
    """BABELITH: dublagem e legendagem local de aulas."""
    ensure_utf8_output()
    ctx.obj = {"workspace": workspace}


@app.command()
def version() -> None:
    """Imprime a versão do pacote."""
    typer.echo(__version__)


@app.command()
def doctor(
    ctx: typer.Context,
    json_output: bool = typer.Option(False, "--json", help="Emite o relatório em JSON."),
    runtimes: bool = typer.Option(False, "--runtimes", help="Executa o probe de cada runtime."),
) -> None:
    """Verifica o ambiente (Python, FFmpeg, GPU, disco, pastas sincronizadas)."""
    ws = workspace_option(ctx) or default_workspace()
    report = run_doctor(ws, REPO_ROOT, include_runtimes=runtimes)
    typer.echo(report.model_dump_json(indent=2) if json_output else render_text(report))
    if any(c.status is CheckStatus.FAIL for c in report.checks):
        raise typer.Exit(EXIT_DEPENDENCY)


app.command("import")(import_command)

from babelith.cli.export_cmd import export_command  # noqa: E402

app.command("export")(export_command)

from babelith.cli.jobs_cmd import jobs_app  # noqa: E402

app.add_typer(jobs_app, name="jobs")
from babelith.cli.worker_cmd import worker_app  # noqa: E402

app.add_typer(worker_app, name="worker")
from babelith.cli.voices_cmd import voices_app  # noqa: E402

app.add_typer(voices_app, name="voices")
from babelith.cli.dub_cmd import dub_app  # noqa: E402

app.add_typer(dub_app, name="dub")
from babelith.cli.gc_cmd import gc_command  # noqa: E402

app.command("gc")(gc_command)
from babelith.cli.courses_cmd import courses_app  # noqa: E402

app.add_typer(courses_app, name="courses")
from babelith.cli.ui_cmd import ui_command  # noqa: E402

app.command("ui")(ui_command)
from babelith.cli.desktop_cmd import desktop_command  # noqa: E402

app.command("desktop")(desktop_command)
