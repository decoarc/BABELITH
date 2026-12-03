"""`babelith jobs ...`: create, inspect and steer jobs (spec §8.1, §10.1)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

import typer
from sqlalchemy.orm import Session

from babelith.application.courses import create_course_jobs
from babelith.application.issues import accept_issue, list_issues
from babelith.application.jobs import (
    JobRequest,
    cancel_job,
    create_job,
    get_job,
    job_status,
    list_jobs,
    pause_job,
    resume_job,
    retry_job,
    set_job_priority,
)
from babelith.cli.common import (
    EXIT_FAILED,
    EXIT_INVALID,
    AppContext,
    fail,
    open_context,
    workspace_option,
)
from babelith.domain.errors import BabelithError
from babelith.domain.states import JobMode
from babelith.engines.registry import load_registry
from babelith.infrastructure.db.models import Job

jobs_app = typer.Typer(no_args_is_help=True, help="Cria e controla jobs.")


def _ctx(ctx: typer.Context) -> AppContext:
    return open_context(workspace_option(ctx))


def _echo_json(data: Any) -> None:
    typer.echo(json.dumps(data, ensure_ascii=False, indent=1))


@jobs_app.command("create")
def create(
    ctx: typer.Context,
    media: str | None = typer.Option(None, "--media", help="ID da mídia importada."),
    course: str | None = typer.Option(
        None, "--course", help="ID do curso: cria um job por aula, na ordem das aulas."
    ),
    target: str = typer.Option(..., "--target", help="Idioma de destino (BCP-47, ex.: pt-BR)."),
    source: str = typer.Option("auto", "--source", help="Idioma de origem ou auto."),
    mode: JobMode = typer.Option(JobMode.subtitles, "--mode", help="subtitles, audio ou full."),
    profile: str = typer.Option("fake", "--profile", help="Perfil em config/profiles."),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
    glossary: str | None = typer.Option(
        None, "--glossary", help="ID do glossário (padrão: o do perfil; 'none' desativa)."
    ),
    voice: str | None = typer.Option(
        None, "--voice", help="Voz da dublagem (padrão: a do perfil; veja babelith voices list)."
    ),
    no_adaptation: bool = typer.Option(
        False,
        "--no-adaptation",
        help="Dublagem sem adaptação de fala pelo LLM (mais falas fora da janela).",
    ),
    priority: int = typer.Option(0, "--priority", help="Prioridade (-100..100, maior primeiro)."),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Cria um job (idempotente com --idempotency-key) ou os jobs de um curso (--course)."""
    if (media is None) == (course is None):
        typer.echo("erro: informe --media ou --course (um dos dois).", err=True)
        raise typer.Exit(EXIT_INVALID)
    if course is not None:
        if idempotency_key is not None:
            typer.echo("erro: --idempotency-key não vale com --course (a chave é derivada).",
                       err=True)  # fmt: skip
            raise typer.Exit(EXIT_INVALID)
        template = JobRequest("", source, target, mode, profile, None, glossary, voice_id=voice,
                              adaptation_enabled=not no_adaptation, priority=priority)  # fmt: skip
        _create_course(ctx, course, template, json_output)
        return
    assert media is not None
    app_ctx = _ctx(ctx)
    try:
        registry = load_registry(app_ctx.engines_path)
        with app_ctx.session() as s:
            req = JobRequest(media, source, target, mode, profile, idempotency_key, glossary,
                             voice_id=voice, adaptation_enabled=not no_adaptation,
                             priority=priority)  # fmt: skip
            job, created = create_job(
                s, req, app_ctx.profiles_dir, registry, app_ctx.settings,
                models_root=app_ctx.ws.models_dir, voices_dir=app_ctx.ws.voices_dir,
            )  # fmt: skip
            out = {"id": job.id, "created": created, "state": job.state}
    except BabelithError as e:
        fail(e)
    if json_output:
        _echo_json(out)
    else:
        typer.echo(f"{'criado' if created else 'existente'}: {out['id']} ({out['state']})")


_STATUS_PT = {"created": "criado", "existing": "existente", "failed": "falhou"}


def _create_course(
    ctx: typer.Context, course_id: str, template: JobRequest, json_output: bool
) -> None:
    app_ctx = _ctx(ctx)
    try:
        registry = load_registry(app_ctx.engines_path)
        with app_ctx.session() as s:
            items = create_course_jobs(
                s, course_id, template, app_ctx.profiles_dir, registry, app_ctx.settings,
                models_root=app_ctx.ws.models_dir, voices_dir=app_ctx.ws.voices_dir,
                commit=s.commit,
            )  # fmt: skip
    except BabelithError as e:
        fail(e)
    if json_output:
        _echo_json({"course_id": course_id, "items": [asdict(i) for i in items]})
    else:
        for i in items:
            code = f" [{i.error_code}]" if i.error_code else ""
            typer.echo(f"{_STATUS_PT[i.status]}: {i.job_id or '-'} {i.path}{code}")
        counts = {k: sum(i.status == k for i in items) for k in _STATUS_PT}
        typer.echo(f"criados={counts['created']} existentes={counts['existing']} "
                   f"falhas={counts['failed']}")  # fmt: skip
    if any(i.status == "failed" for i in items):
        raise typer.Exit(EXIT_FAILED)


@jobs_app.command("list")
def list_command(ctx: typer.Context, json_output: bool = typer.Option(False, "--json")) -> None:
    """Lista os jobs."""
    with _ctx(ctx).session() as s:
        rows = list_jobs(s)
    if json_output:
        _echo_json(rows)
        return
    for r in rows:
        typer.echo(
            f"{r['id']}  {r['state']:24} {r['mode']:9} {r['target_locale']}  "
            f"p={r['priority']:<4} {r['profile']}"
        )


@jobs_app.command("status")
def status(
    ctx: typer.Context, job_id: str, json_output: bool = typer.Option(False, "--json")
) -> None:
    """Estado do job e das tasks (sem texto da aula)."""
    try:
        app_ctx = _ctx(ctx)
        with app_ctx.session() as s:
            st = job_status(s, job_id, app_ctx.ws)
    except BabelithError as e:
        fail(e)
    if json_output:
        _echo_json(st)
        return
    p, c = st["progress"], st["chunks"]
    typer.echo(f"{st['id']}  {st['state']}  {p['done']}/{p['total']}")
    if c["total"]:
        typer.echo(f"  chunks: {c['succeeded']}/{c['total']} concluídos, {c['running']} rodando, "
                   f"{c['failed']} com falha")  # fmt: skip
    if st["issues_open"]:
        typer.echo(f"  issues abertas: {st['issues_open']} (babelith jobs issues {st['id']})")
    for role, path in st["outputs"].items():
        typer.echo(f"  {role}: {path}")
    for t in st["tasks"]:
        err = f"  [{t['last_error_code']}] {t['last_error']}" if t["last_error_code"] else ""
        unit = "" if t["unit_key"] == "full" else f" {t['unit_key']}"
        typer.echo(f"  {t['stage'] + unit:28} {t['state']:10} tentativas={t['attempts']}{err}")


def _action(ctx: typer.Context, fn: Callable[[Session, str], Job], job_id: str) -> None:
    try:
        with _ctx(ctx).session() as s:
            job = fn(s, job_id)
            state = job.state
    except BabelithError as e:
        fail(e)
    typer.echo(f"{job_id}: {state}")


@jobs_app.command("priority", context_settings={"ignore_unknown_options": True})
def priority_command(
    ctx: typer.Context,
    job_id: str,
    priority: int = typer.Argument(..., help="-100..100; maior roda primeiro."),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Muda a prioridade de um job (vale na próxima escolha de engine)."""
    try:
        with _ctx(ctx).session() as s:
            value = set_job_priority(s, job_id, priority).priority
    except BabelithError as e:
        fail(e)
    if json_output:
        _echo_json({"id": job_id, "priority": value})
    else:
        typer.echo(f"prioridade de {job_id}: {value}")


@jobs_app.command("pause")
def pause(ctx: typer.Context, job_id: str) -> None:
    """Impede o início de novas tasks; a task atual termina."""
    _action(ctx, pause_job, job_id)


@jobs_app.command("resume")
def resume(ctx: typer.Context, job_id: str) -> None:
    """Retoma um job pausado ou cancelado (só as tasks restantes)."""
    _action(ctx, resume_job, job_id)


@jobs_app.command("cancel")
def cancel(ctx: typer.Context, job_id: str) -> None:
    """Cancela o job; checkpoints concluídos permanecem."""
    _action(ctx, cancel_job, job_id)


@jobs_app.command("retry")
def retry(ctx: typer.Context, job_id: str) -> None:
    """Reenfileira um job failed, mantendo o histórico de tentativas (e refaz os takes da
    dublagem apagados do cache)."""
    ws = _ctx(ctx).ws
    _action(ctx, lambda s, j: retry_job(s, j, ws), job_id)


def _hms(ms: int | None) -> str:
    if ms is None:
        return "--:--:--"
    h, rem = divmod(ms // 1000, 3600)
    return f"{h:02d}:{rem // 60:02d}:{rem % 60:02d}"


@jobs_app.command("issues")
def issues_command(
    ctx: typer.Context,
    job_id: str,
    all_issues: bool = typer.Option(False, "--all", help="Inclui as resolvidas."),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Problemas para revisão (alucinação suspeita, fronteiras, idioma)."""
    try:
        with _ctx(ctx).session() as s:
            get_job(s, job_id)
            rows: list[dict[str, Any]] = [
                {"id": i.id, "code": i.code, "severity": i.severity, "status": i.status,
                 "unit_key": i.unit_key, "start_ms": i.start_ms, "end_ms": i.end_ms,
                 "message": i.message, "excerpt": i.excerpt, "resolution": i.resolution}
                for i in list_issues(s, job_id, None if all_issues else "open")
            ]  # fmt: skip
    except BabelithError as e:
        fail(e)
    if json_output:
        _echo_json(rows)
        return
    if not rows:
        typer.echo("nenhuma issue aberta")
    for r in rows:
        mark = "" if r["status"] == "open" else f" [{r['status']}]"
        typer.echo(f"{_hms(r['start_ms'])}  {r['severity']:8} {r['code']:26} {r['message']}{mark}")
        typer.echo(f"          id: {r['id']}")
        if r["resolution"]:
            typer.echo(f"          motivo: {r['resolution']}")
        if r["excerpt"]:
            typer.echo(f"          » {r['excerpt']}")


@jobs_app.command("accept")
def accept_command(
    ctx: typer.Context,
    job_id: str,
    issue_id: str,
    reason: str = typer.Option(..., "--reason", help="Por que a exceção é aceitável."),
) -> None:
    """Aceita uma issue (blocker ou warning) como exceção revisada, com o motivo registrado."""
    try:
        with _ctx(ctx).session() as s:
            get_job(s, job_id)
            accept_issue(s, job_id, issue_id, reason)
            state = get_job(s, job_id).state
    except BabelithError as e:
        fail(e)
    typer.echo(f"{job_id}: {state}")
