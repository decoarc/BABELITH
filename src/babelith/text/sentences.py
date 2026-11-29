"""Deterministic re-segmentation of ASR segments into sentence units (spec §5.3, ADR 019).

M0 works at segment granularity; splitting inside a segment (word timestamps) is M3.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from babelith.asr.schema import ASRSegment

SplitReason = Literal["punctuation", "pause", "max_duration", "end"]

_TERMINAL = (".", "?", "!", "。", "？", "！", "…")
_TRAILING_CLOSERS = "\"'”’»)]）」』"


@dataclass(frozen=True)
class SentenceUnit:
    id: str
    ordinal: int
    segment_indices: list[int]
    start_ms: int
    end_ms: int
    text: str
    split_reason: SplitReason


@dataclass
class _Group:
    idx: list[int]
    reason: SplitReason


def _ends_sentence(text: str) -> bool:
    return text.strip().rstrip(_TRAILING_CLOSERS).endswith(_TERMINAL)


def segment_sentences(
    segments: Sequence[ASRSegment],
    locale: str,
    pause_ms: int = 700,
    max_ms: int = 15_000,
    min_ms: int = 1_000,
) -> list[SentenceUnit]:
    if not segments:
        return []
    segs = list(segments)

    def start(g: _Group) -> int:
        return segs[g.idx[0]].start_ms

    def end(g: _Group) -> int:
        return segs[g.idx[-1]].end_ms

    def dur(g: _Group) -> int:
        return end(g) - start(g)

    # (1) terminal punctuation and (2) pauses.
    groups: list[_Group] = []
    cur: list[int] = []
    for i, s in enumerate(segs):
        cur.append(i)
        if i == len(segs) - 1:
            groups.append(_Group(cur, "end"))
        elif _ends_sentence(s.text):
            groups.append(_Group(cur, "punctuation"))
            cur = []
        elif segs[i + 1].start_ms - s.end_ms >= pause_ms:
            groups.append(_Group(cur, "pause"))
            cur = []

    # (3) merge short fragments into the nearest neighbour in time, without exceeding max_ms.
    merged = True
    while merged and len(groups) > 1:
        merged = False
        for k, g in enumerate(groups):
            if dur(g) >= min_ms:
                continue
            gap_prev = start(g) - end(groups[k - 1]) if k > 0 else None
            gap_next = start(groups[k + 1]) - end(g) if k + 1 < len(groups) else None
            options = sorted(
                (gap, j) for gap, j in ((gap_prev, k - 1), (gap_next, k + 1)) if gap is not None
            )
            for _, j in options:
                a, b = (groups[j], g) if j < k else (g, groups[j])
                if segs[b.idx[-1]].end_ms - segs[a.idx[0]].start_ms > max_ms:
                    continue
                groups[min(j, k)] = _Group(a.idx + b.idx, b.reason)
                del groups[max(j, k)]
                merged = True
                break
            if merged:
                break

    # (4) enforce max duration, splitting at the largest internal gap (ties: nearest the middle).
    def split(g: _Group) -> list[_Group]:
        if dur(g) <= max_ms or len(g.idx) == 1:
            return [g]
        mid = (start(g) + end(g)) / 2
        best = max(
            range(1, len(g.idx)),
            key=lambda p: (
                segs[g.idx[p]].start_ms - segs[g.idx[p - 1]].end_ms,
                -abs(segs[g.idx[p]].start_ms - mid),
            ),
        )
        left = _Group(g.idx[:best], "max_duration")
        right = _Group(g.idx[best:], g.reason)
        return split(left) + split(right)

    final = [piece for g in groups for piece in split(g)]

    joiner = "" if locale.lower().startswith("zh") else " "
    units: list[SentenceUnit] = []
    for n, g in enumerate(final):
        text = joiner.join(t for t in (segs[i].text.strip() for i in g.idx) if t)
        units.append(
            SentenceUnit(
                id=f"u{n:05d}",
                ordinal=n,
                segment_indices=list(g.idx),
                start_ms=start(g),
                end_ms=end(g),
                text=text,
                split_reason=g.reason,
            )
        )
    return units
