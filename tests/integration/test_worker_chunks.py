"""M2 worker behaviour with the fake ASR runtime: chunks, VAD silence, language, batching."""

import json
import shutil
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from sqlalchemy import select

from babelith.application import worker as worker_module
from babelith.application.context import AppContext, open_context
from babelith.application.expansion import sync_transcript_issues
from babelith.application.importing import import_media
from babelith.application.issues import list_issues
from babelith.application.jobs import JobRequest, create_job, job_tasks
from babelith.application.worker import Worker
from babelith.asr.schema import ASRResult
from babelith.asr.transcript import TranscriptDoc
from babelith.domain.states import JobMode
from babelith.engines.registry import load_registry
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import (
    Artifact,
    Job,
    JobEvent,
    ReviewIssue,
    Task,
    TaskAttempt,
    TaskOutput,
)

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.ffmpeg


def make_ctx(tmp: Path, behavior: dict[str, Any] | None = None) -> AppContext:
    d = tmp / "profiles"
    d.mkdir(exist_ok=True)
    base = yaml.safe_load((REPO / "config" / "profiles" / "fake.yaml").read_text("utf-8"))
    base["params"]["chunking"]["target_ms"] = 180_000
    for name, model in (("fake", "fake"), ("fake_b", "fake-b")):
        prof = json.loads(json.dumps(base))
        prof["name"] = name
        prof["params"]["asr"] = {"model": model, "behavior": behavior or {}}
        (d / f"{name}.yaml").write_text(yaml.safe_dump(prof, allow_unicode=True), "utf-8")
    ctx = open_context(tmp / "ws 明 ação", profiles_dir=d)
    ex = ctx.settings.execution
    ex.engine_heartbeat_seconds, ex.engine_stall_timeout_seconds, ex.min_free_disk_mb = 0.5, 30, 0
    return ctx


def create(ctx: AppContext, media: Path, source: str = "en", profile: str = "fake") -> str:
    reg = load_registry(ctx.engines_path)
    with ctx.session() as s:
        items = import_media(s, media, recursive=False).items
        mid = items[0].media_id
        assert mid is not None
        req = JobRequest(mid, source, "pt-BR", JobMode.subtitles, profile, None)
        return create_job(s, req, ctx.profiles_dir, reg, ctx.settings)[0].id


def asr_tasks(ctx: AppContext, job_id: str) -> list[Task]:
    with ctx.session() as s:
        tasks = [t for t in job_tasks(s, job_id) if t.stage == "asr"]
    return sorted(tasks, key=lambda t: t.unit_key)


def first_attempt(ctx: AppContext, task_id: str) -> TaskAttempt:
    with ctx.session() as s:
        q = select(TaskAttempt).where(TaskAttempt.task_id == task_id)
        att = s.scalars(q.order_by(TaskAttempt.attempt_no)).first()
    assert att is not None
    return att


def chunk_result(ctx: AppContext, task_id: str) -> ASRResult:
    with ctx.session() as s:
        out = s.scalars(select(TaskOutput).where(TaskOutput.task_id == task_id)).one()
        art = s.get(Artifact, out.artifact_id)
        assert art is not None
        return ASRResult.model_validate_json(artifact_path(ctx.ws, art).read_text("utf-8"))


def started(ctx: AppContext, engine_id: str = "fake_asr") -> list[JobEvent]:
    """ASR runtime starts (M3 jobs also start the translation runtime)."""
    with ctx.session() as s:
        rows = s.scalars(select(JobEvent).where(JobEvent.event_type == "engine_started"))
        return [e for e in rows if json.loads(e.payload_json).get("engine_id") == engine_id]


def test_fake_job_runs_all_chunks_in_order(tmp_path: Path, audio_9min: Path) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_9min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    asr = asr_tasks(ctx, job_id)
    assert [t.unit_key for t in asr] == ["chunk:0000", "chunk:0001", "chunk:0002"]
    assert all(t.state == "succeeded" and t.attempt_count == 1 for t in asr)
    starts = [first_attempt(ctx, t.id).started_at for t in asr]
    assert starts == sorted(starts)
    assert len(started(ctx)) == 1
    r1 = chunk_result(ctx, asr[1].id)
    assert r1.window_ms == (178_000, 362_000)  # forced boundaries read 2 s of context
    assert all(s.start_ms >= 178_000 and s.end_ms <= 362_000 for s in r1.segments)


def test_silent_chunk_is_valid_empty(tmp_path: Path, audio_9min: Path) -> None:
    ctx = make_ctx(tmp_path, {"silent_ms": [[170_000, 370_000]]})
    job_id = create(ctx, audio_9min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    asr = asr_tasks(ctx, job_id)
    assert asr[1].state == "succeeded"
    r = chunk_result(ctx, asr[1].id)
    assert r.segments == [] and r.speech_ms == []


def test_out_of_window_segment_is_sanitized_not_failed(tmp_path: Path, audio_9min: Path) -> None:
    ctx = make_ctx(tmp_path, {"inject": [{"at_ms": 100_000, "kind": "out_of_window"}]})
    job_id = create(ctx, audio_9min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    t0 = asr_tasks(ctx, job_id)[0]
    assert t0.state == "succeeded"
    assert max(s.end_ms for s in chunk_result(ctx, t0.id).segments) <= 182_000
    with ctx.session() as s:
        att = s.scalars(select(TaskAttempt).where(TaskAttempt.task_id == t0.id)).one()
        assert json.loads(att.metrics_json)["sanitized"] == 1


def test_auto_locale_runs_detect_language_first(tmp_path: Path, audio_9min: Path) -> None:
    ctx = make_ctx(tmp_path, {"detect": [{"language": "zh", "probability": 0.9}] * 5})
    job_id = create(ctx, audio_9min, source="auto")
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    with ctx.session() as s:
        det = next(t for t in job_tasks(s, job_id) if t.stage == "detect_language")
    assert det.state == "succeeded"
    asr = asr_tasks(ctx, job_id)
    assert first_attempt(ctx, det.id).started_at <= first_attempt(ctx, asr[0].id).started_at
    assert chunk_result(ctx, asr[0].id).language_detected == "zh"
    assert len(started(ctx)) == 1  # detect + all chunks share one loaded runtime


def test_occupancy_deadline_does_not_reload_when_no_other_engine(
    tmp_path: Path, audio_9min: Path
) -> None:
    ctx = make_ctx(tmp_path)
    ctx.settings.execution.stage_max_occupancy_minutes = 1e-6
    job_id = create(ctx, audio_9min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert all(t.state == "succeeded" for t in asr_tasks(ctx, job_id))
    assert len(started(ctx)) == 1


def test_different_models_load_separately(tmp_path: Path, audio_9min: Path) -> None:
    ctx = make_ctx(tmp_path)
    a = create(ctx, audio_9min, profile="fake")
    copy = tmp_path / "cópia.mkv"
    shutil.copy(audio_9min, copy)
    b = create(ctx, copy, profile="fake_b")
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert all(t.state == "succeeded" for j in (a, b) for t in asr_tasks(ctx, j))
    assert len(started(ctx)) == 2


# ---------------------------------------------------------------- merge_transcript (Task 9)
def job_output(ctx: AppContext, job_id: str, role: str) -> Path:
    with ctx.session() as s:
        ids = [t.id for t in job_tasks(s, job_id)]
        out = s.scalars(
            select(TaskOutput).where(TaskOutput.task_id.in_(ids), TaskOutput.role == role)
        ).one()
        art = s.get(Artifact, out.artifact_id)
        assert art is not None
        return artifact_path(ctx.ws, art)


def job_state(ctx: AppContext, job_id: str) -> str:
    with ctx.session() as s:
        job = s.get(Job, job_id)
        assert job is not None
        return job.state


def issues(ctx: AppContext, job_id: str) -> list[ReviewIssue]:
    with ctx.session() as s:
        return list_issues(s, job_id)


def test_job_completes_with_transcript_and_srt(tmp_path: Path, audio_9min: Path) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_9min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert job_state(ctx, job_id) == "completed" and issues(ctx, job_id) == []
    doc = TranscriptDoc.model_validate_json(
        job_output(ctx, job_id, "transcript").read_text("utf-8")
    )
    assert doc.locale == "en" and len(doc.segments) == 270  # 540 s / 2 s, overlaps deduplicated
    assert [s.start_ms for s in doc.segments] == sorted(s.start_ms for s in doc.segments)
    srt = job_output(ctx, job_id, "srt_source").read_text("utf-8")
    assert srt.startswith("1\n00:00:00,000 --> 00:00:02,000\nfake 0\n")


def test_text_in_silence_excluded_from_srt_with_issue(tmp_path: Path, audio_9min: Path) -> None:
    beh = {"silent_ms": [[60_000, 90_000]], "inject": [{"at_ms": 70_000, "kind": "in_silence"}]}
    ctx = make_ctx(tmp_path, beh)
    job_id = create(ctx, audio_9min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert job_state(ctx, job_id) == "completed_with_warnings"
    (iss,) = issues(ctx, job_id)
    assert iss.code == "ASR_SUSPECT_HALLUCINATION" and iss.start_ms == 70_000
    assert iss.excerpt == "texto inventado no silêncio"
    srt = job_output(ctx, job_id, "srt_source").read_text("utf-8")
    assert "inventado" not in srt
    doc = TranscriptDoc.model_validate_json(
        job_output(ctx, job_id, "transcript").read_text("utf-8")
    )
    (seg,) = [s for s in doc.segments if s.start_ms == 70_000]
    assert seg.excluded and seg.text_raw == "texto inventado no silêncio"


def test_repeat_loop_flagged_with_issue_kept_in_text(tmp_path: Path, audio_9min: Path) -> None:
    ctx = make_ctx(tmp_path, {"inject": [{"at_ms": 10_000, "kind": "repeat"}]})
    job_id = create(ctx, audio_9min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    (iss,) = issues(ctx, job_id)
    assert iss.code == "ASR_SUSPECT_HALLUCINATION" and "REPEAT" in iss.message
    assert "isto é isto é" in job_output(ctx, job_id, "srt_source").read_text("utf-8")
    assert job_state(ctx, job_id) == "completed_with_warnings"


def test_srt_shifted_by_timeline_offset(tmp_path: Path, video_delayed_audio: Path) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, video_delayed_audio)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    srt = job_output(ctx, job_id, "srt_source").read_text("utf-8")
    first = srt.splitlines()[1]
    assert first.startswith("00:00:01,0") or first.startswith("00:00:00,9"), first


def test_merge_rerun_does_not_duplicate_issues(tmp_path: Path, audio_9min: Path) -> None:
    ctx = make_ctx(tmp_path, {"inject": [{"at_ms": 10_000, "kind": "repeat"}]})
    job_id = create(ctx, audio_9min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    with ctx.session() as s:
        merge = next(t for t in job_tasks(s, job_id) if t.stage == "merge_transcript")
        sync_transcript_issues(s, ctx.ws, merge)
        sync_transcript_issues(s, ctx.ws, merge)
    assert len(issues(ctx, job_id)) == 1


def test_auto_locale_mixed_detection_opens_language_issue(tmp_path: Path, audio_9min: Path) -> None:
    det = [{"language": lang, "probability": 0.8} for lang in ("zh", "en", "zh", "en", "ja")]
    ctx = make_ctx(tmp_path, {"detect": det})
    job_id = create(ctx, audio_9min, source="auto")
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert [i.code for i in issues(ctx, job_id)] == ["LANGUAGE_UNCERTAIN"]
    assert job_state(ctx, job_id) == "completed_with_warnings"


def test_second_job_cache_hit_still_gets_issues(tmp_path: Path, audio_9min: Path) -> None:
    ctx = make_ctx(tmp_path, {"inject": [{"at_ms": 10_000, "kind": "repeat"}]})
    a = create(ctx, audio_9min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    reg = load_registry(ctx.engines_path)
    with ctx.session() as s:
        job = s.get(Job, a)
        assert job is not None
        req = JobRequest(job.media_id, "en", "zh-CN", JobMode.subtitles, "fake", None)
        b = create_job(s, req, ctx.profiles_dir, reg, ctx.settings)[0].id
    summary = Worker(ctx, poll_s=0.1).run(until_idle=True)
    with ctx.session() as s:
        own = [t for t in job_tasks(s, b) if t.stage in ("translate", "build_subtitles")]
    # only the new target's translation and subtitles run; ASR → sentences are cache hits
    assert summary.tasks_succeeded == len(own) and summary.cache_hits > 0
    assert [i.code for i in issues(ctx, b)] == ["ASR_SUSPECT_HALLUCINATION"]
    assert job_state(ctx, b) == "completed_with_warnings"


# ---------------------------------------------------------------- final-review fixes
def test_cache_donor_missing_an_output_role_is_not_reused(tmp_path: Path, audio_9min: Path) -> None:
    """An M1-era extract_audio (no audio_meta output) must not be reused by an M2 job."""
    ctx = make_ctx(tmp_path)
    a = create(ctx, audio_9min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    with ctx.session() as s:
        ext = next(t for t in job_tasks(s, a) if t.stage == "extract_audio")
        meta = s.scalars(
            select(TaskOutput).where(TaskOutput.task_id == ext.id, TaskOutput.role == "audio_meta")
        ).one()
        s.delete(meta)
        job = s.get(Job, a)
        assert job is not None
        req = JobRequest(job.media_id, "en", "zh-CN", JobMode.subtitles, "fake", None)
        b = create_job(s, req, ctx.profiles_dir, load_registry(ctx.engines_path), ctx.settings)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert job_state(ctx, b[0].id) == "completed"


def test_poison_task_fails_without_crashing_the_worker(tmp_path: Path, audio_9min: Path) -> None:
    from babelith.application.planning import new_task
    from babelith.domain.states import TaskState

    ctx = make_ctx(tmp_path)
    legacy = create(ctx, audio_9min)
    with ctx.session() as s:
        job = s.get(Job, legacy)
        assert job is not None
        # an M1-shaped asr task (unit "full", no Chunk row): e.g. an old job retried after upgrade
        poison = new_task(job, "asr", "fake_asr", "full", 3, TaskState.ready)
        s.add(poison)
        poison_id = poison.id
    copy = tmp_path / "outra aula.mkv"
    shutil.copy(audio_9min, copy)
    other = create(ctx, copy)
    Worker(ctx, poll_s=0.1).run(until_idle=True)  # must not raise
    with ctx.session() as s:
        t = s.get(Task, poison_id)
        assert t is not None and t.state == "failed" and t.last_error_code == "INVALID_INPUT"
    assert job_state(ctx, other) == "completed"


def test_occupancy_yield_runs_the_other_batch_first(
    tmp_path: Path, audio_9min: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A worker-only clock that moves 1 s per reading: every occupancy deadline has passed
    # by the next check, whatever the OS timer resolution. A batch that yields before
    # running anything would ping-pong forever; the reading cap turns that into a failure.
    readings = 0

    def monotonic() -> float:
        nonlocal readings
        readings += 1
        assert readings < 10_000, "batches yielded to each other without progress"
        return float(readings)

    fake_time = SimpleNamespace(monotonic=monotonic, perf_counter=time.perf_counter)
    monkeypatch.setattr(worker_module, "time", fake_time)
    ctx = make_ctx(tmp_path, {"delay_ms": 300})
    ctx.settings.execution.stage_max_occupancy_minutes = 1 / 120  # 0.5 s
    a = create(ctx, audio_9min, profile="fake")
    copy = tmp_path / "cópia.mkv"
    shutil.copy(audio_9min, copy)
    b = create(ctx, copy, profile="fake_b")
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    with ctx.session() as s:
        b_extract = next(t for t in job_tasks(s, b) if t.stage == "extract_audio")
    last_a_chunk = asr_tasks(ctx, a)[-1]
    # job B is not starved behind every chunk of job A
    assert (
        first_attempt(ctx, b_extract.id).started_at < first_attempt(ctx, last_a_chunk.id).started_at
    )


def test_corrupt_transcript_error_has_no_lesson_text(tmp_path: Path, audio_9min: Path) -> None:
    from babelith.domain.errors import BabelithError

    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_9min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    path = job_output(ctx, job_id, "transcript")
    bad = {"schema_version": 1, "segments": [{"text_raw": "segredo da aula"}]}
    path.write_text(json.dumps(bad), encoding="utf-8")
    with ctx.session() as s:
        merge = next(t for t in job_tasks(s, job_id) if t.stage == "merge_transcript")
        with pytest.raises(BabelithError) as e:
            sync_transcript_issues(s, ctx.ws, merge)
    assert "segredo" not in e.value.message
