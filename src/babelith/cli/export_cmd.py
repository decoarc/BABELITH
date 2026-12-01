"""`babelith export`: readable copies of a job's outputs under <workspace>/exports."""

from __future__ import annotations

import json

import typer

from babelith.application.exports import export_job, missing_units
from babelith.application.jobs import get_job
from babelith.cli.common import fail, open_context, workspace_option
from babelith.domain.errors import BabelithError
from babelith.domain.states import JobState


def export_command(
    ctx: typer.Context,
    job_id: str = typer.Argument(..., help="Job a exportar."),
    fmt: str = typer.Option("all", "--format", help="srt, vtt ou all (padrão)."),
    json_output: bool = typer.Option(False, "--json", help="Saída em JSON."),
) -> None:
    """Exporta as legendas (original e destino) para a pasta de exports; nunca sobrescreve."""
    app_ctx = open_context(workspace_option(ctx))
    try:
        with app_ctx.session() as s:
            paths = export_job(s, app_ctx.ws, job_id, fmt)
            review = get_job(s, job_id).state == JobState.needs_review
            missing = missing_units(s, job_id) if review else 0
    except BabelithError as e:
        fail(e)
    if missing:
        noun = "unidade sem tradução" if missing == 1 else "unidades sem tradução"
        typer.echo(
            f"aviso: job em revisão: {missing} {noun} ficaram fora da legenda de destino; "
            f"veja `babelith jobs issues {job_id}`",
            err=True,
        )
    if json_output:
        typer.echo(json.dumps({"paths": [str(p) for p in paths], "format": fmt,
                               "missing_units": missing}, ensure_ascii=False))  # fmt: skip
    else:
        for p in paths:
            typer.echo(str(p))
