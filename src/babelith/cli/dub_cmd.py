"""`babelith dub ...`: inspect and edit the dubbed utterances of a job (ADR 0006 §6)."""

from __future__ import annotations

import json

import typer

from babelith.application.dub_view import dub_rows
from babelith.application.edits import apply_dub_edit
from babelith.cli.common import fail, open_context, workspace_option
from babelith.domain.errors import BabelithError, ErrorCode

dub_app = typer.Typer(no_args_is_help=True, help="Falas da dublagem: ver e editar.")


def _ms(v: int | None) -> str:
    return "—" if v is None else f"{v / 1000:.2f}s"


@dub_app.command("show")
def show(
    ctx: typer.Context,
    job_id: str = typer.Argument(..., help="Job de dublagem."),
    unit: str | None = typer.Option(None, "--unit", help="Só esta fala (ex.: sen_00012)."),
    json_output: bool = typer.Option(False, "--json", help="Saída em JSON."),
) -> None:
    """Status, orçamento, estimativa e duração medida de cada fala (e o texto, só aqui)."""
    app_ctx = open_context(workspace_option(ctx))
    try:
        with app_ctx.session() as s:
            rows = dub_rows(s, app_ctx.ws, job_id, unit)
    except BabelithError as e:
        fail(e)
    if json_output:
        typer.echo(json.dumps({"job_id": job_id, "units": rows}, ensure_ascii=False, indent=1))
        return
    for r in rows:
        flag = " (editada)" if r["edited"] else ""
        over = f"  +{r['over_window_ms']}ms fora" if r["over_window_ms"] else ""
        typer.echo(f"{r['id']}  {r['adaptation_status'] or '—':17} take {r['take'] or '—':6} "
                   f"orçamento {_ms(r['budget_ms'])}  estimado {_ms(r['estimated_ms'])}  "
                   f"medido {_ms(r['measured_ms'])}{over}{flag}")  # fmt: skip
        if unit is not None or r["edited"]:
            typer.echo(f"    tradução: {r['translated_text']}")
            typer.echo(f"    dublagem: {r['dub_text'] or '—'}")


@dub_app.command("edit")
def edit(
    ctx: typer.Context,
    job_id: str = typer.Argument(..., help="Job de dublagem."),
    unit_id: str = typer.Argument(..., help="Fala a editar (ex.: sen_00012)."),
    text: str | None = typer.Option(None, "--text", help="Novo texto falado."),
    reset: bool = typer.Option(False, "--reset", help="Volta ao texto automático."),
    json_output: bool = typer.Option(False, "--json", help="Saída em JSON."),
) -> None:
    """Troca o texto de uma fala; só ela é sintetizada de novo no próximo `worker run`."""
    app_ctx = open_context(workspace_option(ctx))
    try:
        if (text is None) == (not reset):
            raise BabelithError(ErrorCode.INVALID_INPUT, 'use --text "…" ou --reset (só um)')
        with app_ctx.session() as s:
            ids = apply_dub_edit(s, app_ctx.ws, job_id, unit_id, None if reset else text)
    except BabelithError as e:
        fail(e)
    if json_output:
        typer.echo(json.dumps({"job_id": job_id, "unit_id": unit_id, "reset": reset,
                               "tasks_reset": ids}))  # fmt: skip
    else:
        what = "voltou ao texto automático" if reset else "editada"
        typer.echo(f"fala {unit_id} {what}; {len(ids)} tasks na fila: rode `babelith worker run`")
