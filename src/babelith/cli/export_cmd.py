"""`babelith export`: readable copies of a job's outputs under <workspace>/exports."""

from __future__ import annotations

import json

import typer

from babelith.application.exports import export_job
from babelith.cli.common import fail, open_context, workspace_option
from babelith.domain.errors import BabelithError


def export_command(
    ctx: typer.Context,
    job_id: str = typer.Argument(..., help="Job a exportar."),
    fmt: str = typer.Option("srt", "--format", help="Formato (M2: srt)."),
    json_output: bool = typer.Option(False, "--json", help="Saída em JSON."),
) -> None:
    """Exporta a legenda original (SRT) para a pasta de exports; nunca sobrescreve."""
    app_ctx = open_context(workspace_option(ctx))
    try:
        with app_ctx.session() as s:
            path = export_job(s, app_ctx.ws, job_id, fmt)
    except BabelithError as e:
        fail(e)
    if json_output:
        typer.echo(json.dumps({"path": str(path), "format": fmt}, ensure_ascii=False))
    else:
        typer.echo(str(path))
