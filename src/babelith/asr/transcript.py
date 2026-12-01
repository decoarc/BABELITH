"""Transcript base revision (ADR 0004 §6): the immutable JSON artifact of ``merge_transcript``,
its review issues and the original-language SRT derived from it.

Times are WAV ms; ``timeline_offset_ms`` is applied only when rendering media-time outputs.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

from babelith.asr.chunking import ChunkPlan
from babelith.asr.hallucination import HallucinationFlag, flag_segments
from babelith.asr.merge import merge_chunks
from babelith.asr.normalize import normalize_text
from babelith.asr.schema import ASRResult, ASRSegment
from babelith.subtitles.srt import Cue, render_srt

TRANSCRIPT_SCHEMA = 1
MERGE_ALGO_VERSION = 1
EXCERPT_CHARS = 200
_SUSPECT = (HallucinationFlag.REPEAT, HallucinationFlag.COMPRESSION, HallucinationFlag.PHANTOM)


class _Doc(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TranscriptSegment(_Doc):
    id: str
    ordinal: int
    chunk_ordinal: int
    start_ms: int
    end_ms: int
    text_raw: str
    text_normalized: str
    flags: list[str]
    excluded: bool


class TranscriptConflict(_Doc):
    start_ms: int
    end_ms: int
    chunk_ordinals: tuple[int, int]


class TranscriptLanguage(_Doc):
    detected: str | None
    probability: float | None
    uncertain: bool


class TranscriptDoc(_Doc):
    schema_version: Literal[1]
    merge_algo: int
    media_id: str
    job_id: str
    locale: str
    timeline_offset_ms: int
    duration_ms: int
    timing_granularity: Literal["segment", "word", "char"]
    plan_hash: str
    language: TranscriptLanguage
    segments: list[TranscriptSegment]
    conflicts: list[TranscriptConflict]


@dataclass(frozen=True)
class IssueSpec:
    code: str
    severity: Literal["info", "warning", "blocker"]
    message: str
    excerpt: str | None = None
    start_ms: int | None = None
    end_ms: int | None = None


def _speech_union(plan: ChunkPlan, results: Sequence[ASRResult]) -> list[tuple[int, int]]:
    """VAD speech of every chunk; a chunk with unknown speech counts as all speech (never
    flag silence we did not measure)."""
    out: list[tuple[int, int]] = []
    for chunk, r in zip(plan.chunks, results, strict=True):
        out.extend(r.speech_ms if r.speech_ms is not None else [chunk.read])
    return sorted(out)


def build_transcript(
    plan: ChunkPlan,
    results: Sequence[ASRResult],
    *,
    media_id: str,
    job_id: str,
    locale: str,
    timeline_offset_ms: int,
    phantoms: Mapping[str, Sequence[str]],
    language: tuple[str | None, float, bool] | None,
) -> TranscriptDoc:
    merged = merge_chunks(plan, results)
    as_asr = [
        ASRSegment(
            start_ms=m.start_ms,
            end_ms=m.end_ms,
            text=m.text_raw,
            avg_logprob=m.avg_logprob,
            compression_ratio=m.compression_ratio,
            no_speech_prob=m.no_speech_prob,
        )  # fmt: skip
        for m in merged.segments
    ]
    flags = flag_segments(as_asr, locale, phantoms, _speech_union(plan, results))
    granularity = results[0].timing_granularity if results else "segment"
    segs: list[TranscriptSegment] = []
    for i, m in enumerate(merged.segments):
        hf = flags.get(i, [])
        segs.append(TranscriptSegment(
            id=f"seg_{m.ordinal:05d}", ordinal=m.ordinal, chunk_ordinal=m.chunk_ordinal,
            start_ms=m.start_ms, end_ms=m.end_ms, text_raw=m.text_raw,
            text_normalized=normalize_text(m.text_raw, locale),
            flags=[*m.flags, *(f.value for f in hf)],
            excluded=HallucinationFlag.TEXT_IN_SILENCE in hf,
        ))  # fmt: skip
    detected, share, uncertain = language if language is not None else (None, None, False)
    return TranscriptDoc(
        schema_version=TRANSCRIPT_SCHEMA, merge_algo=MERGE_ALGO_VERSION, media_id=media_id,
        job_id=job_id, locale=locale, timeline_offset_ms=timeline_offset_ms,
        duration_ms=plan.duration_ms, timing_granularity=granularity, plan_hash=plan.plan_hash,
        language=TranscriptLanguage(detected=detected, probability=share, uncertain=uncertain),
        segments=segs,
        conflicts=[TranscriptConflict(start_ms=c.start_ms, end_ms=c.end_ms,
                                      chunk_ordinals=c.chunk_ordinals)
                   for c in merged.conflicts],
    )  # fmt: skip


def issues_from_transcript(doc: TranscriptDoc) -> list[IssueSpec]:
    """Review issues implied by a transcript (ADR 0004 §5). Excerpts stay in the DB only."""
    out: list[IssueSpec] = []
    for s in doc.segments:
        suspect = [f for f in s.flags if f in {x.value for x in _SUSPECT}]
        if not s.excluded and not suspect:
            continue
        kinds = ", ".join(([HallucinationFlag.TEXT_IN_SILENCE.value] if s.excluded else [])
                          + suspect)  # fmt: skip
        action = "removido da legenda" if s.excluded else "mantido no texto"
        out.append(IssueSpec(
            "ASR_SUSPECT_HALLUCINATION", "warning",
            f"possível alucinação do ASR ({kinds}); {action}",
            s.text_raw[:EXCERPT_CHARS], s.start_ms, s.end_ms,
        ))  # fmt: skip
    for c in doc.conflicts:
        out.append(IssueSpec(
            "ASR_BOUNDARY_CONFLICT", "warning",
            f"leituras divergentes na fronteira entre os chunks {c.chunk_ordinals[0]} e "
            f"{c.chunk_ordinals[1]}; ambas mantidas",
            None, c.start_ms, c.end_ms,
        ))  # fmt: skip
    if doc.language.uncertain:
        out.append(IssueSpec(
            "LANGUAGE_UNCERTAIN", "warning",
            f"idioma incerto ou misto (detectado: {doc.language.detected or 'nenhum'}, "
            f"fração {doc.language.probability or 0:.2f}); confira ou informe --source",
        ))  # fmt: skip
    return out


def srt_from_transcript(doc: TranscriptDoc) -> str:
    cues = [
        Cue(s.start_ms + doc.timeline_offset_ms, max(s.end_ms, s.start_ms + 1)
            + doc.timeline_offset_ms, s.text_normalized)
        for s in doc.segments
        if not s.excluded and s.text_normalized
    ]  # fmt: skip
    return render_srt(cues)
