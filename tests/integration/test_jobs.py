import json
from pathlib import Path
from typing import Any

import pytest
from fixtures.db import make_media
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from babelith.application.jobs import (
    JobConflict,
    JobRequest,
    cancel_job,
    create_job,
    job_status,
    job_tasks,
    pause_job,
    resume_job,
    retry_job,
)
from babelith.config.settings import Settings
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.states import JobMode
from babelith.engines.contracts import EngineDescriptor
from babelith.engines.registry import load_registry
from babelith.infrastructure.db.models import Job, JobEvent, Task, TaskDependency

REPO = Path(__file__).resolve().parents[2]
PROFILES = REPO / "config" / "profiles"


@pytest.fixture
def registry() -> dict[str, EngineDescriptor]:
    return load_registry(REPO / "config" / "engines.yaml")


def _req(
    media_id: str, key: str | None = None, target: str = "pt-br", profile: str = "fake"
) -> JobRequest:
    return JobRequest(media_id, "auto", target, JobMode.subtitles, profile, key)


def _create(s: Session, reg: dict[str, EngineDescriptor], req: JobRequest) -> tuple[Job, bool]:
    return create_job(s, req, PROFILES, reg, Settings())


def test_create_job_plans_dag(db_session: Session, registry: dict[str, EngineDescriptor]) -> None:
    m = make_media(db_session)
    job, created = _create(db_session, registry, _req(m.id))
    assert created and job.target_locale == "pt-BR" and job.source_locale == "auto"
    assert job.state == "queued" and job.desired_state == "active" and job.progress_total == 6
    tasks = job_tasks(db_session, job.id)
    assert [t.stage for t in tasks] == [
        "extract_audio", "plan_chunks", "detect_language", "merge_transcript",
        "segment_sentences", "build_subtitles",
    ]  # fmt: skip
    st = {t.stage: t for t in tasks}
    assert st["extract_audio"].state == "ready" and st["extract_audio"].engine_id == "ffmpeg"
    assert st["plan_chunks"].engine_id == "builtin_cpu" and st["plan_chunks"].state == "pending"
    assert st["detect_language"].engine_id == "fake_asr"
    assert all(t.max_attempts == 3 and t.unit_key == "full" for t in tasks)
    deps = {(d.task_id, d.depends_on_task_id) for d in db_session.scalars(select(TaskDependency))}
    assert (st["plan_chunks"].id, st["extract_audio"].id) in deps
    assert (st["merge_transcript"].id, st["detect_language"].id) in deps
    assert "fake_asr" in job.profile_snapshot_json and len(job.config_hash) == 64
    ev = db_session.scalars(select(JobEvent).where(JobEvent.job_id == job.id)).all()
    assert [e.event_type for e in ev] == ["job_created"]


def test_idempotency_same_payload_returns_same_job(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    j1, c1 = _create(db_session, registry, _req(m.id, "k1"))
    j2, c2 = _create(db_session, registry, _req(m.id, "k1", target="PT_BR"))  # mesma semântica
    assert c1 and not c2 and j1.id == j2.id


def test_idempotency_conflict_creates_nothing(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    _create(db_session, registry, _req(m.id, "k1"))
    with pytest.raises(JobConflict) as e:
        _create(db_session, registry, _req(m.id, "k1", target="en"))
    assert e.value.details["exit"] == 5
    assert db_session.scalar(select(func.count()).select_from(Job)) == 1
    assert db_session.scalar(select(func.count()).select_from(Task)) == 6


def test_unregistered_engine_is_dependency_error(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    with pytest.raises(BabelithError) as e:
        _create(db_session, registry, _req(m.id, profile="balanced"))
    assert e.value.code is ErrorCode.MODEL_NOT_INSTALLED
    assert db_session.scalar(select(func.count()).select_from(Job)) == 0


def test_invalid_inputs(db_session: Session, registry: dict[str, EngineDescriptor]) -> None:
    m = make_media(db_session)
    for req in (_req("med_nope"), _req(m.id, target="auto"), _req(m.id, profile="nope")):
        with pytest.raises(BabelithError) as e:
            _create(db_session, registry, req)
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_pause_resume_cancel_retry(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    job, _ = _create(db_session, registry, _req(m.id))
    pause_job(db_session, job.id)
    assert (job.state, job.desired_state) == ("paused", "paused")
    resume_job(db_session, job.id)
    assert (job.state, job.desired_state) == ("queued", "active")
    cancel_job(db_session, job.id)  # nenhuma task running → cancela direto
    assert job.state == "cancelled" and {t.state for t in job_tasks(db_session, job.id)} == {
        "cancelled"
    }
    with pytest.raises(JobConflict):
        pause_job(db_session, job.id)
    resume_job(db_session, job.id)
    st = {t.stage: t.state for t in job_tasks(db_session, job.id)}
    assert job.state == "queued" and set(st.values()) == {"pending"} and len(st) == 6
    with pytest.raises(JobConflict):
        retry_job(db_session, job.id)  # só job failed
    job.state = "failed"
    tasks = job_tasks(db_session, job.id)
    tasks[0].state, tasks[0].attempt_count = "failed", 3
    tasks[1].state = "blocked"
    db_session.flush()
    retry_job(db_session, job.id)
    assert job.state == "queued" and tasks[0].state == "ready" and tasks[0].attempt_count == 0
    assert tasks[1].state == "pending"


def test_cancel_with_running_task_goes_cancelling(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    job, _ = _create(db_session, registry, _req(m.id))
    job.state = "running"
    job_tasks(db_session, job.id)[0].state = "running"
    db_session.flush()
    cancel_job(db_session, job.id)
    assert (job.state, job.desired_state) == ("cancelling", "cancelled")
    assert job_tasks(db_session, job.id)[0].state == "running"  # o worker encerra


def test_status_has_no_text(db_session: Session, registry: dict[str, EngineDescriptor]) -> None:
    m = make_media(db_session)
    job, _ = _create(db_session, registry, _req(m.id))
    st = job_status(db_session, job.id)
    assert st["state"] == "queued" and st["progress"] == {"done": 0, "total": 6}
    assert [s["stage"] for s in st["tasks"]] == [
        "extract_audio", "plan_chunks", "detect_language", "merge_transcript",
        "segment_sentences", "build_subtitles",
    ]  # fmt: skip
    with pytest.raises(BabelithError):
        job_status(db_session, "job_nope")


def _weights(root: Path, name: str = "large-v3", hy: str | None = "hy-mt2-7b") -> Path:
    (root / name).mkdir(parents=True)
    (root / name / "model.bin").write_bytes(b"x")
    if hy is not None:
        (root / hy).mkdir(parents=True)
        (root / hy / "config.json").write_text("{}")
    return root


def test_create_job_balanced_with_weights_creates_job(
    db_session: Session, registry: dict[str, EngineDescriptor], tmp_path: Path
) -> None:
    m = make_media(db_session)
    req = _req(m.id, profile="balanced")
    job, created = create_job(
        db_session, req, PROFILES, registry, Settings(), models_root=_weights(tmp_path)
    )
    assert created and "edaa852ec7e145841d8ffdb056a99866b5f0a478" in job.profile_snapshot_json


def test_create_job_balanced_with_other_model_only_is_not_installed(
    db_session: Session, registry: dict[str, EngineDescriptor], tmp_path: Path
) -> None:
    m = make_media(db_session)
    with pytest.raises(BabelithError) as e:
        create_job(db_session, _req(m.id, profile="balanced"), PROFILES, registry, Settings(),
                   models_root=_weights(tmp_path, "large-v3-turbo"))  # fmt: skip
    assert e.value.code is ErrorCode.MODEL_NOT_INSTALLED


def test_create_job_plans_m3_pipeline(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    job, _ = create_job(
        db_session,
        JobRequest(m.id, "zh-CN", "pt-BR", JobMode.subtitles, "fake", None),
        PROFILES, registry, Settings(),
    )  # fmt: skip
    st = {t.stage: t.state for t in job_tasks(db_session, job.id)}
    assert st == {"extract_audio": "ready", "plan_chunks": "pending", "merge_transcript": "pending",
                  "segment_sentences": "pending", "build_subtitles": "pending"}  # fmt: skip


def _zh(
    m_id: str,
    profile: str = "fake",
    glossary: str | None = None,
    source: str = "zh-CN",
    target: str = "pt-BR",
) -> JobRequest:
    return JobRequest(m_id, source, target, JobMode.subtitles, profile, None, glossary)


def _snap(job: Job) -> dict[str, Any]:
    return json.loads(job.profile_snapshot_json)


def test_unsupported_source_language_rejected(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    for req in (_zh(m.id, source="ja"), _zh(m.id, target="fr")):
        with pytest.raises(BabelithError) as e:
            _create(db_session, registry, req)
        assert e.value.code is ErrorCode.UNSUPPORTED_LANGUAGE
    assert db_session.scalar(select(func.count()).select_from(Job)) == 0


def test_glossary_from_profile_in_snapshot(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    job, _ = _create(db_session, registry, _zh(m.id))
    g = _snap(job)["glossary"]
    assert g["id"] == "digital-painting-en-zh-ptbr" and g["version"] >= 1
    assert len(g["content_hash"]) == 64 and g["locale"] == "pt-BR"
    assert any(e["source"] == "线稿" for e in g["entries"])


def test_glossary_override_and_none(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    job, _ = _create(db_session, registry, _zh(m.id, glossary="none"))
    assert _snap(job)["glossary"] is None
    job2, _ = _create(db_session, registry, _zh(m.id, glossary="digital-painting-en-zh-ptbr"))
    assert _snap(job2)["glossary"]["id"] == "digital-painting-en-zh-ptbr"
    assert job.request_hash != job2.request_hash
    with pytest.raises(BabelithError) as e:
        _create(db_session, registry, _zh(m.id, glossary="nope"))
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_glossary_locale_mismatch_rejected(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    gid = "digital-painting-en-zh-ptbr"  # a pt-BR glossary
    with pytest.raises(BabelithError) as e:
        _create(db_session, registry, _zh(m.id, target="en", glossary=gid))
    assert e.value.code is ErrorCode.INVALID_INPUT and "pt-BR" in e.value.message
    job, _ = _create(db_session, registry, _zh(m.id, target="en"))  # profile default: skipped
    assert job.target_locale == "en" and _snap(job)["glossary"] is None


def test_balanced_requires_hy_mt2_weights(
    db_session: Session, registry: dict[str, EngineDescriptor], tmp_path: Path
) -> None:
    m = make_media(db_session)
    with pytest.raises(BabelithError) as e:
        create_job(db_session, _req(m.id, profile="balanced"), PROFILES, registry, Settings(),
                   models_root=_weights(tmp_path, hy=None))  # fmt: skip
    assert e.value.code is ErrorCode.MODEL_NOT_INSTALLED


def _dub_req(media_id: str, mode: JobMode = JobMode.full, **kw: Any) -> JobRequest:
    return JobRequest(media_id, "en", "pt-BR", mode, "fake", None, **kw)


def test_dub_job_plans_fit_and_mix(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    job, _ = _create(db_session, registry, _dub_req(m.id))
    stages = [t.stage for t in job_tasks(db_session, job.id)]
    assert stages == [
        "extract_audio", "plan_chunks", "merge_transcript", "segment_sentences",
        "build_subtitles", "plan_utterances", "fit", "mix",
    ]  # fmt: skip
    assert "adapt" not in stages and "tts" not in stages  # expanded later
    snap = json.loads(job.profile_snapshot_json)
    assert snap["engines"]["adapt"]["engine_id"] == "fake_adapt"
    assert snap["engines"]["tts"]["engine_id"] == "fake_tts"
    assert snap["voice"] == {
        "id": "none", "reference_sha256": None, "rate_sps": 5.5, "calibrated": False,
    }  # fmt: skip
    assert snap["adaptation"] == {"enabled": True}


def test_subtitle_mode_needs_no_dub_engines(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    m = make_media(db_session)
    job, _ = _create(db_session, registry, _dub_req(m.id, JobMode.subtitles))
    snap = json.loads(job.profile_snapshot_json)
    assert "adapt" not in snap["engines"] and "tts" not in snap["engines"]
    assert snap.get("voice") is None
    assert "plan_utterances" not in [t.stage for t in job_tasks(db_session, job.id)]


def test_dub_job_unknown_voice_is_exit2(
    db_session: Session, registry: dict[str, EngineDescriptor], tmp_path: Path
) -> None:
    m = make_media(db_session)
    with pytest.raises(BabelithError) as e:
        create_job(db_session, _dub_req(m.id, voice_id="sumida"), PROFILES, registry,
                   Settings(), voices_dir=tmp_path)  # fmt: skip
    assert e.value.code is ErrorCode.INVALID_INPUT and "sumida" in e.value.message


def test_dub_job_with_voice_and_no_adaptation(
    db_session: Session, registry: dict[str, EngineDescriptor], tmp_path: Path
) -> None:
    from babelith.voices.profile import add_voice, save_rate

    wav = tmp_path / "ref.wav"
    wav.write_bytes(b"RIFF fake")
    v = add_voice(tmp_path / "voices", "eu", wav, "texto", "minha voz")
    save_rate(tmp_path / "voices", "eu", "fake_tts", 6.1, 0.2, 20)
    m = make_media(db_session)
    req = _dub_req(m.id, JobMode.audio, voice_id="eu", adaptation_enabled=False)
    job, _ = create_job(db_session, req, PROFILES, registry, Settings(),
                        voices_dir=tmp_path / "voices")  # fmt: skip
    snap = json.loads(job.profile_snapshot_json)
    assert snap["voice"] == {
        "id": "eu", "reference_sha256": v.reference_sha256, "rate_sps": 6.1, "calibrated": True,
    }  # fmt: skip
    assert snap["adaptation"] == {"enabled": False}


def test_none_voice_refused_for_engine_without_builtin_voice(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    from babelith.application.jobs import resolve_voice

    with pytest.raises(BabelithError) as e:
        resolve_voice("none", registry["omnivoice"], None)
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_dub_job_invalid_fit_params_is_exit2(
    db_session: Session, registry: dict[str, EngineDescriptor], tmp_path: Path
) -> None:
    import shutil

    import yaml

    profiles = tmp_path / "profiles"
    shutil.copytree(REPO / "config" / "profiles", profiles)
    data = yaml.safe_load((profiles / "fake.yaml").read_text("utf-8"))
    data["params"]["fit"]["max_tempo"] = 2.5
    (profiles / "fake.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    m = make_media(db_session)
    with pytest.raises(BabelithError) as e:
        create_job(db_session, _dub_req(m.id), profiles, registry, Settings())
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_set_job_priority_validates_range(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    from babelith.application.jobs import set_job_priority

    m = make_media(db_session)
    job, _ = _create(db_session, registry, _req(m.id))
    for bad in (101, -101):
        with pytest.raises(BabelithError) as e:
            set_job_priority(db_session, job.id, bad)
        assert e.value.code == ErrorCode.INVALID_INPUT
    assert set_job_priority(db_session, job.id, 50).priority == 50
    with pytest.raises(BabelithError):
        set_job_priority(db_session, "job_missing", 1)


def test_create_job_stores_priority_without_changing_the_request_hash(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    from dataclasses import replace

    m = make_media(db_session)
    a, _ = _create(db_session, registry, _req(m.id, key="k0"))
    b, _ = _create(db_session, registry, replace(_req(m.id, key="k9"), priority=9))
    assert a.priority == 0 and b.priority == 9
    assert a.request_hash != b.request_hash  # priority is part of a non-default request
    c, created = _create(db_session, registry, replace(_req(m.id, key="k0"), priority=0))
    assert not created and c.id == a.id
