"""Stage executors (M2 pipeline, ADR 0004). They run OUTSIDE any DB transaction."""

from __future__ import annotations

import json
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.context import REPO_ROOT
from babelith.asr.chunking import ChunkPlan, plan_chunks
from babelith.asr.errors import validation_summary
from babelith.asr.hallucination import load_phantom_phrases
from babelith.asr.language import aggregate_language
from babelith.asr.schema import (
    ASRResult,
    LanguageDetectResult,
    parse_sanitized,
)
from babelith.asr.transcript import (
    TranscriptDoc,
    build_transcript,
    issues_from_transcript,
    srt_from_transcript,
)
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.engines.contracts import ASRChunkRequest, LanguageDetectRequest
from babelith.engines.supervisor import EngineRuntime
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import (
    Artifact,
    Chunk,
    Job,
    MediaAsset,
    Task,
    TaskDependency,
    TaskOutput,
)
from babelith.infrastructure.workspace import Workspace
from babelith.media.extract import extract_audio
from babelith.media.ffprobe import FFmpegError, audio_timeline_offset_ms, probe_from_raw
from babelith.media.silence import detect_silences
from babelith.text.sentences import SentenceInput, segment_sentences
from babelith.translate.units import sentences_doc
from babelith.util.hashing import sha256_file

Output = tuple[str, Path, str, str]


@dataclass
class StageContext:
    ws: Workspace
    media: MediaAsset
    job: Job
    task: Task
    work_dir: Path
    inputs: dict[str, Path]
    params: dict[str, Any]
    runtime: EngineRuntime | None = None
    chunk: Chunk | None = None


@dataclass
class StageOutcome:
    outputs: list[Output]
    metrics: dict[str, Any] = field(default_factory=lambda: {})


StageExecutor = Callable[[StageContext], StageOutcome]


def stage_inputs(session: Session, ws: Workspace, task: Task) -> dict[str, tuple[Path, str]]:
    """Outputs of the task's dependencies: (path, sha256) keyed by role, or by
    ``role@unit_key`` for per-unit dependencies (e.g. ``asr_chunk@chunk:0003``)."""
    dep_ids = session.scalars(
        select(TaskDependency.depends_on_task_id).where(TaskDependency.task_id == task.id)
    ).all()
    out: dict[str, tuple[Path, str]] = {}
    rows = session.execute(
        select(TaskOutput, Task.unit_key)
        .join(Task, Task.id == TaskOutput.task_id)
        .where(TaskOutput.task_id.in_(dep_ids))
    ).all()
    for o, unit_key in rows:
        art = session.get(Artifact, o.artifact_id)
        if art is None:
            raise BabelithError(ErrorCode.INVALID_INPUT, f"artefato ausente: {o.artifact_id}")
        key = o.role if unit_key == "full" else f"{o.role}@{unit_key}"
        out[key] = (artifact_path(ws, art), art.sha256)
    return out


def run_extract_audio(ctx: StageContext) -> StageOutcome:
    src = Path(ctx.media.canonical_path)
    if not src.is_file() or sha256_file(src) != ctx.media.sha256:
        raise BabelithError(
            ErrorCode.INVALID_INPUT,
            f"o arquivo original mudou ou foi movido desde a importação: reimporte ({src.name})",
        )
    dst = ctx.work_dir / "audio_16k.wav"
    try:
        extract_audio(src, dst, ctx.media.audio_stream_index, 16_000, 1)
    except FFmpegError as e:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"FFmpeg falhou: {e}") from e
    meta = ctx.work_dir / "audio_meta.json"
    meta.write_text(json.dumps(audio_meta(ctx.media, dst)), encoding="utf-8")
    return StageOutcome(
        [("audio_16k", dst, "audio_pcm16k", "wav"), ("audio_meta", meta, "audio_meta", "json")]
    )


def audio_meta(media: MediaAsset, wav: Path) -> dict[str, Any]:
    """Timeline facts of the extracted 16 kHz WAV (spec §5.1): measured duration and the
    offset that places WAV time 0 on the media timeline."""
    with wave.open(str(wav), "rb") as w:
        rate, channels, frames = w.getframerate(), w.getnchannels(), w.getnframes()
    p = probe_from_raw(json.loads(media.probe_json))
    return {
        "schema_version": 1,
        "sample_rate": rate,
        "channels": channels,
        "duration_ms": frames * 1000 // rate,
        "timeline_offset_ms": audio_timeline_offset_ms(p, media.audio_stream_index),
        "stream_index": media.audio_stream_index,
    }


def _runtime(ctx: StageContext) -> EngineRuntime:
    if ctx.runtime is None:
        raise BabelithError(ErrorCode.ENGINE_INCOMPATIBLE, "ASR exige um runtime de engine")
    return ctx.runtime


def _engine_params(ctx: StageContext) -> dict[str, Any]:
    return {k: v for k, v in ctx.params.items() if k != "behavior"}


def _read_model[M: BaseModel](cls: type[M], path: Path, what: str) -> M:
    try:
        return cls.model_validate_json(path.read_text("utf-8"))
    except OSError as e:
        raise BabelithError(ErrorCode.INVALID_OUTPUT, f"{what} ausente: {e}") from e
    except ValidationError as e:
        msg = f"{what} inválido: {validation_summary(e)}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None


def asr_language(job: Job, inputs: dict[str, Path]) -> str | None:
    """Language code for the ASR: the job's source locale, else the detected one, else None."""
    if job.source_locale != "auto":
        return job.source_locale.split("-")[0].lower()
    det_path = inputs.get("language_detection")
    if det_path is None:
        return None
    lang, _, _ = aggregate_language(
        _read_model(LanguageDetectResult, det_path, "detecção de idioma")
    )
    return lang


def chunk_of(session: Session, task: Task) -> Chunk:
    chunk = session.scalar(select(Chunk).where(Chunk.task_id == task.id))
    if chunk is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"task sem chunk: {task.unit_key}")
    return chunk


def run_asr_chunk(ctx: StageContext) -> StageOutcome:
    rt = _runtime(ctx)
    if ctx.chunk is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"task sem chunk: {ctx.task.unit_key}")
    c = ctx.chunk
    out = ctx.work_dir / "asr_chunk.json"
    req = ASRChunkRequest(
        schema_version=1, kind="transcribe", audio_path=str(ctx.inputs["audio_16k"]),
        read_ms=(c.read_start_ms, c.read_end_ms), core_ms=(c.core_start_ms, c.core_end_ms),
        language=asr_language(ctx.job, ctx.inputs), params=_engine_params(ctx),
        output_path=str(out),
    )  # fmt: skip
    rt.request(req.model_dump(mode="json"))
    try:
        result, fixed = parse_sanitized(out.read_text("utf-8"))
    except OSError as e:
        raise BabelithError(ErrorCode.INVALID_OUTPUT, f"saída de ASR ausente: {e}") from e
    except (ValidationError, TypeError, ValueError) as e:
        detail = validation_summary(e) if isinstance(e, ValidationError) else type(e).__name__
        raise BabelithError(ErrorCode.INVALID_OUTPUT, f"saída de ASR inválida: {detail}") from None
    if result.window_ms != req.read_ms:
        raise BabelithError(ErrorCode.INVALID_OUTPUT, "saída de ASR com janela diferente da pedida")
    out.write_text(result.model_dump_json(), encoding="utf-8")
    window_s = (c.read_end_ms - c.read_start_ms) / 1000
    speech = sum(b - a for a, b in result.speech_ms or [])
    return StageOutcome(
        [("asr_chunk", out, "asr_chunk", "json")],
        {
            "segments": len(result.segments),
            "speech_ms_total": speech,
            "infer_s": result.infer_s,
            "rtf_chunk": round(result.infer_s / window_s, 4),
            "sanitized": fixed,
            "language": result.language_detected,
        },  # fmt: skip
    )


def run_detect_language(ctx: StageContext) -> StageOutcome:
    rt = _runtime(ctx)
    try:
        plan = ChunkPlan.from_json(ctx.inputs["chunk_plan"].read_text("utf-8"))
    except (OSError, ValueError, KeyError) as e:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"plano de chunks ilegível: {e}") from e
    out = ctx.work_dir / "language_detection.json"
    req = LanguageDetectRequest(
        schema_version=1, kind="detect_language", audio_path=str(ctx.inputs["audio_16k"]),
        samples_ms=list(plan.samples), output_path=str(out),
    )  # fmt: skip
    rt.request(req.model_dump(mode="json"))
    det = _read_model(LanguageDetectResult, out, "detecção de idioma")
    lang, share, uncertain = aggregate_language(det)
    return StageOutcome(
        [("language_detection", out, "language_detection", "json")],
        {"samples": len(det.samples), "language": lang, "share": share, "uncertain": uncertain},
    )


def run_plan_chunks(ctx: StageContext) -> StageOutcome:
    try:
        meta = json.loads(ctx.inputs["audio_meta"].read_text("utf-8"))
        silences = detect_silences(ctx.inputs["audio_16k"])
    except (OSError, ValueError, KeyError) as e:
        msg = f"áudio para planejamento ilegível: {e}"
        raise BabelithError(ErrorCode.INVALID_INPUT, msg) from e
    except FFmpegError as e:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"FFmpeg falhou: {e}") from e
    allowed = ("target_ms", "search_ms", "overlap_ms")
    plan = plan_chunks(int(meta["duration_ms"]), silences,
                       **{k: int(v) for k, v in ctx.params.items() if k in allowed})  # fmt: skip
    out = ctx.work_dir / "chunk_plan.json"
    out.write_text(plan.to_json(), encoding="utf-8")
    forced = sum(1 for c in plan.chunks if c.boundary == "forced")
    return StageOutcome(
        [("chunk_plan", out, "chunk_plan", "json")],
        {
            "chunks": len(plan.chunks),
            "forced_boundaries": forced,
            "silences": len(silences),
            "language_samples": len(plan.samples),
        },  # fmt: skip
    )


PHANTOMS_PATH = REPO_ROOT / "config" / "asr" / "phantom_phrases.yaml"


def transcript_locale(job: Job, inputs: dict[str, Path]) -> str:
    """BCP-47 tag of the transcript: the job's source, else the detected language, else und."""
    if job.source_locale != "auto":
        return job.source_locale
    return asr_language(job, inputs) or "und"


def run_merge_transcript(ctx: StageContext) -> StageOutcome:
    try:
        plan = ChunkPlan.from_json(ctx.inputs["chunk_plan"].read_text("utf-8"))
        meta = json.loads(ctx.inputs["audio_meta"].read_text("utf-8"))
    except (OSError, ValueError, KeyError) as e:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"entradas do merge ilegíveis: {e}") from e
    results: list[ASRResult] = []
    for c in plan.chunks:
        path = ctx.inputs.get(f"asr_chunk@chunk:{c.ordinal:04d}")
        if path is None:
            raise BabelithError(ErrorCode.INVALID_INPUT, f"resultado do chunk {c.ordinal} ausente")
        results.append(_read_model(ASRResult, path, f"resultado do chunk {c.ordinal}"))
    language = None
    det_path = ctx.inputs.get("language_detection")
    if det_path is not None:
        language = aggregate_language(
            _read_model(LanguageDetectResult, det_path, "detecção de idioma")
        )
    doc = build_transcript(
        plan, results, media_id=ctx.media.id, job_id=ctx.job.id,
        locale=transcript_locale(ctx.job, ctx.inputs),
        timeline_offset_ms=int(meta.get("timeline_offset_ms", 0)),
        phantoms=load_phantom_phrases(PHANTOMS_PATH), language=language,
    )  # fmt: skip
    out = ctx.work_dir / "transcript.json"
    out.write_text(doc.model_dump_json(), encoding="utf-8")
    srt = ctx.work_dir / "source.srt"
    with srt.open("w", encoding="utf-8", newline="\n") as f:
        f.write(srt_from_transcript(doc))
    flags: dict[str, int] = {}
    for seg in doc.segments:
        for fl in seg.flags:
            flags[fl] = flags.get(fl, 0) + 1
    return StageOutcome(
        [("transcript", out, "transcript", "json"), ("srt_source", srt, "subtitle_srt", "srt")],
        {"segments": len(doc.segments), "excluded": sum(s.excluded for s in doc.segments),
         "flags_by_type": flags, "issues": len(issues_from_transcript(doc)),
         "conflicts": len(doc.conflicts),
         "speech_ms_total": sum(b - a for r in results for a, b in r.speech_ms or [])},
    )  # fmt: skip


SENTENCE_PARAMS = ("pause_ms", "max_ms", "min_ms")


def run_segment_sentences(ctx: StageContext) -> StageOutcome:
    path = ctx.inputs.get("transcript")
    if path is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, "transcrição ausente")
    doc = _read_model(TranscriptDoc, path, "transcrição")
    inputs = [SentenceInput(s.id, s.start_ms, s.end_ms, s.text_normalized)
              for s in doc.segments if not s.excluded and s.text_normalized.strip()]  # fmt: skip
    params = {k: int(v) for k, v in ctx.params.items() if k in SENTENCE_PARAMS}
    units = segment_sentences(inputs, doc.locale, **params)
    out_doc = sentences_doc(units, job_id=ctx.job.id, locale=doc.locale,
                            transcript_sha256=sha256_file(path), params=params)  # fmt: skip
    out = ctx.work_dir / "sentences.json"
    out.write_text(out_doc.model_dump_json(), encoding="utf-8")
    reasons: dict[str, int] = {}
    for u in units:
        reasons[u.split_reason] = reasons.get(u.split_reason, 0) + 1
    return StageOutcome(
        [("sentences", out, "sentences", "json")],
        {"units": len(units), "segments": len(inputs), "split_reasons": reasons,
         "max_unit_ms": max((u.end_ms - u.start_ms for u in units), default=0)},
    )  # fmt: skip


# output roles each stage must produce: a cached donor missing one is not reused
STAGE_OUTPUT_ROLES: dict[str, frozenset[str]] = {
    "extract_audio": frozenset({"audio_16k", "audio_meta"}),
    "plan_chunks": frozenset({"chunk_plan"}),
    "detect_language": frozenset({"language_detection"}),
    "asr": frozenset({"asr_chunk"}),
    "merge_transcript": frozenset({"transcript", "srt_source"}),
    "segment_sentences": frozenset({"sentences"}),
}

STAGE_EXECUTORS: dict[str, StageExecutor] = {
    "extract_audio": run_extract_audio,
    "plan_chunks": run_plan_chunks,
    "detect_language": run_detect_language,
    "asr": run_asr_chunk,
    "merge_transcript": run_merge_transcript,
    "segment_sentences": run_segment_sentences,
}
