"""Translate stage in the worker (ADR 0005): batches, retries, issues, reuse, kill/resume."""

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psutil
import pytest
import yaml
from sqlalchemy import select

from babelith.application.context import AppContext
from babelith.application.importing import import_media
from babelith.application.issues import list_issues
from babelith.application.jobs import JobRequest, create_job, job_tasks
from babelith.application.worker import Worker
from babelith.cli.common import open_context
from babelith.domain.states import JobMode
from babelith.engines.registry import load_registry
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import Artifact, JobEvent, Task, TaskAttempt, TaskOutput
from babelith.translate.doc import TranslationDoc

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.ffmpeg


def make_ctx(tmp: Path, mt: dict[str, Any] | None = None, upt: int = 2) -> AppContext:
    d = tmp / "profiles"
    d.mkdir(exist_ok=True)
    prof = yaml.safe_load((REPO / "config" / "profiles" / "fake.yaml").read_text("utf-8"))
    prof["params"]["translate"]["units_per_task"] = upt
    prof["params"]["translate"]["behavior"] = mt or {}
    (d / "fake.yaml").write_text(yaml.safe_dump(prof, allow_unicode=True), "utf-8")
    ctx = open_context(tmp / "ws 明 ação", profiles_dir=d)
    ex = ctx.settings.execution
    ex.engine_heartbeat_seconds, ex.engine_stall_timeout_seconds, ex.min_free_disk_mb = 0.5, 30, 0
    return ctx


def create(ctx: AppContext, media: Path, source: str = "en", target: str = "pt-BR") -> str:
    reg = load_registry(ctx.engines_path)
    with ctx.session() as s:
        items = import_media(s, media, recursive=False).items
        mid = items[0].media_id
        assert mid is not None
        req = JobRequest(mid, source, target, JobMode.subtitles, "fake", None)
        return create_job(s, req, ctx.profiles_dir, reg, ctx.settings)[0].id


def tasks(ctx: AppContext, job_id: str, stage: str) -> list[Task]:
    with ctx.session() as s:
        return sorted((t for t in job_tasks(s, job_id) if t.stage == stage),
                      key=lambda t: t.unit_key)  # fmt: skip


def docs(ctx: AppContext, job_id: str) -> list[TranslationDoc]:
    out: list[TranslationDoc] = []
    with ctx.session() as s:
        for t in tasks(ctx, job_id, "translate"):
            o = s.scalars(select(TaskOutput).where(TaskOutput.task_id == t.id)).one()
            art = s.get(Artifact, o.artifact_id)
            assert art is not None and o.role == "translation_batch"
            out.append(
                TranslationDoc.model_validate_json(artifact_path(ctx.ws, art).read_text("utf-8"))
            )
    return out


def unit(ctx: AppContext, job_id: str, uid: str) -> Any:
    return next(u for d in docs(ctx, job_id) for u in d.units if u.id == uid)


def starts(ctx: AppContext, engine_id: str) -> int:
    with ctx.session() as s:
        rows = s.scalars(select(JobEvent).where(JobEvent.event_type == "engine_started"))
        return sum(json.loads(e.payload_json).get("engine_id") == engine_id for e in rows)


def codes(ctx: AppContext, job_id: str) -> list[tuple[str, str]]:
    with ctx.session() as s:
        return [(i.code, i.severity) for i in list_issues(s, job_id)
                if i.code.startswith("TRANSLATION")]  # fmt: skip


def test_all_units_translated_in_batches_one_load(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    tr = tasks(ctx, job_id, "translate")
    assert len(tr) >= 2 and {t.state for t in tr} == {"succeeded"}
    ds = docs(ctx, job_id)
    units = [u for d in ds for u in d.units]
    assert [d.batch_ordinal for d in ds] == list(range(len(ds)))
    assert all(len(d.units) <= 2 for d in ds) and len(units) >= 3
    assert all(u.status == "ok" and u.attempts == 1 for u in units)
    assert all((u.translated_text or "").startswith("tradução sen_") for u in units)
    assert ds[0].target_locale == "pt-BR" and ds[0].glossary_hash is not None
    assert starts(ctx, "fake_mt") == 1 and codes(ctx, job_id) == []


def test_empty_then_ok_is_retried_without_issue(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, {"empty_on": ["sen_00001"], "fail_attempts": 1})
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    u = unit(ctx, job_id, "sen_00001")
    assert u.status == "ok" and u.attempts == 2 and u.translated_text
    assert codes(ctx, job_id) == [] and starts(ctx, "fake_mt") == 1


def test_persistent_cjk_output_becomes_missing_blocker(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, {"cjk_on": ["sen_00002"]})
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    u = unit(ctx, job_id, "sen_00002")
    assert u.status == "missing" and u.translated_text is None and u.attempts == 3
    assert "WRONG_SCRIPT" in u.codes
    assert codes(ctx, job_id) == [("TRANSLATION_MISSING", "blocker")]
    assert {t.state for t in tasks(ctx, job_id, "translate")} == {"succeeded"}


def test_number_drop_is_warning_issue(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, {"drop_numbers_on": ["sen_00000"]})
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    u = unit(ctx, job_id, "sen_00000")
    assert u.status == "warning" and u.attempts == 1 and "NUMBER_MISSING" in u.codes
    assert codes(ctx, job_id) == [("TRANSLATION_CHECK", "warning")]


def test_change_target_reuses_asr_and_sentences(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    j1 = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    j2 = create(ctx, audio_1min, target="en")
    summary = Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert starts(ctx, "fake_asr") == 1  # no ASR runtime for the second job
    reused = [t for st in ("asr", "merge_transcript", "segment_sentences")
              for t in tasks(ctx, j2, st)]  # fmt: skip
    assert len(reused) >= 3
    with ctx.session() as s:
        for t in reused:
            assert t.state == "succeeded"
            atts = s.scalars(select(TaskAttempt).where(TaskAttempt.task_id == t.id)).all()
            assert atts and all(
                json.loads(a.metrics_json or "{}").get("cache_hit") for a in atts
            ), t.stage  # satisfied from cache, never run
    assert summary.cache_hits >= 4
    assert [d.target_locale for d in docs(ctx, j2)][0] == "en"
    assert docs(ctx, j2)[0].glossary_hash is None  # pt-BR glossary skipped for en
    assert len(docs(ctx, j1)) == len(docs(ctx, j2))


def test_kill_mid_translate_resumes_without_redoing_batches(
    tmp_path: Path, audio_1min: Path
) -> None:
    ctx = make_ctx(tmp_path, {"delay_ms": 2_000})
    job_id = create(ctx, audio_1min)
    code = (
        "import sys; from babelith.cli import app; "
        "sys.argv=['babelith','--workspace',sys.argv[1],'worker','run','--until-idle']; app()"
    )
    env_profiles = {"BABELITH_PROFILES_DIR": str(tmp_path / "profiles")}
    import os

    proc = subprocess.Popen([sys.executable, "-c", code, str(ctx.ws.root)],
                            env={**os.environ, **env_profiles})  # fmt: skip
    deadline = time.monotonic() + 90
    first: Task | None = None
    while time.monotonic() < deadline:
        tr = tasks(ctx, job_id, "translate")
        if tr and tr[0].state == "succeeded":
            first = tr[0]
            break
        time.sleep(0.2)
    assert first is not None, "o worker não concluiu o primeiro lote"
    for p in [psutil.Process(proc.pid), *psutil.Process(proc.pid).children(recursive=True)]:
        p.kill()
    proc.wait(10)
    with ctx.session() as s:
        from babelith.infrastructure.db.models import Job

        job = s.get(Job, job_id)
        assert job is not None
        snap = json.loads(job.profile_snapshot_json)
        snap["profile"]["params"]["translate"]["behavior"] = {}
        job.profile_snapshot_json = json.dumps(snap)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    tr = tasks(ctx, job_id, "translate")
    assert {t.state for t in tr} == {"succeeded"}
    with ctx.session() as s:
        atts = s.scalars(select(TaskAttempt).where(TaskAttempt.task_id == first.id)).all()
        assert [a.status for a in atts] == ["succeeded"]  # the first batch was not redone
    assert all(u.status == "ok" for d in docs(ctx, job_id) for u in d.units)


# ---------------------------------------------------------------- build_subtitles (Task 7)
def job_state(ctx: AppContext, job_id: str) -> str:
    with ctx.session() as s:
        from babelith.infrastructure.db.models import Job

        job = s.get(Job, job_id)
        assert job is not None
        return job.state


def outputs(ctx: AppContext, job_id: str) -> dict[str, str]:
    (subs,) = tasks(ctx, job_id, "build_subtitles")
    with ctx.session() as s:
        rows = s.scalars(select(TaskOutput).where(TaskOutput.task_id == subs.id)).all()
        out: dict[str, str] = {}
        for o in rows:
            art = s.get(Artifact, o.artifact_id)
            assert art is not None
            out[o.role] = artifact_path(ctx.ws, art).read_text("utf-8")
        return out


def srt_cues(text: str) -> list[tuple[int, int, str]]:
    def ms(t: str) -> int:
        h, m, rest = t.split(":")
        s, milli = rest.replace(".", ",").split(",")
        return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(milli)

    cues = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        if lines[0] == "WEBVTT":
            continue
        i = 1 if "-->" not in lines[0] else 0
        a, b = lines[i].split(" --> ")
        cues.append((ms(a), ms(b), "\n".join(lines[i + 1 :])))
    return cues


def sentences(ctx: AppContext, job_id: str) -> Any:
    from babelith.translate.units import SentencesDoc

    (t,) = tasks(ctx, job_id, "segment_sentences")
    with ctx.session() as s:
        o = s.scalars(select(TaskOutput).where(TaskOutput.task_id == t.id)).one()
        art = s.get(Artifact, o.artifact_id)
        assert art is not None
        return SentencesDoc.model_validate_json(artifact_path(ctx.ws, art).read_text("utf-8"))


def test_job_completes_with_source_and_target_subtitles(
    tmp_path: Path, audio_1min: Path, video_delayed_audio: Path
) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert job_state(ctx, job_id) == "completed"
    out = outputs(ctx, job_id)
    assert set(out) >= {"subs_source_srt", "subs_source_vtt", "subs_target_srt",
                        "subs_target_vtt", "subtitles_report"}  # fmt: skip
    src, tgt = srt_cues(out["subs_source_srt"]), srt_cues(out["subs_target_srt"])
    assert src and tgt and out["subs_target_vtt"].startswith("WEBVTT\n\n")
    assert [c[0] for c in src] == sorted(c[0] for c in src)
    assert all(a[1] <= b[0] for a, b in zip(tgt, tgt[1:], strict=False))
    assert "fake 0" in src[0][2] and all("tradução sen_" in c[2] for c in tgt)
    assert srt_cues(out["subs_target_vtt"]) == tgt
    report = json.loads(out["subtitles_report"])
    assert report["units_total"] == len(sentences(ctx, job_id).units)
    assert report["units_missing"] == []
    with ctx.session() as s:
        from babelith.application.jobs import job_status

        st = job_status(s, job_id, ctx.ws)
        assert {"subs_source_srt", "subs_target_srt", "subs_source_vtt", "subs_target_vtt"} <= set(
            st["outputs"]
        )
    delayed = create(ctx, video_delayed_audio)  # audio starts 1 s into the media
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    (first, *_) = srt_cues(outputs(ctx, delayed)["subs_source_srt"])
    assert first[0] >= 1_000


def test_missing_unit_absent_from_target_srt_and_job_needs_review(
    tmp_path: Path, audio_1min: Path
) -> None:
    ctx = make_ctx(tmp_path, {"cjk_on": ["sen_00002"]})
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert job_state(ctx, job_id) == "needs_review"
    out = outputs(ctx, job_id)
    tgt = out["subs_target_srt"]
    assert "sen_aaaac" not in tgt and "sen_aaaab" in tgt and "这是" not in tgt
    n_units = len(sentences(ctx, job_id).units)
    assert json.loads(out["subtitles_report"])["units_missing"] == ["sen_00002"]
    assert "fake 11" in out["subs_source_srt"] and n_units >= 3


def test_readability_issue_is_info_and_job_completed(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    prof_path = tmp_path / "profiles" / "fake.yaml"
    prof = yaml.safe_load(prof_path.read_text("utf-8"))
    prof["params"]["subtitles"]["max_cps"] = 1
    prof_path.write_text(yaml.safe_dump(prof, allow_unicode=True), "utf-8")
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert job_state(ctx, job_id) == "completed"
    with ctx.session() as s:
        iss = [i for i in list_issues(s, job_id) if i.code == "SUBTITLE_READABILITY"]
        assert len(iss) == 1 and iss[0].severity == "info"
        assert "acima de 1" in iss[0].message and iss[0].excerpt is None


def test_target_srt_cues_within_unit_windows(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    units = sentences(ctx, job_id).units
    tgt = srt_cues(outputs(ctx, job_id)["subs_target_srt"])
    for c in tgt:
        k = max(i for i, u in enumerate(units) if u.start_ms <= c[0])
        limit = units[k + 1].start_ms if k + 1 < len(units) else units[k].end_ms + 1_000
        assert units[k].start_ms <= c[0] < c[1] <= limit


def test_m3_gate_snapshot_of_a_real_fake_job(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.application.exports import export_job
    from babelith.bench.m3_gate import collect_snapshot, evaluate_m3_gate

    ctx = make_ctx(tmp_path, {"drop_numbers_on": ["sen_00001"], "cjk_on": ["sen_00003"]})
    j1 = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    j2 = create(ctx, audio_1min, target="zh-CN")
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    with ctx.session() as s:
        paths = export_job(s, ctx.ws, j1, "all")
        snap = collect_snapshot(s, ctx.ws, j1, second_job_id=j2, export_paths=paths)
    checks = evaluate_m3_gate(snap)
    assert all(checks.values()), checks
    assert sum(1 for t in snap["translations"] if t["translated_text"] is None) == 1


@pytest.mark.parametrize(
    ("stage", "const"),
    [("segment_sentences", "SENTENCES_ALGO_VERSION"), ("translate", "TRANSLATE_ALGO_VERSION"),
     ("build_subtitles", "CUES_ALGO_VERSION")],
)  # fmt: skip
def test_algorithm_version_invalidates_cache(
    tmp_path: Path, audio_1min: Path, monkeypatch: pytest.MonkeyPatch, stage: str, const: str
) -> None:
    import babelith.application.stages as stages

    ctx = make_ctx(tmp_path)
    create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    monkeypatch.setattr(stages, const, getattr(stages, const) + 1)
    j2 = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    with ctx.session() as s:
        for t in tasks(ctx, j2, stage):
            atts = s.scalars(select(TaskAttempt).where(TaskAttempt.task_id == t.id)).all()
            assert not any(json.loads(a.metrics_json or "{}").get("cache_hit") for a in atts)
