"""Dynamic DAG expansion (ADR 0004 §1, ADR 0005 §1).

A succeeded ``plan_chunks`` creates one ``asr`` task per chunk and wires them into
``merge_transcript``; a succeeded ``segment_sentences`` creates one ``translate`` task per
batch and wires them into ``build_subtitles``. Runs inside the commit (or cache-hit)
transaction, so a downstream stage can never become ready before its units exist."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.issues import clear_issues, open_issue
from babelith.application.planning import SPECS, new_task
from babelith.asr.chunking import ChunkPlan
from babelith.asr.errors import validation_summary
from babelith.asr.transcript import TranscriptDoc, issues_from_transcript
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import new_id, utcnow_iso
from babelith.domain.states import TaskState
from babelith.dub.doc import DubDoc, issues_from_dub
from babelith.dub.takes import TakesDoc, issues_from_takes
from babelith.dub.utterances import UtterancesDoc
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import (
    Artifact,
    Chunk,
    Job,
    Task,
    TaskDependency,
    TaskOutput,
)
from babelith.infrastructure.workspace import Workspace
from babelith.translate.doc import TranslationDoc, issues_from_translation
from babelith.translate.units import SentencesDoc, batch_unit_key, batches

TRANSCRIPT_UNIT = "transcript"
SUBTITLES_UNIT = "subtitles"


def chunk_unit_key(ordinal: int) -> str:
    return f"chunk:{ordinal:04d}"


def _job_tasks_by_stage(session: Session, job_id: str) -> dict[str, Task]:
    tasks = session.scalars(select(Task).where(Task.job_id == job_id, Task.unit_key == "full"))
    return {t.stage: t for t in tasks}


def expand_chunks(session: Session, plan_task: Task, plan: ChunkPlan) -> int:
    """Create the per-chunk ASR tasks of ``plan_task``'s job; returns how many were created.

    Idempotent for the same plan; a different ``plan_hash`` means a corrupted or foreign plan
    (planning is deterministic) and fails with INVALID_OUTPUT.
    """
    job = session.get(Job, plan_task.job_id)
    assert job is not None
    existing = session.scalars(select(Chunk).where(Chunk.job_id == job.id)).all()
    if existing:
        if any(c.plan_hash != plan.plan_hash for c in existing):
            raise BabelithError(
                ErrorCode.INVALID_OUTPUT,
                "plano de chunks diferente do já expandido para este job (plan_hash diverge)",
            )
        return 0
    snapshot: dict[str, Any] = json.loads(job.profile_snapshot_json)
    asr_engine = str(snapshot["engines"]["asr"]["engine_id"])
    fixed = _job_tasks_by_stage(session, job.id)
    merge = fixed.get("merge_transcript")
    deps = [fixed[d] for d in SPECS["asr"].depends_on if d in fixed]
    now = utcnow_iso()
    created: list[tuple[Task, int]] = []
    for c in plan.chunks:
        t = new_task(job, "asr", asr_engine, chunk_unit_key(c.ordinal), plan_task.max_attempts,
                     TaskState.pending, plan_task.priority)  # fmt: skip
        session.add(t)
        created.append((t, c.ordinal))
    session.flush()
    for (t, ordinal), c in zip(created, plan.chunks, strict=True):
        for d in deps:
            session.add(TaskDependency(task_id=t.id, depends_on_task_id=d.id))
        if merge is not None:
            session.add(TaskDependency(task_id=merge.id, depends_on_task_id=t.id))
        session.add(
            Chunk(
                id=new_id("chk"),
                job_id=job.id,
                ordinal=ordinal,
                core_start_ms=c.core[0],
                core_end_ms=c.core[1],
                read_start_ms=c.read[0],
                read_end_ms=c.read[1],
                plan_hash=plan.plan_hash,
                task_id=t.id,
                created_at=now,
            )  # fmt: skip
        )
    job.progress_total = len(session.scalars(select(Task.id).where(Task.job_id == job.id)).all())
    session.flush()
    return len(created)


def expand_batches(
    session: Session, sent_task: Task, doc: SentencesDoc, units_per_task: int
) -> int:
    """Create the per-batch ``translate`` tasks of ``sent_task``'s job; returns how many.

    Idempotent for the same batching; existing translate tasks with other unit keys mean a
    different or foreign sentence split and fail with INVALID_OUTPUT.
    """
    job = session.get(Job, sent_task.job_id)
    assert job is not None
    wanted = [batch_unit_key(n) for n, _ in batches(doc, units_per_task)]
    existing = session.scalars(
        select(Task.unit_key).where(Task.job_id == job.id, Task.stage == "translate")
    ).all()
    if existing:
        if sorted(existing) != wanted:
            raise BabelithError(
                ErrorCode.INVALID_OUTPUT,
                "lotes de tradução diferentes dos já expandidos para este job",
            )
        return 0
    snapshot: dict[str, Any] = json.loads(job.profile_snapshot_json)
    engine = str(snapshot["engines"]["translate"]["engine_id"])
    fixed = _job_tasks_by_stage(session, job.id)
    downstream = [fixed[n] for n in ("build_subtitles", "plan_utterances") if n in fixed]
    deps = [fixed[d] for d in SPECS["translate"].depends_on if d in fixed]
    created: list[Task] = []
    for key in wanted:
        t = new_task(job, "translate", engine, key, sent_task.max_attempts, TaskState.pending,
                     sent_task.priority)  # fmt: skip
        session.add(t)
        created.append(t)
    session.flush()
    for t in created:
        for d in deps:
            session.add(TaskDependency(task_id=t.id, depends_on_task_id=d.id))
        for down in downstream:
            session.add(TaskDependency(task_id=down.id, depends_on_task_id=t.id))
    job.progress_total = len(session.scalars(select(Task.id).where(Task.job_id == job.id)).all())
    session.flush()
    return len(created)


def dub_batch_keys(n_utterances: int, per_task: int) -> list[str]:
    return [batch_unit_key(i) for i in range(-(-n_utterances // max(1, per_task)))]


def expand_dub_batches(session: Session, plan_task: Task, n_utterances: int, per_task: int) -> int:
    """Create the ``adapt`` and ``tts`` batch tasks of ``plan_task``'s job (ADR 0006 §1).

    Every ``tts`` depends on every ``adapt`` (the LLM and the TTS never share VRAM); ``fit``
    (or a legacy M4 ``build_dub_preview``) depends on every ``adapt`` and ``tts``, and ``mix``
    on ``fit`` (ADR 0007 §1).
    Idempotent; another batching is INVALID_OUTPUT.
    """
    job = session.get(Job, plan_task.job_id)
    assert job is not None
    wanted = dub_batch_keys(n_utterances, per_task)
    existing = {
        stage: sorted(session.scalars(
            select(Task.unit_key).where(Task.job_id == job.id, Task.stage == stage)
        ).all())
        for stage in ("adapt", "tts")
    }  # fmt: skip
    if existing["adapt"] or existing["tts"]:
        if existing["adapt"] != wanted or existing["tts"] != wanted:
            raise BabelithError(
                ErrorCode.INVALID_OUTPUT, "lotes de dublagem diferentes dos já expandidos"
            )
        return 0
    snapshot: dict[str, Any] = json.loads(job.profile_snapshot_json)
    fixed = _job_tasks_by_stage(session, job.id)
    preview = fixed.get("fit") or fixed.get("build_dub_preview")
    mix = fixed.get("mix")
    created: dict[str, list[Task]] = {"adapt": [], "tts": []}
    for stage in ("adapt", "tts"):
        engine = str(snapshot["engines"][stage]["engine_id"])
        for key in wanted:
            t = new_task(job, stage, engine, key, plan_task.max_attempts, TaskState.pending,
                         plan_task.priority)  # fmt: skip
            session.add(t)
            created[stage].append(t)
    session.flush()
    for a in created["adapt"]:
        session.add(TaskDependency(task_id=a.id, depends_on_task_id=plan_task.id))
        if preview is not None:
            session.add(TaskDependency(task_id=preview.id, depends_on_task_id=a.id))
    for t in created["tts"]:
        session.add(TaskDependency(task_id=t.id, depends_on_task_id=plan_task.id))
        for a in created["adapt"]:
            session.add(TaskDependency(task_id=t.id, depends_on_task_id=a.id))
        if preview is not None:
            session.add(TaskDependency(task_id=preview.id, depends_on_task_id=t.id))
    if mix is not None and preview is not None and preview.stage == "fit":
        session.add(TaskDependency(task_id=mix.id, depends_on_task_id=preview.id))
    job.progress_total = len(session.scalars(select(Task.id).where(Task.job_id == job.id)).all())
    session.flush()
    return len(wanted) * 2


def units_per_task(job: Job, section: str = "translate") -> int:
    snapshot: dict[str, Any] = json.loads(job.profile_snapshot_json)
    params = snapshot.get("profile", {}).get("params", {}).get(section, {})
    return int(params.get("units_per_task", 40))


def load_utterances(session: Session, ws: Workspace, plan_task: Task) -> UtterancesDoc:
    try:
        return UtterancesDoc.model_validate_json(
            _output_path(session, ws, plan_task, "utterances").read_text("utf-8")
        )
    except ValidationError as e:
        msg = f"utterances ilegíveis: {validation_summary(e)}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    except (OSError, ValueError) as e:
        msg = f"utterances ilegíveis: {type(e).__name__}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None


def load_sentences(session: Session, ws: Workspace, sent_task: Task) -> SentencesDoc:
    try:
        return SentencesDoc.model_validate_json(
            _output_path(session, ws, sent_task, "sentences").read_text("utf-8")
        )
    except ValidationError as e:
        msg = f"sentenças ilegíveis: {validation_summary(e)}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    except (OSError, ValueError) as e:
        msg = f"sentenças ilegíveis: {type(e).__name__}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None


def load_plan(session: Session, ws: Workspace, plan_task: Task) -> ChunkPlan:
    out = session.scalar(
        select(TaskOutput).where(
            TaskOutput.task_id == plan_task.id, TaskOutput.role == "chunk_plan"
        )  # fmt: skip
    )
    art = session.get(Artifact, out.artifact_id) if out is not None else None
    if art is None:
        raise BabelithError(ErrorCode.INVALID_OUTPUT, "plano de chunks ausente")
    try:
        return ChunkPlan.from_json(artifact_path(ws, art).read_text("utf-8"))
    except (OSError, ValueError, KeyError) as e:
        raise BabelithError(ErrorCode.INVALID_OUTPUT, f"plano de chunks ilegível: {e}") from e


def _output_path(session: Session, ws: Workspace, task: Task, role: str) -> Path:
    out = session.scalar(
        select(TaskOutput).where(TaskOutput.task_id == task.id, TaskOutput.role == role)
    )
    art = session.get(Artifact, out.artifact_id) if out is not None else None
    if art is None:
        raise BabelithError(ErrorCode.INVALID_OUTPUT, f"saída {role} ausente")
    return artifact_path(ws, art)


def sync_transcript_issues(session: Session, ws: Workspace, merge_task: Task) -> int:
    """Replace the job's transcript issues with those implied by its transcript artifact."""
    try:
        doc = TranscriptDoc.model_validate_json(
            _output_path(session, ws, merge_task, "transcript").read_text("utf-8")
        )
    except ValidationError as e:
        msg = f"transcrição ilegível: {validation_summary(e)}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    except (OSError, ValueError) as e:
        msg = f"transcrição ilegível: {type(e).__name__}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    clear_issues(session, merge_task.job_id, TRANSCRIPT_UNIT)
    specs = issues_from_transcript(doc)
    for spec in specs:
        open_issue(session, merge_task.job_id, unit_key=TRANSCRIPT_UNIT, code=spec.code,
                   severity=spec.severity, message=spec.message, excerpt=spec.excerpt,
                   start_ms=spec.start_ms, end_ms=spec.end_ms)  # fmt: skip
    return len(specs)


def sync_unit_issues(session: Session, ws: Workspace, task: Task) -> int:
    """Replace the issues of one translate batch with those implied by its artifact."""
    try:
        doc = TranslationDoc.model_validate_json(
            _output_path(session, ws, task, "translation_batch").read_text("utf-8")
        )
    except ValidationError as e:
        msg = f"tradução ilegível: {validation_summary(e)}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    except (OSError, ValueError) as e:
        msg = f"tradução ilegível: {type(e).__name__}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    clear_issues(session, task.job_id, task.unit_key)
    specs = issues_from_translation(doc)
    for spec in specs:
        open_issue(session, task.job_id, unit_key=task.unit_key, code=spec.code,
                   severity=spec.severity, message=spec.message, excerpt=spec.excerpt,
                   start_ms=spec.start_ms, end_ms=spec.end_ms)  # fmt: skip
    return len(specs)


def sync_subtitle_issues(session: Session, ws: Workspace, task: Task) -> int:
    """SUBTITLE_READABILITY (info, aggregated) from the subtitles report; never changes the
    job's final state."""
    try:
        report = json.loads(_output_path(session, ws, task, "subtitles_report").read_text("utf-8"))
        tgt = report["target"]
        over, short, max_cps = int(tgt["over_cps"]), int(tgt["too_short"]), report["max_cps"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        msg = f"relatório de legendas ilegível: {type(e).__name__}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    clear_issues(session, task.job_id, SUBTITLES_UNIT)
    if over + short == 0:
        return 0
    msg = (f"{over} legendas acima de {max_cps} caracteres/s e {short} com menos de 1 s "
           f"(de {tgt['cues']}); revise a leitura")  # fmt: skip
    open_issue(session, task.job_id, unit_key=SUBTITLES_UNIT, code="SUBTITLE_READABILITY",
               severity="info", message=msg)  # fmt: skip
    return 1


VOICE_UNIT = "voice"


def sync_dub_issues(session: Session, ws: Workspace, task: Task) -> int:
    """Replace the issues of one adapt batch with those implied by its artifact; the first
    batch also flags an uncalibrated voice (info, once per job)."""
    try:
        doc = DubDoc.model_validate_json(_output_path(session, ws, task, "dub").read_text("utf-8"))
    except ValidationError as e:
        msg = f"adaptação ilegível: {validation_summary(e)}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    except (OSError, ValueError) as e:
        msg = f"adaptação ilegível: {type(e).__name__}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    job = session.get(Job, task.job_id)
    assert job is not None
    snapshot: dict[str, Any] = json.loads(job.profile_snapshot_json)
    threshold = float(
        snapshot.get("profile", {})
        .get("params", {})
        .get("adapt", {})
        .get("compression_warning", 0.6)
    )
    clear_issues(session, task.job_id, f"adapt:{task.unit_key}")
    specs = issues_from_dub(doc, threshold)
    for spec in specs:
        open_issue(session, task.job_id, unit_key=f"adapt:{task.unit_key}", code=spec.code,
                   severity=spec.severity, message=spec.message, excerpt=spec.excerpt,
                   start_ms=spec.start_ms, end_ms=spec.end_ms)  # fmt: skip
    voice: dict[str, Any] = snapshot.get("voice") or {}
    if doc.batch_ordinal == 0:
        clear_issues(session, task.job_id, VOICE_UNIT)
        if not voice.get("calibrated"):
            msg = (f"voz {voice.get('id')!r} sem ritmo calibrado para esta engine: usando "
                   f"{voice.get('rate_sps')} sílabas/s provisório "
                   "(babelith voices calibrate)")  # fmt: skip
            open_issue(session, task.job_id, unit_key=VOICE_UNIT, code="VOICE_NOT_CALIBRATED",
                       severity="info", message=msg)  # fmt: skip
    return len(specs)


def sync_take_issues(session: Session, ws: Workspace, task: Task) -> int:
    """Replace the issues of one tts batch with those implied by its takes artifact."""
    try:
        raw = _output_path(session, ws, task, "takes").read_text("utf-8")
        doc = TakesDoc.model_validate_json(raw)
    except ValidationError as e:
        msg = f"takes ilegíveis: {validation_summary(e)}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    except (OSError, ValueError) as e:
        msg = f"takes ilegíveis: {type(e).__name__}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    unit = f"tts:{task.unit_key}"
    clear_issues(session, task.job_id, unit)
    specs = issues_from_takes(doc)
    for spec in specs:
        open_issue(session, task.job_id, unit_key=unit, code=spec.code, severity=spec.severity,
                   message=spec.message, excerpt=spec.excerpt, start_ms=spec.start_ms,
                   end_ms=spec.end_ms)  # fmt: skip
    return len(specs)


def tts_takes_intact(session: Session, ws: Workspace, task: Task) -> bool:
    """Every ``ok`` take of a succeeded tts task still exists on disk (takes live in the
    cache, which the user may delete). Not a tts task or no output → True/False as usual."""
    if task.stage != "tts":
        return True
    try:
        doc = TakesDoc.model_validate_json(
            _output_path(session, ws, task, "takes").read_text("utf-8")
        )
    except (BabelithError, OSError, ValueError, ValidationError):
        return False
    return all(Path(k.wav_path).is_file() for k in doc.takes if k.status == "ok")


def after_success(session: Session, ws: Workspace, task: Task) -> None:
    """Hook run in the transaction that marks ``task`` succeeded (commit or cache hit)."""
    if task.stage == "plan_chunks":
        expand_chunks(session, task, load_plan(session, ws, task))
    elif task.stage == "merge_transcript":
        sync_transcript_issues(session, ws, task)
    elif task.stage == "segment_sentences":
        job = session.get(Job, task.job_id)
        assert job is not None
        expand_batches(session, task, load_sentences(session, ws, task), units_per_task(job))
    elif task.stage == "translate":
        sync_unit_issues(session, ws, task)
    elif task.stage == "build_subtitles":
        sync_subtitle_issues(session, ws, task)
    elif task.stage == "adapt":
        sync_dub_issues(session, ws, task)
    elif task.stage == "tts":
        sync_take_issues(session, ws, task)
    elif task.stage == "plan_utterances":
        job = session.get(Job, task.job_id)
        assert job is not None
        doc = load_utterances(session, ws, task)
        expand_dub_batches(session, task, len(doc.utterances), units_per_task(job, "utterances"))
