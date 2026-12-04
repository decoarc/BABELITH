"""Job creation (idempotent), queue actions and status (spec §8.1, §10.1)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.events import emit_event
from babelith.application.issues import list_issues
from babelith.application.planning import STAGE_ORDER, is_dub_mode, plan_tasks, resolve_engines
from babelith.application.tasks import update_job_completion
from babelith.config.dub_params import validate_dub_params
from babelith.config.settings import Profile, Settings, load_profile
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import new_id, utcnow_iso
from babelith.domain.locale import normalize_locale
from babelith.domain.states import DesiredState, JobMode, JobState, TaskState
from babelith.engines.contracts import EngineDescriptor, ModelSpec
from babelith.engines.registry import require_model
from babelith.glossary import Glossary, load_glossary
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import Artifact, Job, MediaAsset, Task, TaskOutput
from babelith.infrastructure.workspace import Workspace
from babelith.util.canonical import canonical_json
from babelith.util.hashing import config_hash, sha256_hex
from babelith.voices.profile import DEFAULT_RATE_SPS, NO_VOICE, load_voice

EXIT_CONFLICT = 5
DEFAULT_GLOSSARIES_DIR = Path(__file__).resolve().parents[3] / "config" / "glossaries"
NO_GLOSSARY = "none"
_TERMINAL_TASK = {TaskState.succeeded, TaskState.failed, TaskState.cancelled}


PRIORITY_MIN = -100
PRIORITY_MAX = 100


def _check_priority(priority: int) -> int:
    if not PRIORITY_MIN <= priority <= PRIORITY_MAX:
        raise BabelithError(
            ErrorCode.INVALID_INPUT,
            f"prioridade fora da faixa {PRIORITY_MIN}..{PRIORITY_MAX}: {priority}",
        )
    return priority


class JobConflict(BabelithError):
    def __init__(self, message: str) -> None:
        super().__init__(ErrorCode.INVALID_INPUT, message, {"exit": EXIT_CONFLICT})


@dataclass(frozen=True)
class JobRequest:
    media_id: str
    source_locale: str
    target_locale: str
    mode: JobMode
    profile_name: str
    idempotency_key: str | None
    glossary_id: str | None = None  # None: the profile's; "none": no glossary
    voice_id: str | None = None  # dub modes; None: the profile's params.tts.voice
    adaptation_enabled: bool = True  # False only with explicit user consent (spec §5.5.1)
    priority: int = 0  # ADR 0008 §3: higher runs first


def _normalized(req: JobRequest) -> JobRequest:
    return JobRequest(
        media_id=req.media_id,
        source_locale=normalize_locale(req.source_locale, allow_auto=True),
        target_locale=normalize_locale(req.target_locale),
        mode=JobMode(req.mode),
        profile_name=req.profile_name,
        idempotency_key=req.idempotency_key,
        glossary_id=req.glossary_id,
        voice_id=req.voice_id,
        adaptation_enabled=req.adaptation_enabled,
        priority=_check_priority(req.priority),
    )


def normalized_request(req: JobRequest) -> JobRequest:
    """Validated, normalized copy (locales, mode, priority); raises on invalid input."""
    return _normalized(req)


def request_hash(req: JobRequest) -> str:
    """Hash that decides idempotency conflicts (the key itself excluded)."""
    return _request_hash(_normalized(req))


def _request_hash(req: JobRequest) -> str:
    data = asdict(req)
    data.pop("idempotency_key")
    if data["glossary_id"] is None:  # hashes of pre-M3 jobs stay valid
        data.pop("glossary_id")
    if data["voice_id"] is None:  # ... and of pre-M4 jobs
        data.pop("voice_id")
    if data["adaptation_enabled"]:
        data.pop("adaptation_enabled")
    if data["priority"] == 0:  # ... and of pre-M6 jobs
        data.pop("priority")
    data["mode"] = str(req.mode)
    return sha256_hex(canonical_json(data))


def resolve_models(
    profile: Profile, engines: dict[str, EngineDescriptor], models_root: Path | None
) -> dict[str, ModelSpec]:
    """Model of every stage whose engine declares models; MODEL_NOT_INSTALLED if absent."""
    out: dict[str, ModelSpec] = {}
    for stage, desc in engines.items():
        if not desc.models:
            continue
        model_id = profile.params.get(stage, {}).get("model")
        if not isinstance(model_id, str):
            raise BabelithError(
                ErrorCode.INVALID_INPUT, f"perfil {profile.name!r} sem params.{stage}.model"
            )
        out[stage], _ = require_model(desc, model_id, models_root)
    return out


def _lang(locale: str) -> str:
    return locale.split("-")[0].lower()


def check_languages(
    engines: dict[str, EngineDescriptor], source_locale: str, target_locale: str
) -> None:
    """UNSUPPORTED_LANGUAGE when the asr/translate engines do not declare the language."""
    checks: list[tuple[str, str]] = [("translate", target_locale)]
    if source_locale != "auto":
        checks += [("asr", source_locale), ("translate", source_locale)]
    for stage, locale in checks:
        desc = engines.get(stage)
        if desc is not None and desc.languages and _lang(locale) not in desc.languages:
            raise BabelithError(
                ErrorCode.UNSUPPORTED_LANGUAGE,
                f"idioma {locale!r} não suportado pela engine {desc.engine_id!r} ({stage})",
                {"engine_id": desc.engine_id, "stage": stage, "locale": locale},
            )


def resolve_glossary(
    profile: Profile, glossary_id: str | None, target_locale: str, glossaries_dir: Path
) -> Glossary | None:
    """The job's glossary: explicit id, else the profile's; "none" disables it.

    The profile's glossary applies only to its own target locale; an explicit one in another
    locale is an error.
    """
    gid = glossary_id
    explicit = gid is not None
    if gid is None:
        gid = profile.params.get("glossary", {}).get("id")
    if gid is None or gid == NO_GLOSSARY:
        return None
    path = glossaries_dir / f"{gid}.yaml"
    if not gid.replace("-", "").replace("_", "").isalnum() or not path.is_file():
        raise BabelithError(ErrorCode.INVALID_INPUT, f"glossário desconhecido: {gid!r}")
    glossary = load_glossary(path)
    if normalize_locale(glossary.locale) != target_locale:
        if not explicit:
            return None
        raise BabelithError(
            ErrorCode.INVALID_INPUT,
            f"glossário {gid!r} é para {glossary.locale}, não {target_locale} "
            "(use --glossary none ou outro glossário)",
        )
    return glossary


def resolve_voice(voice_id: str, tts: EngineDescriptor, voices_dir: Path | None) -> dict[str, Any]:
    """Snapshot of the job's voice: id, reference hash and the rate for this TTS engine.

    ``none`` (no reference) is only accepted by an engine with a built-in voice.
    """
    if voice_id == NO_VOICE:
        if "builtin_voice" not in tts.capabilities:
            raise BabelithError(
                ErrorCode.INVALID_INPUT,
                f"a engine {tts.engine_id!r} precisa de uma voz (use --voice <id>)",
            )
        return {"id": NO_VOICE, "reference_sha256": None, "rate_sps": DEFAULT_RATE_SPS,
                "calibrated": False}  # fmt: skip
    if voices_dir is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"voz {voice_id!r} não encontrada")
    voice = load_voice(voices_dir, voice_id)
    rate, calibrated = voice.rate_for(tts.engine_id)
    return {"id": voice.id, "reference_sha256": voice.reference_sha256, "rate_sps": rate,
            "calibrated": calibrated}  # fmt: skip


def get_job(session: Session, job_id: str) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"job não encontrado: {job_id}")
    return job


def create_job(
    session: Session,
    req: JobRequest,
    profiles_dir: Path,
    registry: dict[str, EngineDescriptor],
    settings: Settings,
    *,
    models_root: Path | None = None,
    glossaries_dir: Path = DEFAULT_GLOSSARIES_DIR,
    voices_dir: Path | None = None,
) -> tuple[Job, bool]:
    req = _normalized(req)
    rhash = _request_hash(req)
    if req.idempotency_key is not None:
        existing = session.scalar(select(Job).where(Job.idempotency_key == req.idempotency_key))
        if existing is not None:
            if existing.request_hash != rhash:
                raise JobConflict(
                    f"chave de idempotência {req.idempotency_key!r} já usada com outro pedido"
                )
            return existing, False
    if session.get(MediaAsset, req.media_id) is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"mídia não encontrada: {req.media_id}")
    profile = load_profile(req.profile_name, profiles_dir)
    engines = resolve_engines(profile, registry, str(req.mode))
    check_languages(engines, req.source_locale, req.target_locale)
    glossary = resolve_glossary(profile, req.glossary_id, req.target_locale, glossaries_dir)
    models = resolve_models(profile, engines, models_root)
    snapshot: dict[str, Any] = {
        "profile": profile.model_dump(),
        "settings": settings.model_dump(),
        "engines": {k: v.model_dump() for k, v in engines.items()},
        "models": {k: v.model_dump() for k, v in models.items()},
        "glossary": None
        if glossary is None
        else {**glossary.model_dump(mode="json"), "content_hash": glossary.content_hash},
    }
    if is_dub_mode(str(req.mode)):
        validate_dub_params(profile.params)
        voice_id = req.voice_id or profile.params.get("tts", {}).get("voice") or NO_VOICE
        snapshot["voice"] = resolve_voice(str(voice_id), engines["tts"], voices_dir)
        snapshot["adaptation"] = {"enabled": req.adaptation_enabled}
    now = utcnow_iso()
    job = Job(
        id=new_id("job"), media_id=req.media_id, mode=str(req.mode),
        source_locale=req.source_locale, target_locale=req.target_locale,
        profile_name=profile.name, profile_snapshot_json=json.dumps(snapshot, ensure_ascii=False),
        config_hash=config_hash(snapshot), revision=1, parent_job_id=None,
        state=JobState.queued, desired_state=DesiredState.active,
        idempotency_key=req.idempotency_key, request_hash=rhash, priority=req.priority,
        progress_done=0,
        progress_total=0, last_error_code=None, last_error=None, created_at=now, updated_at=now,
    )  # fmt: skip
    session.add(job)
    session.flush()
    tasks = plan_tasks(session, job, engines, settings)
    job.progress_total = len(tasks)
    emit_event(session, job.id, "job_created", {"profile": profile.name, "tasks": len(tasks)})
    session.flush()
    return job, True


def job_tasks(session: Session, job_id: str) -> list[Task]:
    tasks = list(session.scalars(select(Task).where(Task.job_id == job_id)))
    return sorted(tasks, key=lambda t: (STAGE_ORDER.get(t.stage, 99), t.unit_key))


def _touch(job: Job) -> None:
    job.updated_at = utcnow_iso()


def set_job_priority(session: Session, job_id: str, priority: int) -> Job:
    """Takes effect at the next engine pick; a running batch is never interrupted."""
    _check_priority(priority)
    job = get_job(session, job_id)
    job.priority = priority
    _touch(job)
    emit_event(session, job.id, "job_priority", {"priority": priority})
    session.flush()
    return job


def pause_job(session: Session, job_id: str) -> Job:
    job = get_job(session, job_id)
    if job.state == JobState.queued:
        job.state = JobState.paused
    elif job.state == JobState.running:
        job.state = JobState.pausing
    elif job.state not in (JobState.paused, JobState.pausing):
        raise JobConflict(f"não é possível pausar um job em {job.state}")
    job.desired_state = DesiredState.paused
    _touch(job)
    emit_event(session, job.id, "job_pause_requested", {"state": job.state})
    session.flush()
    return job


def resume_job(session: Session, job_id: str) -> Job:
    job = get_job(session, job_id)
    if job.state not in (JobState.paused, JobState.cancelled):
        raise JobConflict(f"não é possível retomar um job em {job.state}")
    if job.state == JobState.cancelled:
        for t in job_tasks(session, job.id):
            if t.state == TaskState.cancelled:
                t.state = TaskState.pending
                t.updated_at = utcnow_iso()
    job.state = JobState.queued
    job.desired_state = DesiredState.active
    _touch(job)
    emit_event(session, job.id, "job_resumed", {})
    session.flush()
    update_job_completion(session, job.id)  # e.g. everything already succeeded
    return job


def cancel_job(session: Session, job_id: str) -> Job:
    job = get_job(session, job_id)
    cancellable = (JobState.queued, JobState.running, JobState.paused, JobState.pausing)
    if job.state not in cancellable:
        raise JobConflict(f"não é possível cancelar um job em {job.state}")
    job.desired_state = DesiredState.cancelled
    tasks = job_tasks(session, job.id)
    if any(t.state == TaskState.running for t in tasks):
        job.state = JobState.cancelling
    else:
        for t in tasks:
            if t.state not in _TERMINAL_TASK:
                t.state = TaskState.cancelled
                t.updated_at = utcnow_iso()
        job.state = JobState.cancelled
    _touch(job)
    emit_event(session, job.id, "job_cancel_requested", {"state": job.state})
    session.flush()
    return job


def retry_job(session: Session, job_id: str, ws: Workspace | None = None) -> Job:
    """Failed tasks go back to the queue; with ``ws``, so do succeeded ``tts`` and ``fit``
    tasks whose audio was deleted from the caches (fit and mix need it again)."""
    job = get_job(session, job_id)
    if job.state != JobState.failed:
        raise JobConflict(f"retry só vale para job failed (atual: {job.state})")
    now = utcnow_iso()
    if ws is not None:
        from babelith.application.expansion import outputs_intact
        from babelith.application.tasks import reset_tasks

        stale = [t for t in job_tasks(session, job.id)
                 if t.stage in ("tts", "fit") and t.state == TaskState.succeeded
                 and not outputs_intact(session, ws, t)]  # fmt: skip
        reset_tasks(session, stale)
    for t in job_tasks(session, job.id):
        if t.state == TaskState.failed:
            t.state, t.attempt_count, t.interrupted_count = TaskState.ready, 0, 0
            t.available_at, t.updated_at = now, now
        elif t.state == TaskState.blocked:
            t.state, t.updated_at = TaskState.pending, now
    job.state = JobState.queued
    job.desired_state = DesiredState.active
    job.last_error_code = job.last_error = None
    _touch(job)
    emit_event(session, job.id, "job_retry", {})
    session.flush()
    return job


@dataclass(frozen=True)
class StageProgress:
    stage: str
    done: int
    total: int
    running: int
    failed: int


def stage_progress(tasks: list[Task]) -> list[StageProgress]:
    """Per-stage task counts in order of first appearance (ADR 0009 §11): no weighting."""
    order: list[str] = []
    counts: dict[str, list[int]] = {}
    for t in tasks:
        if t.stage not in counts:
            order.append(t.stage)
            counts[t.stage] = [0, 0, 0, 0]
        c = counts[t.stage]
        c[0] += t.state == TaskState.succeeded
        c[1] += 1
        c[2] += t.state == TaskState.running
        c[3] += t.state == TaskState.failed
    return [StageProgress(st, *counts[st]) for st in order]


def _chunk_counts(tasks: list[Task]) -> dict[str, int]:
    asr = [t for t in tasks if t.stage == "asr"]
    return {
        "total": len(asr),
        "succeeded": sum(t.state == TaskState.succeeded for t in asr),
        "running": sum(t.state == TaskState.running for t in asr),
        "failed": sum(t.state == TaskState.failed for t in asr),
    }


_STATUS_OUTPUTS = {
    "merge_transcript": ("srt_source",),
    "build_subtitles": ("subs_source_srt", "subs_source_vtt", "subs_target_srt",
                        "subs_target_vtt"),
}  # fmt: skip


def _outputs(session: Session, ws: Workspace | None, tasks: list[Task]) -> dict[str, str]:
    if ws is None:
        return {}
    out: dict[str, str] = {}
    for t in tasks:
        roles = _STATUS_OUTPUTS.get(t.stage)
        if roles is None or t.state != TaskState.succeeded:
            continue
        for o in session.scalars(select(TaskOutput).where(TaskOutput.task_id == t.id)).all():
            art = session.get(Artifact, o.artifact_id)
            if art is not None and o.role in roles:
                out[o.role] = str(artifact_path(ws, art))
    return out


def job_status(session: Session, job_id: str, ws: Workspace | None = None) -> dict[str, Any]:
    job = get_job(session, job_id)
    tasks = job_tasks(session, job.id)
    done = sum(1 for t in tasks if t.state == TaskState.succeeded)
    return {
        "chunks": _chunk_counts(tasks),
        "issues_open": len(list_issues(session, job.id)),
        "outputs": _outputs(session, ws, tasks),
        "id": job.id,
        "media_id": job.media_id,
        "state": job.state,
        "desired_state": job.desired_state,
        "mode": job.mode,
        "source_locale": job.source_locale,
        "target_locale": job.target_locale,
        "profile": job.profile_name,
        "progress": {"done": done, "total": len(tasks)},
        "last_error_code": job.last_error_code,
        "last_error": job.last_error,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
        "tasks": [
            {
                "id": t.id,
                "stage": t.stage,
                "unit_key": t.unit_key,
                "engine_id": t.engine_id,
                "state": t.state,
                "attempts": t.attempt_count,
                "last_error_code": t.last_error_code,
                "last_error": t.last_error,
            }
            for t in tasks
        ],
    }


def list_jobs(session: Session) -> list[dict[str, Any]]:
    jobs = session.scalars(select(Job).order_by(Job.seq)).all()
    return [
        {"id": j.id, "media_id": j.media_id, "state": j.state, "mode": j.mode,
         "priority": j.priority, "target_locale": j.target_locale, "profile": j.profile_name,
         "created_at": j.created_at}
        for j in jobs
    ]  # fmt: skip
