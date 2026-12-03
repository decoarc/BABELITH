from datetime import timedelta
from pathlib import Path

import pytest
from fixtures.db import make_media
from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.expansion import expand_batches, expand_chunks, expand_dub_batches
from babelith.application.jobs import JobRequest, create_job, job_tasks
from babelith.application.planning import new_task
from babelith.application.tasks import (
    commit_task,
    refresh_readiness,
    start_task,
    try_cache_hit,
)
from babelith.asr.chunking import ChunkPlan, plan_chunks
from babelith.config.settings import ExecutionSettings, Settings
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import utcnow
from babelith.domain.states import JobMode, TaskState
from babelith.engines.registry import load_registry
from babelith.infrastructure.db.models import Chunk, Job, Task, TaskDependency
from babelith.infrastructure.workspace import Workspace
from babelith.text.sentences import SentenceInput, segment_sentences
from babelith.translate.units import SentencesDoc, sentences_doc

REPO = Path(__file__).resolve().parents[2]
EXEC = ExecutionSettings(min_free_disk_mb=0)


def _job(s: Session, source: str = "zh-CN", media_id: str | None = None) -> Job:
    mid = media_id or make_media(s).id
    req = JobRequest(mid, source, "pt-BR", JobMode.subtitles, "fake", None)
    reg = load_registry(REPO / "config" / "engines.yaml")
    return create_job(s, req, REPO / "config" / "profiles", reg, Settings())[0]


def _stage(s: Session, job: Job, stage: str) -> list[Task]:
    return [t for t in job_tasks(s, job.id) if t.stage == stage]


def _plan3() -> ChunkPlan:
    return plan_chunks(700_000, [])


def _deps(s: Session, task: Task) -> set[str]:
    rows = s.scalars(select(TaskDependency).where(TaskDependency.task_id == task.id)).all()
    return {s.get(Task, d.depends_on_task_id).stage for d in rows}  # type: ignore[union-attr]


def test_initial_m3_pipeline(db_session: Session) -> None:
    job = _job(db_session)
    st = {t.stage: t.state for t in job_tasks(db_session, job.id)}
    assert st == {"extract_audio": "ready", "plan_chunks": "pending", "merge_transcript": "pending",
                  "segment_sentences": "pending", "build_subtitles": "pending"}  # fmt: skip
    (plan,) = _stage(db_session, job, "plan_chunks")
    (merge,) = _stage(db_session, job, "merge_transcript")
    (sent,) = _stage(db_session, job, "segment_sentences")
    (subs,) = _stage(db_session, job, "build_subtitles")
    assert {t.engine_id for t in (plan, merge, sent, subs)} == {"builtin_cpu"}
    assert _deps(db_session, plan) == {"extract_audio"}
    assert _deps(db_session, merge) == {"extract_audio", "plan_chunks"}
    assert _deps(db_session, sent) == {"merge_transcript"}
    assert _deps(db_session, subs) == {"merge_transcript", "segment_sentences"}


def test_detect_language_only_when_auto(db_session: Session) -> None:
    job = _job(db_session, source="auto")
    (det,) = _stage(db_session, job, "detect_language")
    assert det.engine_id == "fake_asr"
    assert _deps(db_session, det) == {"extract_audio", "plan_chunks"}
    (merge,) = _stage(db_session, job, "merge_transcript")
    assert "detect_language" in _deps(db_session, merge)
    en = _job(db_session, source="en", media_id=job.media_id)
    assert _stage(db_session, en, "detect_language") == []


def test_expand_creates_one_asr_task_per_chunk_and_links_merge(db_session: Session) -> None:
    job = _job(db_session, source="auto")
    (plan_task,) = _stage(db_session, job, "plan_chunks")
    assert expand_chunks(db_session, plan_task, _plan3()) == 3
    asr = sorted(_stage(db_session, job, "asr"), key=lambda t: t.unit_key)
    assert [t.unit_key for t in asr] == ["chunk:0000", "chunk:0001", "chunk:0002"]
    assert all(t.engine_id == "fake_asr" and t.state == "pending" for t in asr)
    assert all(_deps(db_session, t) == {"extract_audio", "plan_chunks", "detect_language"}
               for t in asr)  # fmt: skip
    (merge,) = _stage(db_session, job, "merge_transcript")
    merge_deps = db_session.scalars(
        select(TaskDependency.depends_on_task_id).where(TaskDependency.task_id == merge.id)
    ).all()
    assert {t.id for t in asr} <= set(merge_deps)
    chunks = db_session.scalars(select(Chunk).where(Chunk.job_id == job.id)).all()
    assert sorted((c.ordinal, c.task_id) for c in chunks) == [(i, t.id) for i, t in enumerate(asr)]
    assert chunks[0].plan_hash == _plan3().plan_hash
    assert job.progress_total == len(job_tasks(db_session, job.id))


def test_expand_is_idempotent(db_session: Session) -> None:
    job = _job(db_session)
    (plan_task,) = _stage(db_session, job, "plan_chunks")
    expand_chunks(db_session, plan_task, _plan3())
    assert expand_chunks(db_session, plan_task, _plan3()) == 0
    assert len(_stage(db_session, job, "asr")) == 3
    assert len(db_session.scalars(select(Chunk)).all()) == 3


def test_expand_with_different_plan_hash_raises_invalid_output(db_session: Session) -> None:
    job = _job(db_session)
    (plan_task,) = _stage(db_session, job, "plan_chunks")
    expand_chunks(db_session, plan_task, _plan3())
    with pytest.raises(BabelithError) as e:
        expand_chunks(db_session, plan_task, plan_chunks(900_000, []))
    assert e.value.code is ErrorCode.INVALID_OUTPUT


def test_merge_not_ready_until_all_asr_succeeded(db_session: Session) -> None:
    job = _job(db_session)
    for t in job_tasks(db_session, job.id):
        if t.stage in ("extract_audio", "plan_chunks"):
            t.state = "succeeded"
    (plan_task,) = _stage(db_session, job, "plan_chunks")
    expand_chunks(db_session, plan_task, _plan3())
    asr = sorted(_stage(db_session, job, "asr"), key=lambda t: t.unit_key)
    asr[0].state = asr[1].state = "succeeded"
    refresh_readiness(db_session, utcnow() + timedelta(seconds=1))
    (merge,) = _stage(db_session, job, "merge_transcript")
    assert merge.state == "pending" and asr[2].state == "ready"


def _run_plan_task(s: Session, ws: Workspace, job: Job, plan: ChunkPlan, fp: str) -> bool:
    (plan_task,) = _stage(s, job, "plan_chunks")
    plan_task.state = "ready"
    claim = start_task(s, ws, plan_task.id, "wks_t", EXEC, utcnow() + timedelta(seconds=1))
    assert claim is not None
    if try_cache_hit(s, ws, claim, fp):
        return True
    out = claim.work_dir / "chunk_plan.json"
    out.write_text(plan.to_json(), encoding="utf-8")
    assert commit_task(s, ws, claim, [("chunk_plan", out, "chunk_plan", "json")], fp, {})
    return False


def test_commit_of_plan_chunks_expands(db_session: Session, ws: Workspace) -> None:
    job = _job(db_session)
    assert _run_plan_task(db_session, ws, job, _plan3(), "fp1") is False
    assert len(_stage(db_session, job, "asr")) == 3


def test_cache_hit_of_plan_chunks_still_expands(db_session: Session, ws: Workspace) -> None:
    j1 = _job(db_session)
    _run_plan_task(db_session, ws, j1, _plan3(), "fp1")
    j2 = _job(db_session, source="zh-CN", media_id=j1.media_id)
    assert _run_plan_task(db_session, ws, j2, _plan3(), "fp1") is True
    assert len(_stage(db_session, j2, "asr")) == 3
    assert len(db_session.scalars(select(Chunk).where(Chunk.job_id == j2.id)).all()) == 3


def _sentences(n: int = 7) -> SentencesDoc:
    segs = [SentenceInput(f"seg_{i:05d}", i * 3000, i * 3000 + 2500, f"Sentence number {i}.")
            for i in range(n)]  # fmt: skip
    return sentences_doc(segment_sentences(segs, "en"), job_id="job_x", locale="en",
                         transcript_sha256="a" * 64, params={})  # fmt: skip


def test_expand_batches_idempotent(db_session: Session) -> None:
    job = _job(db_session)
    (sent,) = _stage(db_session, job, "segment_sentences")
    assert expand_batches(db_session, sent, _sentences(), 3) == 3
    tr = sorted(_stage(db_session, job, "translate"), key=lambda t: t.unit_key)
    assert [t.unit_key for t in tr] == ["batch:0000", "batch:0001", "batch:0002"]
    assert all(t.engine_id == "fake_mt" and t.state == "pending" for t in tr)
    assert all(_deps(db_session, t) == {"segment_sentences"} for t in tr)
    (subs,) = _stage(db_session, job, "build_subtitles")
    assert "translate" in _deps(db_session, subs)
    assert expand_batches(db_session, sent, _sentences(), 3) == 0
    assert len(_stage(db_session, job, "translate")) == 3
    assert job.progress_total == len(job_tasks(db_session, job.id))
    with pytest.raises(BabelithError) as e:
        expand_batches(db_session, sent, _sentences(), 2)
    assert e.value.code is ErrorCode.INVALID_OUTPUT


def test_build_subtitles_waits_for_all_translate(db_session: Session) -> None:
    job = _job(db_session)
    for t in job_tasks(db_session, job.id):
        if t.stage != "build_subtitles":
            t.state = "succeeded"
    (sent,) = _stage(db_session, job, "segment_sentences")
    expand_batches(db_session, sent, _sentences(), 3)
    tr = sorted(_stage(db_session, job, "translate"), key=lambda t: t.unit_key)
    tr[0].state = tr[1].state = "succeeded"
    refresh_readiness(db_session, utcnow() + timedelta(seconds=1))
    (subs,) = _stage(db_session, job, "build_subtitles")
    assert subs.state == "pending" and tr[2].state == "ready"
    tr[2].state = "succeeded"
    refresh_readiness(db_session, utcnow() + timedelta(seconds=1))
    assert subs.state == "ready"


def _run_sentences_task(s: Session, ws: Workspace, job: Job, doc: SentencesDoc, fp: str) -> bool:
    (task,) = _stage(s, job, "segment_sentences")
    task.state = "ready"
    claim = start_task(s, ws, task.id, "wks_t", EXEC, utcnow() + timedelta(seconds=1))
    assert claim is not None
    if try_cache_hit(s, ws, claim, fp):
        return True
    out = claim.work_dir / "sentences.json"
    out.write_text(doc.model_dump_json(), encoding="utf-8")
    assert commit_task(s, ws, claim, [("sentences", out, "sentences", "json")], fp, {})
    return False


def test_cache_hit_of_segment_sentences_still_expands(db_session: Session, ws: Workspace) -> None:
    j1 = _job(db_session)
    assert _run_sentences_task(db_session, ws, j1, _sentences(90), "fp1") is False
    assert len(_stage(db_session, j1, "translate")) == 3  # 40 units per task (fake profile)
    j2 = _job(db_session, media_id=j1.media_id)
    assert _run_sentences_task(db_session, ws, j2, _sentences(90), "fp1") is True
    assert len(_stage(db_session, j2, "translate")) == 3


def _dub_job(s: Session) -> Job:
    req = JobRequest(make_media(s).id, "en", "pt-BR", JobMode.full, "fake", None)
    reg = load_registry(REPO / "config" / "engines.yaml")
    return create_job(s, req, REPO / "config" / "profiles", reg, Settings())[0]


def test_fit_and_mix_wiring(db_session: Session) -> None:
    job = _dub_job(db_session)
    (plan,) = _stage(db_session, job, "plan_utterances")
    assert expand_dub_batches(db_session, plan, 80, 40) == 4
    (fit,) = _stage(db_session, job, "fit")
    (mix,) = _stage(db_session, job, "mix")
    fit_deps = db_session.scalars(
        select(TaskDependency.depends_on_task_id).where(TaskDependency.task_id == fit.id)
    ).all()
    stages = sorted(db_session.get(Task, d).stage for d in fit_deps)  # type: ignore[union-attr]
    assert stages == ["adapt", "adapt", "plan_utterances", "tts", "tts"]
    assert {"plan_utterances", "fit"} <= _deps(db_session, mix)
    assert "build_dub_preview" not in {t.stage for t in job_tasks(db_session, job.id)}


def test_legacy_preview_job_still_expands(db_session: Session) -> None:
    job = _dub_job(db_session)
    for stage in ("mix", "fit"):
        (t,) = _stage(db_session, job, stage)
        for d in db_session.scalars(
            select(TaskDependency).where(
                (TaskDependency.task_id == t.id) | (TaskDependency.depends_on_task_id == t.id)
            )
        ).all():
            db_session.delete(d)
        db_session.flush()
        db_session.delete(t)
    db_session.flush()
    (plan,) = _stage(db_session, job, "plan_utterances")
    preview = new_task(job, "build_dub_preview", "builtin_cpu", "full", 3, TaskState.pending)
    db_session.add(preview)
    db_session.flush()
    db_session.add(TaskDependency(task_id=preview.id, depends_on_task_id=plan.id))
    db_session.flush()
    assert expand_dub_batches(db_session, plan, 80, 40) == 4
    assert _deps(db_session, preview) == {"plan_utterances", "adapt", "tts"}
    assert not _stage(db_session, job, "fit")
