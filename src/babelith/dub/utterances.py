"""Dubbing utterances and their time windows (spec §5.5, ADR 0006 §1–2).

One utterance per translated sentence unit. Times are on the extracted WAV's clock (like the
transcript); ``timeline_offset_ms`` in the document places them on the media timeline.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from babelith.adaptation.budget import estimate_ms


class _Doc(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class UnitSpan:
    id: str
    start_ms: int
    end_ms: int
    source_text: str


class Utterance(_Doc):
    id: str
    unit_id: str
    start_ms: int
    end_ms: int
    start_source: Literal["vad", "asr"]
    window_start_ms: int
    window_end_ms: int
    budget_ms: int
    source_text: str
    translated_text: str
    estimated_ms: int


class UtterancesDoc(_Doc):
    schema_version: Literal[1]
    job_id: str
    target_locale: str
    timeline_offset_ms: int
    audio_duration_ms: int
    rate_sps: float
    rate_calibrated: bool
    params: dict[str, Any]
    utterances: list[Utterance]
    missing_translation: list[str] = []  # unit ids with no translation: no utterance


def _snap(start: int, onsets: Sequence[int], search_ms: int) -> int | None:
    best: int | None = None
    for o in onsets:
        if abs(o - start) <= search_ms and (best is None or abs(o - start) < abs(best - start)):
            best = o
    return best


def plan_utterances(
    units: Sequence[UnitSpan],
    translations: Mapping[str, str | None],
    onsets: Sequence[int],
    audio_end_ms: int,
    rate: float,
    search_ms: int = 300,
    lead_ms: int = 300,
    margin: float = 0.95,
) -> list[Utterance]:
    """Pure: anchored start, elastic window and budget of every translated unit.

    - start: nearest onset within ``search_ms`` (never before the previous unit's end);
    - window: may lead up to ``lead_ms`` into free silence before the start, never into the
      previous unit; ends at the next unit's anchored start (an untranslated unit still holds
      its time) or at the audio end;
    - ``budget_ms = floor(window × margin)``, never negative.
    """
    ordered = sorted(units, key=lambda u: (u.start_ms, u.end_ms, u.id))
    starts: list[tuple[int, Literal["vad", "asr"]]] = []
    prev_end = 0
    for u in ordered:
        snapped = _snap(u.start_ms, onsets, search_ms)
        if snapped is not None and snapped >= prev_end:
            starts.append((snapped, "vad"))
        else:
            starts.append((max(u.start_ms, 0), "asr"))
        prev_end = max(prev_end, u.end_ms)
    out: list[Utterance] = []
    prev_end = 0
    for i, u in enumerate(ordered):
        start, source = starts[i]
        free_from = max(prev_end, 0)
        window_start = max(start - lead_ms, free_from) if start >= free_from else start
        window_end = starts[i + 1][0] if i + 1 < len(ordered) else max(audio_end_ms, u.end_ms)
        window_end = max(window_end, window_start)
        prev_end = max(prev_end, u.end_ms)
        text = translations.get(u.id)
        if not text:
            continue
        out.append(Utterance(
            id=u.id, unit_id=u.id, start_ms=start, end_ms=max(u.end_ms, start),
            start_source=source, window_start_ms=window_start, window_end_ms=window_end,
            budget_ms=int((window_end - window_start) * margin), source_text=u.source_text,
            translated_text=text, estimated_ms=estimate_ms(text, rate),
        ))  # fmt: skip
    return out


def dub_batch(doc: UtterancesDoc, ordinal: int, per_task: int) -> list[Utterance]:
    """Utterances of batch ``ordinal`` (``adapt``/``tts`` tasks share the batching)."""
    per = max(1, per_task)
    return doc.utterances[ordinal * per : (ordinal + 1) * per]


def neighbours(
    doc: UtterancesDoc, uid: str, before: int = 2, after: int = 1
) -> tuple[list[str], list[str]]:
    ids = [u.id for u in doc.utterances]
    i = ids.index(uid)
    texts = [u.translated_text for u in doc.utterances]
    return texts[max(0, i - before) : i], texts[i + 1 : i + 1 + after]
