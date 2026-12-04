import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import psutil
import pytest
import yaml
from sqlalchemy import select

from babelith.application.importing import import_media
from babelith.application.jobs import JobRequest, cancel_job, create_job, job_tasks
from babelith.application.worker import Worker
from babelith.asr.schema import ASRResult
from babelith.cli.common import AppContext, open_context
from babelith.domain.states import JobMode
from babelith.engines.registry import load_registry
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import Artifact, Job, JobEvent, TaskAttempt, TaskOutput

REPO = Path(__file__).resolve().parents[2]


def _profiles(tmp: Path, behavior: dict[str, Any]) -> Path:
    d = tmp / "profiles"
    d.mkdir(exist_ok=True)
    shutil.copy(REPO / "config" / "profiles" / "fake.yaml", d / "fake.yaml")
    prof = yaml.safe_load((d / "fake.yaml").read_text("utf-8"))
    prof["params"]["asr"] = {"model": "fake", "behavior": behavior}
    (d / "fake.yaml").write_text(yaml.safe_dump(prof), encoding="utf-8")
    return d


def make_ctx(tmp: Path, behavior: dict[str, Any] | None = None) -> AppContext:
    ctx = open_context(tmp / "ws 明 ação", profiles_dir=_profiles(tmp, behavior or {}))
    ctx.settings.execution.engine_heartbeat_seconds = 0.5
    ctx.settings.execution.engine_stall_timeout_seconds = 30
    ctx.settings.execution.min_free_disk_mb = 0
    return ctx


def import_and_create(ctx: AppContext, media_file: Path, n_jobs: int = 1) -> list[str]:
    reg = load_registry(ctx.engines_path)
    ids: list[str] = []
    with ctx.session() as s:
        media_id = import_media(s, media_file, recursive=False).items[0].media_id
        assert media_id is not None
        for i in range(n_jobs):
            req = JobRequest(media_id, "en", ["pt-BR", "en", "zh-CN"][i], JobMode.subtitles,
                             "fake", None)  # fmt: skip
            ids.append(create_job(s, req, ctx.profiles_dir, reg, ctx.settings)[0].id)
    return ids


def job_state(ctx: AppContext, job_id: str) -> str:
    with ctx.session() as s:
        job = s.get(Job, job_id)
        assert job is not None
        return job.state


def output_path(ctx: AppContext, job_id: str, role: str) -> Path:
    with ctx.session() as s:
        tasks = job_tasks(s, job_id)
        out = s.scalars(
            select(TaskOutput).where(
                TaskOutput.task_id.in_([t.id for t in tasks]), TaskOutput.role == role
            )
        ).one()
        art = s.get(Artifact, out.artifact_id)
        assert art is not None
        return artifact_path(ctx.ws, art)


def events(ctx: AppContext, event_type: str) -> list[JobEvent]:
    with ctx.session() as s:
        return list(s.scalars(select(JobEvent).where(JobEvent.event_type == event_type)))


@pytest.mark.ffmpeg
def test_worker_runs_unicode_job_to_completion(tmp_path: Path, video_with_audio: Path) -> None:
    ctx = make_ctx(tmp_path)
    (job_id,) = import_and_create(ctx, video_with_audio)
    s = Worker(ctx).run(until_idle=True)
    # extract_audio, plan_chunks, asr chunk:0000, merge_transcript
    assert s.tasks_succeeded == 7 and s.tasks_failed == 0  # 4 até a transcrição + 3 do M3
    assert job_state(ctx, job_id) == "completed"
    asr = ASRResult.model_validate_json(output_path(ctx, job_id, "asr_chunk").read_text("utf-8"))
    assert asr.audio_duration_ms == pytest.approx(3000, abs=100)
    assert output_path(ctx, job_id, "srt_source").read_text("utf-8").startswith("1\n")
    assert output_path(ctx, job_id, "audio_16k").suffix == ".wav"
    assert list(ctx.ws.tmp_dir.rglob("*")) == [] or all(
        p.is_dir() for p in ctx.ws.tmp_dir.rglob("*")
    )


@pytest.mark.ffmpeg
def test_runtime_loaded_once_for_many_tasks(tmp_path: Path, video_with_audio: Path) -> None:
    ctx = make_ctx(tmp_path)
    ids = import_and_create(ctx, video_with_audio, n_jobs=3)
    s = Worker(ctx).run(until_idle=True)
    assert all(job_state(ctx, j) == "completed" for j in ids)
    asr = [e for e in events(ctx, "engine_started")
           if json.loads(e.payload_json)["engine_id"] == "fake_asr"]  # fmt: skip
    assert len(asr) == 1
    # 3 jobs idênticos até as sentenças: o 1º roda as 7 tasks; os outros 2 reaproveitam 5
    # (cache hit) e só traduzem e montam as legendas do próprio idioma de destino
    assert s.cache_hits == 10 and s.tasks_succeeded == 7 + 2 + 2


@pytest.mark.ffmpeg
def test_source_changed_after_import_fails_with_invalid_input(
    tmp_path: Path, video_with_audio: Path
) -> None:
    src = tmp_path / "cópia 明.mp4"
    shutil.copy(video_with_audio, src)
    ctx = make_ctx(tmp_path)
    (job_id,) = import_and_create(ctx, src)
    src.write_bytes(src.read_bytes() + b"\x00")  # o arquivo mudou depois da importação
    Worker(ctx).run(until_idle=True)
    assert job_state(ctx, job_id) == "failed"
    with ctx.session() as s:
        t = {x.stage: x for x in job_tasks(s, job_id)}
        assert t["extract_audio"].last_error_code == "INVALID_INPUT"
        assert "reimporte" in (t["extract_audio"].last_error or "")
        assert t["plan_chunks"].state == "blocked" and "asr" not in t


@pytest.mark.ffmpeg
def test_cancel_while_engine_running(tmp_path: Path, video_with_audio: Path) -> None:
    ctx = make_ctx(tmp_path, {"delay_ms": 20_000})
    (job_id,) = import_and_create(ctx, video_with_audio)

    def cancel_when_asr_starts() -> None:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            with ctx.session() as s:
                started = s.scalars(
                    select(JobEvent).where(JobEvent.event_type == "engine_started")
                ).first()
                if started is not None:
                    cancel_job(s, job_id)
                    return
            time.sleep(0.1)

    th = threading.Thread(target=cancel_when_asr_starts)
    th.start()
    t0 = time.monotonic()
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    th.join()
    assert time.monotonic() - t0 < 15  # não esperou os 20 s do fake
    assert job_state(ctx, job_id) == "cancelled"
    with ctx.session() as s:
        asr = next(t for t in job_tasks(s, job_id) if t.stage == "asr")
        assert asr.state == "cancelled"
        assert s.scalars(select(TaskOutput).where(TaskOutput.task_id == asr.id)).first() is None
    assert json.loads(ctx.ws.runtimes_registry.read_text("utf-8")) == []
    assert not any(p.is_file() for p in ctx.ws.tmp_dir.rglob("*"))


@pytest.mark.ffmpeg
def test_kill_worker_mid_asr_then_resume(tmp_path: Path, video_with_audio: Path) -> None:
    ctx = make_ctx(tmp_path, {"delay_ms": 60_000})
    (job_id,) = import_and_create(ctx, video_with_audio)
    code = (
        "import sys; from babelith.cli import app; "
        "sys.argv=['babelith','--workspace',sys.argv[1],'worker','run','--until-idle']; app()"
    )
    proc = subprocess.Popen([sys.executable, "-c", code, str(ctx.ws.root)])
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and not events(ctx, "engine_started"):
        time.sleep(0.2)
    assert events(ctx, "engine_started"), "o worker não chegou ao ASR"
    engine_pids = [e["pid"] for e in json.loads(ctx.ws.runtimes_registry.read_text("utf-8"))]
    for p in [psutil.Process(proc.pid), *psutil.Process(proc.pid).children(recursive=True)]:
        p.kill()  # sem nenhuma limpeza
    proc.wait(10)
    # perfil sem atraso para a retomada (o snapshot do job manda; troca no banco simula ajuste)
    with ctx.session() as s:
        job = s.get(Job, job_id)
        assert job is not None
        snap = json.loads(job.profile_snapshot_json)
        snap["profile"]["params"]["asr"]["behavior"] = {}
        job.profile_snapshot_json = json.dumps(snap)
    summary = Worker(ctx).run(until_idle=True)
    assert job_state(ctx, job_id) == "completed"
    assert summary.recovery.interrupted_tasks == 1
    for pid in engine_pids:
        assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    with ctx.session() as s:
        t = {x.stage: x for x in job_tasks(s, job_id)}
        n_extract = s.scalars(
            select(TaskAttempt).where(TaskAttempt.task_id == t["extract_audio"].id)
        ).all()
        assert len(n_extract) == 1  # extração não reexecutada
        statuses = [
            a.status
            for a in s.scalars(select(TaskAttempt).where(TaskAttempt.task_id == t["asr"].id))
        ]
        assert sorted(statuses) == ["interrupted", "succeeded"]


@pytest.mark.ffmpeg
def test_cancel_during_model_load_is_honoured(tmp_path: Path, video_with_audio: Path) -> None:
    ctx = make_ctx(tmp_path, {"load_delay_ms": 2000, "delay_ms": 30_000})
    (job_id,) = import_and_create(ctx, video_with_audio)

    def cancel_when_asr_task_starts() -> None:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            with ctx.session() as s:
                asr = next((t for t in job_tasks(s, job_id) if t.stage == "asr"), None)
                if asr is not None and asr.state == "running":
                    cancel_job(s, job_id)  # engine ainda carregando
                    return
            time.sleep(0.05)

    th = threading.Thread(target=cancel_when_asr_task_starts)
    th.start()
    t0 = time.monotonic()
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    th.join()
    assert time.monotonic() - t0 < 15  # não esperou os 30 s do request
    assert job_state(ctx, job_id) == "cancelled"


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_oom_discards_runtime(tmp_path: Path, video_with_audio: Path) -> None:
    # o fake dá OOM no 1º pedido de cada processo. Job A pega o OOM; se o runtime NÃO fosse
    # descartado, o job B (mesmo lote) rodaria no mesmo processo como 2º pedido e passaria.
    ctx = make_ctx(tmp_path, {"fail_code_on": {"OOM": 1}})
    job_a, job_b = import_and_create(ctx, video_with_audio, n_jobs=2)
    Worker(ctx, poll_s=0.2).run(until_idle=True)
    with ctx.session() as s:
        asr_b = next(t for t in job_tasks(s, job_b) if t.stage == "asr")
        first = s.scalars(
            select(TaskAttempt).where(TaskAttempt.task_id == asr_b.id, TaskAttempt.attempt_no == 1)
        ).one()
        assert first.error_code == "OOM"  # rodou num processo novo (spec §8.2)
    assert job_state(ctx, job_a) == "failed"


@pytest.mark.ffmpeg
def test_worker_waits_out_a_locked_database(tmp_path: Path, video_with_audio: Path) -> None:
    import sqlite3

    ctx = make_ctx(tmp_path)
    (job_id,) = import_and_create(ctx, video_with_audio)
    released = threading.Event()

    def hold_write_lock() -> None:  # ex.: um `babelith import` longo em outra janela
        con = sqlite3.connect(ctx.ws.db_path, isolation_level=None)
        con.execute("BEGIN IMMEDIATE")
        time.sleep(6.5)  # > busy_timeout (5 s)
        con.execute("COMMIT")
        con.close()
        released.set()

    th = threading.Thread(target=hold_write_lock)
    th.start()
    time.sleep(0.2)
    Worker(ctx, poll_s=0.2).run(until_idle=True)  # não pode morrer com "database is locked"
    th.join()
    assert released.is_set() and job_state(ctx, job_id) == "completed"


@pytest.mark.ffmpeg
def test_low_disk_fails_one_task_and_suspends_queue(tmp_path: Path, video_with_audio: Path) -> None:
    ctx = make_ctx(tmp_path)
    ids = import_and_create(ctx, video_with_audio, n_jobs=3)
    ctx.settings.execution.min_free_disk_mb = 10**9
    s = Worker(ctx, poll_s=0.1).run(until_idle=True)
    states = sorted(job_state(ctx, j) for j in ids)
    assert states == ["failed", "queued", "queued"]  # só uma falha acionável; o resto espera
    assert s.suspended_disk_full is True


@pytest.mark.ffmpeg
def test_extract_audio_records_audio_meta(tmp_path: Path, video_delayed_audio: Path) -> None:
    import json

    ctx = make_ctx(tmp_path)
    (job_id,) = import_and_create(ctx, video_delayed_audio)
    Worker(ctx).run(until_idle=True)
    meta = json.loads(output_path(ctx, job_id, "audio_meta").read_text("utf-8"))
    assert meta["schema_version"] == 1 and meta["sample_rate"] == 16000 and meta["channels"] == 1
    assert meta["duration_ms"] == pytest.approx(2000, abs=20)
    assert meta["timeline_offset_ms"] == pytest.approx(1000, abs=50)
    assert meta["stream_index"] == 1


def test_ready_sees_tasks_unblocked_in_the_same_call(tmp_path: Path, audio_1min: Path) -> None:
    """A task whose dependencies just succeeded is ready in the same ``_ready`` call even when
    the clock ticks between reads (the batch loop must not drop and reload its runtime)."""
    from datetime import timedelta

    from babelith.domain.ids import utcnow
    from babelith.domain.states import TaskState

    ctx = make_ctx(tmp_path)
    (job_id,) = import_and_create(ctx, audio_1min)
    t0 = utcnow()
    ticks = iter(range(1, 1000))

    def clock() -> Any:
        return t0 + timedelta(milliseconds=next(ticks))  # 1 ms later on every read

    w = Worker(ctx, poll_s=0.1, now=clock)
    with ctx.session() as s:
        first = next(t for t in job_tasks(s, job_id) if t.stage == "extract_audio")
        nxt = next(t for t in job_tasks(s, job_id) if t.stage == "plan_chunks")
        first.state = TaskState.succeeded
        assert nxt.state == TaskState.pending
    ready = {t.id for t, _ in w._ready()}  # pyright: ignore[reportPrivateUsage]
    assert nxt.id in ready


def _fill(path: Path, mb: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * int(mb * 1024 * 1024))


def test_workspace_usage_counts_only_quota_dirs(tmp_path: Path) -> None:
    from babelith.infrastructure.workspace import Workspace, workspace_usage_bytes

    ws = Workspace.open(tmp_path / "ws 明")
    base = workspace_usage_bytes(ws)
    for d in ("artifacts", "cache", "tmp", "jobs"):
        (ws.root / d / "x" / "f.bin").parent.mkdir(parents=True, exist_ok=True)
        (ws.root / d / "x" / "f.bin").write_bytes(b"1" * 1000)
    for d in ("exports", "voices", "models", "logs"):
        (ws.root / d / "f.bin").parent.mkdir(parents=True, exist_ok=True)
        (ws.root / d / "f.bin").write_bytes(b"1" * 5000)
    assert workspace_usage_bytes(ws) - base == 4000


def test_quota_exceeded_suspends_without_failing_jobs(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    ids = import_and_create(ctx, audio_1min, n_jobs=2)
    ctx.settings.execution.workspace_quota_mb = 1
    _fill(ctx.ws.cache_dir / "big.bin", 2)
    s = Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert s.suspended_reason == "quota" and s.suspended_disk_full is False
    assert [job_state(ctx, j) for j in ids] == ["queued", "queued"]
    with ctx.session() as sess:
        assert sess.scalars(select(TaskAttempt)).first() is None


def test_quota_high_water_warns_and_runs(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.infrastructure.workspace import workspace_usage_bytes

    ctx = make_ctx(tmp_path)
    (job_id,) = import_and_create(ctx, audio_1min)
    used_mb = workspace_usage_bytes(ctx.ws) / 1024 / 1024
    ctx.settings.execution.workspace_quota_mb = int(used_mb + 200)
    _fill(ctx.ws.cache_dir / "big.bin", 185)  # above 90 %, below 100 %, with room to run
    s = Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert s.suspended_reason is None and job_state(ctx, job_id) == "completed"
    assert len(events(ctx, "quota_high")) >= 1


def test_raising_the_quota_resumes(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    (job_id,) = import_and_create(ctx, audio_1min)
    ctx.settings.execution.workspace_quota_mb = 1
    _fill(ctx.ws.cache_dir / "big.bin", 2)
    assert Worker(ctx, poll_s=0.1).run(until_idle=True).suspended_reason == "quota"
    ctx.settings.execution.workspace_quota_mb = 10_000
    s = Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert s.suspended_reason is None and job_state(ctx, job_id) == "completed"


def test_changed_source_is_refused_even_on_a_cache_hit(tmp_path: Path, audio_1min: Path) -> None:
    """Spec §8.3: never reuse cache when the original changed (the extract_audio cache hit
    used to skip the source check)."""
    from babelith.domain.states import JobMode

    ctx = make_ctx(tmp_path)
    media_copy = tmp_path / "aula cópia.mkv"
    shutil.copy(audio_1min, media_copy)
    (first,) = import_and_create(ctx, media_copy)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert job_state(ctx, first) == "completed"
    with media_copy.open("ab") as f:
        f.write(b"\0")
    reg = load_registry(ctx.engines_path)
    with ctx.session() as s:
        media_id = s.get(Job, first).media_id  # type: ignore[union-attr]
        req = JobRequest(media_id, "en", "en", JobMode.subtitles, "fake", None)
        second = create_job(s, req, ctx.profiles_dir, reg, ctx.settings)[0].id
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert job_state(ctx, second) == "failed"
    with ctx.session() as s:
        assert "mudou" in (s.get(Job, second).last_error or "")  # type: ignore[union-attr]
