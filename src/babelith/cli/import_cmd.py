"""`babelith import`: register local media files (spec §5.1, §10.1)."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from babelith.application.importing import import_media
from babelith.cli.common import EXIT_FAILED, EXIT_INVALID, open_context, workspace_option


def import_command(
    ctx: typer.Context,
    path: Path = typer.Argument(..., help="Arquivo ou pasta de mídia."),
    recursive: bool = typer.Option(False, "--recursive", "-r", help="Varre subpastas."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Mostra o que seria importado."),
    json_output: bool = typer.Option(False, "--json", help="Saída em JSON."),
) -> None:
    """Importa mídia local: probe, faixa de fala e hash. Nunca altera os originais."""
    if not path.exists():
        typer.echo(f"erro: caminho não encontrado: {path}", err=True)
        raise typer.Exit(EXIT_INVALID)
    app_ctx = open_context(workspace_option(ctx))
    with app_ctx.session() as s:
        report = import_media(s, path, recursive=recursive, dry_run=dry_run, commit=s.commit)
    items = [
        {
            "path": str(i.path),
            "status": i.status,
            "media_id": i.media_id,
            "error_code": i.error_code.value if i.error_code else None,
            "message": i.message,
        }
        for i in report.items
    ]
    if json_output:
        out = {"course_id": report.course_id, "dry_run": dry_run, "items": items}
        typer.echo(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        for i in items:
            extra = i["media_id"] or f"{i['error_code']}: {i['message']}"
            typer.echo(f"{i['status']:9} {extra}  {i['path']}")
        if not items:
            typer.echo("nenhuma mídia encontrada")
    if any(i["status"] == "failed" for i in items):
        raise typer.Exit(EXIT_FAILED)
