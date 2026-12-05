"""`babelith worker run`: the single executor of the workspace (spec §8.2)."""

from __future__ import annotations

import json

import typer

from babelith.application.worker import Worker
from babelith.cli.common import EXIT_FAILED, open_context, workspace_option
from babelith.infrastructure.lock import WorkerAlreadyRunning

worker_app = typer.Typer(no_args_is_help=True, help="Executor das tasks.")


@worker_app.command("run")
def run(
    ctx: typer.Context,
    until_idle: bool = typer.Option(False, "--until-idle", help="Sai quando a fila esvaziar."),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Executa a fila em primeiro plano (um worker por workspace)."""
    app_ctx = open_context(workspace_option(ctx))
    try:
        summary = Worker(app_ctx).run(until_idle=until_idle)
    except WorkerAlreadyRunning as e:
        typer.echo(f"erro: {e}. Use o worker em execução ou encerre-o antes.", err=True)
        raise typer.Exit(EXIT_FAILED) from None
    data = {
        "tasks_succeeded": summary.tasks_succeeded,
        "tasks_failed": summary.tasks_failed,
        "cache_hits": summary.cache_hits,
        "recovery": summary.recovery.__dict__,
        "suspended_reason": summary.suspended_reason,
        "stopped_by_request": summary.stopped_by_request,
    }
    if json_output:
        typer.echo(json.dumps(data, ensure_ascii=False))
    else:
        typer.echo(
            f"concluídas={data['tasks_succeeded']} falhas={data['tasks_failed']} "
            f"cache={data['cache_hits']} recuperadas={summary.recovery.interrupted_tasks}"
        )
        if summary.stopped_by_request:
            typer.echo("worker parado a pedido.")
        if summary.suspended_reason == "quota":
            typer.echo("fila suspensa: quota do workspace excedida (rode babelith gc).")
        elif summary.suspended_reason == "disk":
            typer.echo("fila suspensa: pouco espaço livre em disco.")
