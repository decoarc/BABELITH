"""Merge per-chunk ASR results into one timeline (spec §5.2).

Each segment belongs to the chunk whose ``core`` contains its center; copies read only as
overlap context are dropped. Near boundaries, two surviving segments from different chunks
that overlap in time are reconciled by text: similar → keep the earlier chunk's copy;
divergent → keep both and report a conflict for review. Nothing is deduplicated globally.
"""

from __future__ import annotations

import difflib
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field

from babelith.asr.chunking import ChunkPlan
from babelith.asr.schema import ASRResult

CONFLICT_MIN_OVERLAP_MS = 500
SIMILAR_RATIO = 0.6


@dataclass
class MergedSegment:
    ordinal: int
    chunk_ordinal: int
    start_ms: int
    end_ms: int
    text_raw: str
    avg_logprob: float | None = None
    compression_ratio: float | None = None
    no_speech_prob: float | None = None
    flags: list[str] = field(default_factory=lambda: [])


@dataclass(frozen=True)
class BoundaryConflict:
    start_ms: int
    end_ms: int
    chunk_ordinals: tuple[int, int]


@dataclass
class MergeResult:
    segments: list[MergedSegment]
    conflicts: list[BoundaryConflict]


def _key(text: str) -> str:
    norm = unicodedata.normalize("NFKC", text).casefold()
    return "".join(c for c in norm if c.isalnum())


def similar(a: str, b: str) -> bool:
    ka, kb = _key(a), _key(b)
    if not ka or not kb:
        return ka == kb
    return difflib.SequenceMatcher(None, ka, kb, autojunk=False).ratio() >= SIMILAR_RATIO


def merge_chunks(plan: ChunkPlan, results: Sequence[ASRResult]) -> MergeResult:
    if len(results) != len(plan.chunks):
        raise ValueError(f"{len(results)} resultados para {len(plan.chunks)} chunks")
    kept: list[MergedSegment] = []
    for chunk, res in zip(plan.chunks, results, strict=True):
        lo, hi = chunk.core
        for s in res.segments:
            if lo <= (s.start_ms + s.end_ms) // 2 < hi:
                kept.append(MergedSegment(
                    0, chunk.ordinal, s.start_ms, s.end_ms, s.text, s.avg_logprob,
                    s.compression_ratio, s.no_speech_prob,
                ))  # fmt: skip
    kept.sort(key=lambda m: (m.start_ms, m.end_ms, m.chunk_ordinal))
    reads = {c.ordinal: c.read for c in plan.chunks}

    def truncated(m: MergedSegment) -> bool:
        """Touches an interior read edge of its chunk: the audio was cut mid-speech there."""
        lo, hi = reads[m.chunk_ordinal]
        return (lo > 0 and m.start_ms <= lo) or (hi < plan.duration_ms and m.end_ms >= hi)

    def covered(dropped: MergedSegment, keeper: MergedSegment) -> bool:
        """Dropping ``dropped`` loses nothing: same words, or no time the keeper misses."""
        if _key(dropped.text_raw) in _key(keeper.text_raw):
            return True
        return (keeper.start_ms - dropped.start_ms <= CONFLICT_MIN_OVERLAP_MS
                and dropped.end_ms - keeper.end_ms <= CONFLICT_MIN_OVERLAP_MS)  # fmt: skip

    out: list[MergedSegment] = []
    conflicts: list[BoundaryConflict] = []
    for seg in kept:
        prev = out[-1] if out else None
        if prev is not None and prev.chunk_ordinal != seg.chunk_ordinal:
            overlap = min(prev.end_ms, seg.end_ms) - max(prev.start_ms, seg.start_ms)
            if overlap > CONFLICT_MIN_OVERLAP_MS:
                if similar(prev.text_raw, seg.text_raw):
                    # keep the copy not cut by a read edge; else the longer one; else the earlier
                    keeper, dropped = prev, seg
                    if (truncated(prev), -(prev.end_ms - prev.start_ms)) > (
                        truncated(seg),
                        -(seg.end_ms - seg.start_ms),
                    ):
                        keeper, dropped = seg, prev
                    if covered(dropped, keeper):
                        if "dedup_overlap" not in keeper.flags:
                            keeper.flags.append("dedup_overlap")
                        out[-1] = keeper
                        continue
                # divergent, or similar but each copy holds words the other lacks: keep both
                conflicts.append(BoundaryConflict(
                    max(prev.start_ms, seg.start_ms), min(prev.end_ms, seg.end_ms),
                    (prev.chunk_ordinal, seg.chunk_ordinal),
                ))  # fmt: skip
                out.append(seg)
                continue
        if prev is not None and prev.end_ms > seg.start_ms:
            prev.end_ms = max(prev.start_ms + 1, seg.start_ms)
            if "timing_adjusted" not in prev.flags:
                prev.flags.append("timing_adjusted")
        out.append(seg)
    for i, seg in enumerate(out):
        seg.ordinal = i
    return MergeResult(out, conflicts)
