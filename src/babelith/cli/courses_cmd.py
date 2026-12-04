"""`babelith courses ...`: course list and status with structural QA (ADR 0008 §7)."""

from __future__ import annotations

import json
from dataclasses import asdict

import typer

from babelith.application.courses import course_status, list_courses
from babelith.cli.common import EXIT_FAILED, fail, open_context, workspace_option
from babelith.domain.errors import BabelithError

courses_app = typer.Typer(no_args_is_help=True, help="Cursos importados e seu andamento.")


def _hms(ms: int) -> str:
    h, rem = divmod(ms // 1000, 3600)
    return f"{h:d}:{rem // 60:02d}:{rem % 60:02d}"


@courses_app.command("list")
def list_command(ctx: typer.Context, json_output: bool = typer.Option(False, "--json")) -> None:
    """Lista os cursos."""
    with open_context(workspace_option(ctx)).session() as s:
        rows = list_courses(s)
    if json_output:
        typer.echo(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    for r in rows:
        typer.echo(f"{r['id']}  aulas={r['media']:<4} jobs={r['jobs']:<4} {r['title']}")


@courses_app.command("status")
def status_command(
    ctx: typer.Context, course_id: str, json_output: bool = typer.Option(False, "--json")
) -> None:
    """Andamento de cada aula do curso e problemas estruturais (sem texto da aula)."""
    app_ctx = open_context(workspace_option(ctx))
    try:
        with app_ctx.session() as s:
            rep = course_status(s, app_ctx.ws, course_id)
    except BabelithError as e:
        fail(e)
    if json_output:
        typer.echo(json.dumps(asdict(rep), ensure_ascii=False, indent=1))
    else:
        typer.echo(f"{rep.title} ({rep.course_id}), {len(rep.rows)} aulas, "
                   f"{_hms(rep.total_duration_ms)}")  # fmt: skip
        for r in rep.rows:
            prog = f"{r.progress[0]}/{r.progress[1]}" if r.progress else "-"
            ready = "pronto" if r.export_ready else "-"
            err = f" [{r.last_error_code}]" if r.last_error_code else ""
            typer.echo(f"  {r.state or 'sem job':24} {prog:>9} bloqueios={r.blockers_open:<3} "
                       f"{ready:6} {r.path}{err}")  # fmt: skip
        c = rep.counts
        typer.echo(f"prontos={c['ready']} revisão={c['review']} falhas={c['failed']} "
                   f"cancelados={c['cancelled']} andamento={c['active']} "
                   f"sem_job={c['no_job']}")  # fmt: skip
        if rep.problems:
            typer.echo("problemas:")
            for p in rep.problems:
                typer.echo(f"  {p.code} {p.job_id}: {p.detail}")
    if rep.problems:
        raise typer.Exit(EXIT_FAILED)
