"""Stage executors for the M1 pipeline. They run OUTSIDE any DB transaction."""

from __future__ import annotations

import json
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.asr.chunking import plan_chunks
from babelith.asr.schema import ASRResult
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.engines.contracts import ASRRequest
from babelith.engines.supervisor import EngineRuntime
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import (
    Artifact,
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
from babelith.util.hashing import sha256_file

Output = tuple[str, Path, str, str]


def validation_summary(e: ValidationError, limit: int = 5) -> str:
    """Error locations and types only: pydantic's message embeds input values (lesson text)."""
    parts = [
        f"{'.'.join(str(x) for x in err['loc']) or '<raiz>'}: {err['type']}"
        for err in e.errors(include_input=False, include_url=False)[:limit]
    ]
    return "; ".join(parts) + (f" (+{e.error_count() - limit})" if e.error_count() > limit else "")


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


def run_asr(ctx: StageContext) -> StageOutcome:
    if ctx.runtime is None:
        raise BabelithError(ErrorCode.ENGINE_INCOMPATIBLE, "ASR exige um runtime de engine")
    out = ctx.work_dir / "asr.json"
    params = {k: v for k, v in ctx.params.items() if k != "behavior"}
    req = ASRRequest(
        schema_version=1, audio_path=str(ctx.inputs["audio_16k"]), locale=ctx.job.source_locale,
        window_ms=None, params=params, output_path=str(out),
    )  # fmt: skip
    resp = ctx.runtime.request(req.model_dump())
    try:
        result = ASRResult.model_validate_json(out.read_text("utf-8"))
    except OSError as e:
        raise BabelithError(ErrorCode.INVALID_OUTPUT, f"saída de ASR ausente: {e}") from e
    except ValidationError as e:
        raise BabelithError(
            ErrorCode.INVALID_OUTPUT, f"saída de ASR inválida: {validation_summary(e)}"
        ) from None
    return StageOutcome(
        [("asr", out, "asr_result", "json")],
        {"segments": len(result.segments), "audio_duration_ms": resp.get("audio_duration_ms")},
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


STAGE_EXECUTORS: dict[str, StageExecutor] = {
    "extract_audio": run_extract_audio,
    "plan_chunks": run_plan_chunks,
    "asr": run_asr,
}
