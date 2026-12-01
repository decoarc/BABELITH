"""Deterministic re-segmentation of transcript segments into sentence units (spec §5.3, ADR 0005).

Splitting happens only at segment boundaries (the transcript has segment timing only), so a
single segment longer than ``max_ms`` stays one unit. Invariant: ``join_texts`` of the
units' texts reproduces ``join_texts`` of the input texts exactly.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, NamedTuple

SplitReason = Literal["punctuation", "pause", "max_duration", "end"]

_TERMINAL = (".", "?", "!", "。", "？", "！", "…")
_TRAILING_CLOSERS = "\"'”’»)]）」』"
_WORD = re.compile(r"\w+")
_CJK_CHAR = re.compile(
    r"[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef\uac00-\ud7af]"
)
MIN_WORDS = 3
MIN_CJK_CHARS = 6


class SentenceInput(NamedTuple):
    segment_id: str
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class SentenceUnit:
    id: str
    ordinal: int
    segment_ids: list[str]
    segment_bounds: list[tuple[int, int]]
    start_ms: int
    end_ms: int
    text: str
    split_reason: SplitReason


@dataclass
class _Group:
    idx: list[int]
    reason: SplitReason


def is_cjk_locale(locale: str) -> bool:
    return locale.lower().split("-")[0] in ("zh", "ja", "ko")


def join_texts(parts: Sequence[str], cjk: bool) -> str:
    """Join segment texts: a single space for non-CJK locales; for CJK locales no separator
    next to a CJK character, but a space between two Latin words (``Photoshop`` + ``CC``)."""
    texts = [p.strip() for p in parts if p.strip()]
    if not cjk:
        return " ".join(texts)
    out = texts[0] if texts else ""
    for t in texts[1:]:
        glue = "" if _CJK_CHAR.match(out[-1]) or _CJK_CHAR.match(t[0]) else " "
        out += glue + t
    return out


def _ends_sentence(text: str) -> bool:
    return text.strip().rstrip(_TRAILING_CLOSERS).endswith(_TERMINAL)


def _too_few_words(text: str, cjk: bool) -> bool:
    if cjk:
        return sum(len(w) for w in _WORD.findall(text)) < MIN_CJK_CHARS
    return len(_WORD.findall(text)) < MIN_WORDS


def segment_sentences(
    segments: Sequence[SentenceInput],
    locale: str,
    pause_ms: int = 700,
    max_ms: int = 15_000,
    min_ms: int = 1_000,
) -> list[SentenceUnit]:
    segs = [s for s in segments if s.text.strip()]
    if not segs:
        return []
    cjk = is_cjk_locale(locale)

    def start(g: _Group) -> int:
        return segs[g.idx[0]].start_ms

    def end(g: _Group) -> int:
        return segs[g.idx[-1]].end_ms

    def dur(g: _Group) -> int:
        return end(g) - start(g)

    def text(g: _Group) -> str:
        return join_texts([segs[i].text for i in g.idx], cjk)

    def short(g: _Group) -> bool:
        return dur(g) < min_ms or _too_few_words(text(g), cjk)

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
            if not short(g):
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
    return [
        SentenceUnit(
            id=f"sen_{n:05d}",
            ordinal=n,
            segment_ids=[segs[i].segment_id for i in g.idx],
            segment_bounds=[(segs[i].start_ms, segs[i].end_ms) for i in g.idx],
            start_ms=start(g),
            end_ms=end(g),
            text=text(g),
            split_reason=g.reason,
        )
        for n, g in enumerate(final)
    ]
