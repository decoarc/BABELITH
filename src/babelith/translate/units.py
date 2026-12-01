"""Sentence units artifact (``segment_sentences`` output), translate batches and context."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from babelith.text.sentences import SentenceUnit, SplitReason


class _Doc(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SentenceUnitDoc(_Doc):
    id: str
    ordinal: int
    segment_ids: list[str]
    segment_bounds: list[tuple[int, int]]
    start_ms: int
    end_ms: int
    text: str
    split_reason: SplitReason


class SentencesDoc(_Doc):
    schema_version: Literal[1]
    job_id: str
    locale: str
    transcript_sha256: str
    params: dict[str, Any]
    units: list[SentenceUnitDoc]


def sentences_doc(
    units: Sequence[SentenceUnit],
    *,
    job_id: str,
    locale: str,
    transcript_sha256: str,
    params: dict[str, Any],
) -> SentencesDoc:
    return SentencesDoc(
        schema_version=1, job_id=job_id, locale=locale, transcript_sha256=transcript_sha256,
        params=params,
        units=[SentenceUnitDoc(id=u.id, ordinal=u.ordinal, segment_ids=list(u.segment_ids),
                               segment_bounds=list(u.segment_bounds), start_ms=u.start_ms,
                               end_ms=u.end_ms, text=u.text, split_reason=u.split_reason)
               for u in units],
    )  # fmt: skip


def batch_unit_key(ordinal: int) -> str:
    return f"batch:{ordinal:04d}"


def batch_ordinal(unit_key: str) -> int:
    prefix, _, num = unit_key.partition(":")
    if prefix != "batch" or not num.isdigit():
        raise ValueError(f"unit_key de lote inválido: {unit_key!r}")
    return int(num)


def batches(doc: SentencesDoc, units_per_task: int) -> list[tuple[int, list[str]]]:
    """Consecutive batches of unit ids: (ordinal, ids)."""
    if units_per_task < 1:
        raise ValueError("units_per_task deve ser ≥ 1")
    ids = [u.id for u in doc.units]
    return [
        (n, ids[i : i + units_per_task]) for n, i in enumerate(range(0, len(ids), units_per_task))
    ]


def context_for(
    doc: SentencesDoc, unit_id: str, before: int = 2, after: int = 1
) -> tuple[list[str], list[str]]:
    """Texts of the neighbouring units (read-only context), crossing batch boundaries."""
    pos = next(i for i, u in enumerate(doc.units) if u.id == unit_id)
    prev = doc.units[max(0, pos - before) : pos]
    nxt = doc.units[pos + 1 : pos + 1 + after]
    return [u.text for u in prev], [u.text for u in nxt]
