"""Dubbing stages in the worker (ADR 0006): utterances, adaptation, TTS, preview, edits."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select

from babelith.application.context import AppContext
from babelith.application.importing import import_media
from babelith.application.jobs import JobRequest, create_job, job_tasks
from babelith.application.worker import Worker
from babelith.cli.common import open_context
from babelith.domain.states import JobMode
from babelith.dub.utterances import UtterancesDoc
from babelith.engines.registry import load_registry
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import Artifact, Task, TaskDependency, TaskOutput

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.ffmpeg


def make_ctx(
    tmp: Path, adapt: dict[str, Any] | None = None, tts: dict[str, Any] | None = None,
    upt: int = 2,
) -> AppContext:  # fmt: skip
    d = tmp / "profiles"
    d.mkdir(exist_ok=True)
    prof = yaml.safe_load((REPO / "config" / "profiles" / "fake.yaml").read_text("utf-8"))
    prof["params"]["utterances"]["units_per_task"] = upt
    prof["params"]["adapt"]["behavior"] = adapt or {}
    prof["params"]["tts"]["behavior"] = tts or {}
    (d / "fake.yaml").write_text(yaml.safe_dump(prof, allow_unicode=True), "utf-8")
    ctx = open_context(tmp / "ws 明 ação", profiles_dir=d)
    ex = ctx.settings.execution
    ex.engine_heartbeat_seconds, ex.engine_stall_timeout_seconds, ex.min_free_disk_mb = 0.5, 30, 0
    return ctx


def create(ctx: AppContext, media: Path, mode: JobMode = JobMode.audio, **kw: Any) -> str:
    reg = load_registry(ctx.engines_path)
    with ctx.session() as s:
        mid = import_media(s, media, recursive=False).items[0].media_id
        assert mid is not None
        req = JobRequest(mid, "en", "pt-BR", mode, "fake", None, **kw)
        return create_job(s, req, ctx.profiles_dir, reg, ctx.settings,
                          voices_dir=ctx.ws.voices_dir)[0].id  # fmt: skip


def tasks(ctx: AppContext, job_id: str, stage: str) -> list[Task]:
    with ctx.session() as s:
        return sorted((t for t in job_tasks(s, job_id) if t.stage == stage),
                      key=lambda t: t.unit_key)  # fmt: skip


def output(ctx: AppContext, task: Task, role: str) -> Path:
    with ctx.session() as s:
        o = s.scalars(
            select(TaskOutput).where(TaskOutput.task_id == task.id, TaskOutput.role == role)
        ).one()
        art = s.get(Artifact, o.artifact_id)
        assert art is not None
        return artifact_path(ctx.ws, art)


def utterances(ctx: AppContext, job_id: str) -> UtterancesDoc:
    (t,) = tasks(ctx, job_id, "plan_utterances")
    return UtterancesDoc.model_validate_json(output(ctx, t, "utterances").read_text("utf-8"))


def deps_of(ctx: AppContext, task: Task) -> set[str]:
    with ctx.session() as s:
        return set(s.scalars(select(TaskDependency.depends_on_task_id)
                             .where(TaskDependency.task_id == task.id)).all())  # fmt: skip


def test_plan_expands_adapt_and_tts(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    doc = utterances(ctx, job_id)
    n = len(doc.utterances)
    assert n >= 3 and doc.rate_sps == 5.5 and not doc.rate_calibrated
    assert all(u.budget_ms >= 0 and u.window_end_ms >= u.window_start_ms for u in doc.utterances)
    assert [u.id for u in doc.utterances] == sorted(u.id for u in doc.utterances)
    adapt, tts = tasks(ctx, job_id, "adapt"), tasks(ctx, job_id, "tts")
    expected = [f"batch:{i:04d}" for i in range(-(-n // 2))]
    assert [t.unit_key for t in adapt] == expected == [t.unit_key for t in tts]
    adapt_ids = {t.id for t in adapt}
    assert all(adapt_ids <= deps_of(ctx, t) for t in tts)  # every tts waits for every adapt
    (prev,) = tasks(ctx, job_id, "build_dub_preview")
    assert {t.id for t in tts} <= deps_of(ctx, prev)
    (plan,) = tasks(ctx, job_id, "plan_utterances")
    assert {t.id for t in tasks(ctx, job_id, "translate")} <= deps_of(ctx, plan)
    assert plan.state == "succeeded" and plan.fingerprint
