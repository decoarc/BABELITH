"""Heuristic hallucination detectors for ASR segments (spec §5.2).

Thresholds are defaults to be measured in M0, not validated values.
"""

import unicodedata
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import cast

import yaml

from babelith.asr.schema import ASRSegment


class HallucinationFlag(StrEnum):
    COMPRESSION = "COMPRESSION"
    REPEAT = "REPEAT"
    PHANTOM = "PHANTOM"
    LOW_CONFIDENCE_NO_SPEECH = "LOW_CONFIDENCE_NO_SPEECH"
    TEXT_IN_SILENCE = "TEXT_IN_SILENCE"


@dataclass(frozen=True)
class HallucinationThresholds:
    compression_ratio: float = 2.4
    no_speech_prob: float = 0.6
    avg_logprob: float = -1.0
    min_speech_overlap: float = 0.2
    repeat_min: int = 3


def compression_ratio(text: str) -> float:
    data = text.encode("utf-8")
    if not data:
        return 0.0
    return len(data) / len(zlib.compress(data))


def _is_zh(locale: str) -> bool:
    return locale.lower().startswith("zh")


def _tokens(text: str, locale: str) -> list[str]:
    norm = unicodedata.normalize("NFKC", text).lower()
    if _is_zh(locale):
        return [c for c in norm if not c.isspace() and not unicodedata.category(c).startswith("P")]
    words = (
        "".join(c for c in w if not unicodedata.category(c).startswith("P")) for w in norm.split()
    )
    return [w for w in words if w]


_MIN_UNIT = 2
_MAX_UNIT = 10


def has_repeated_ngram(text: str, locale: str, min_repeats: int = 3) -> bool:
    """True if a unit of 2..10 tokens (words; characters for zh) repeats consecutively.

    Single-token repeats ("no no no", 哈哈哈) are ordinary speech and are not flagged.
    """
    toks = _tokens(text, locale)
    n = len(toks)
    for k in range(_MIN_UNIT, _MAX_UNIT + 1):
        if k * min_repeats > n:
            break
        for i in range(n - k * min_repeats + 1):
            unit = toks[i : i + k]
            if all(toks[i + r * k : i + (r + 1) * k] == unit for r in range(1, min_repeats)):
                return True
    return False


def load_phantom_phrases(path: Path) -> dict[str, list[str]]:
    with path.open(encoding="utf-8") as f:
        raw = cast(dict[str, list[str]], yaml.safe_load(f) or {})
    return {str(k): [str(p) for p in v] for k, v in raw.items()}


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower()


def _overlap_ms(start: int, end: int, intervals: Sequence[tuple[int, int]]) -> int:
    return sum(max(0, min(end, b) - max(start, a)) for a, b in intervals)


def _cross_segment_loops(segments: Sequence[ASRSegment], min_repeats: int) -> set[int]:
    """Indices in runs of >= ``min_repeats`` consecutive segments with identical text.

    Whisper's long-form loop (observed in M0 on a 3 h lesson: "嗯" x38, "中文字幕提供" x35)
    repeats a whole segment rather than an n-gram inside one.
    """
    looped: set[int] = set()
    i = 0
    while i < len(segments):
        key = _norm(segments[i].text).strip()
        j = i
        while j + 1 < len(segments) and key and _norm(segments[j + 1].text).strip() == key:
            j += 1
        if j - i + 1 >= min_repeats:
            looped.update(range(i, j + 1))
        i = j + 1
    return looped


def flag_segments(
    segments: Sequence[ASRSegment],
    locale: str,
    phantoms: Mapping[str, Sequence[str]],
    speech_intervals: Sequence[tuple[int, int]] | None = None,
    t: HallucinationThresholds = HallucinationThresholds(),  # noqa: B008
) -> dict[int, list[HallucinationFlag]]:
    lang = locale.split("-")[0].lower()
    phrases = [_norm(p) for p in phantoms.get(lang, [])]
    out: dict[int, list[HallucinationFlag]] = {}
    looped = _cross_segment_loops(segments, t.repeat_min)
    for i, s in enumerate(segments):
        flags: list[HallucinationFlag] = []
        ratio = (
            s.compression_ratio if s.compression_ratio is not None else compression_ratio(s.text)
        )
        if ratio > t.compression_ratio:
            flags.append(HallucinationFlag.COMPRESSION)
        if i in looped or has_repeated_ngram(s.text, locale, t.repeat_min):
            flags.append(HallucinationFlag.REPEAT)
        text = _norm(s.text)
        if any(p and p in text for p in phrases):
            flags.append(HallucinationFlag.PHANTOM)
        if (
            s.no_speech_prob is not None
            and s.avg_logprob is not None
            and s.no_speech_prob > t.no_speech_prob
            and s.avg_logprob < t.avg_logprob
        ):
            flags.append(HallucinationFlag.LOW_CONFIDENCE_NO_SPEECH)
        if speech_intervals is not None and s.text.strip():
            dur = s.end_ms - s.start_ms
            frac = _overlap_ms(s.start_ms, s.end_ms, speech_intervals) / dur if dur > 0 else 0.0
            if frac < t.min_speech_overlap:
                flags.append(HallucinationFlag.TEXT_IN_SILENCE)
        if flags:
            out[i] = flags
    return out
