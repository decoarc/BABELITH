"""`babelith gc`: dry-run garbage collection and full verification (ADR 0008 §5–6)."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

import typer

from babelith.application.gc import CATEGORIES, apply_gc, plan_gc, verify_all
from babelith.cli.common import EXIT_CONFLICT, EXIT_FAILED, open_context, workspace_option
from babelith.domain.ids import new_id, utcnow
from babelith.infrastructure.lock import WorkerAlreadyRunning, WorkerLock

_MB = 1024 * 1024


def gc_command(
    ctx: typer.Context,
    apply: bool = typer.Option(False, "--apply", help="Remove de fato (sem isto, só lista)."),
    verify: bool = typer.Option(
        False, "--verify", help="Confere o hash de todos os artefatos referenciados."
    ),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Lista (e com --apply remove) o que o workspace não usa mais. Nunca toca em exports,
    vozes, modelos, originais ou artefatos referenciados."""
    app_ctx = open_context(workspace_option(ctx))
    exe = app_ctx.settings.execution
    try:
        with WorkerLock(app_ctx.ws.lock_path, new_id("gcs")):
            now = utcnow()
            with app_ctx.session() as s:
                plan = plan_gc(s, app_ctx.ws, exe, now)
            result = None
            if apply:
                with app_ctx.session() as s:
                    result = apply_gc(s, app_ctx.ws, plan, exe, now)
            report = None
            if verify:
                with app_ctx.session() as s:
                    report = verify_all(s, app_ctx.ws, requeue=apply)
    except WorkerAlreadyRunning:
        typer.echo("erro: o worker está em execução; encerre-o antes do gc.", err=True)
        raise typer.Exit(EXIT_CONFLICT) from None
    counts, sizes = plan.count_by_category(), plan.bytes_by_category()
    data: dict[str, Any] = {
        "dry_run": not apply,
        "plan": {c: {"items": counts[c], "bytes": sizes[c]} for c in CATEGORIES},
        "result": asdict(result) if result is not None else None,
        "verify": None
        if report is None
        else {"checked": report.checked, "bad": len(report.bad), "artifacts": report.bad},
    }
    if json_output:
        typer.echo(json.dumps(data, ensure_ascii=False))
    else:
        for c in CATEGORIES:
            typer.echo(f"{c}: {counts[c]} itens, {sizes[c] / _MB:.1f} MB")
        if result is None:
            typer.echo("nada foi removido (use --apply)")
        else:
            typer.echo(f"removidos={result.removed} liberados={result.freed_bytes / _MB:.1f} MB")
            for path, err in result.errors:
                typer.echo(f"  falhou ({err}): {path}")
        if report is not None:
            typer.echo(f"verificados={report.checked} inválidos={len(report.bad)}"
                       + ("" if apply else " (use --apply para reprocessar)"))  # fmt: skip
    if report is not None and report.bad:
        raise typer.Exit(EXIT_FAILED)
