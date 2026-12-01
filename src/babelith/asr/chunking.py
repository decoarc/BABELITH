"""Deterministic chunk plan (spec §5.2, ADR 0004).

A chunk is the unit of checkpoint, not of inference: ~300 s blocks whose ``core`` intervals
tile ``[0, duration_ms)`` without gaps. Boundaries snap to the longest nearby silence; where
there is none the boundary is forced and both neighbours read ``overlap_ms`` of context.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from babelith.util.canonical import canonical_json
from babelith.util.hashing import sha256_hex

PLAN_SCHEMA = 1
MIN_SAMPLE_MS = 5_000
_BOUNDARY_MARGIN_MS = 1_000

Interval = tuple[int, int]
Boundary = Literal["silence", "forced", "end"]


@dataclass(frozen=True)
class ChunkSpec:
    ordinal: int
    core: Interval
    read: Interval
    boundary: Boundary  # how this chunk's END was chosen


@dataclass(frozen=True)
class ChunkPlan:
    schema_version: int
    duration_ms: int
    params: dict[str, int]
    chunks: tuple[ChunkSpec, ...]
    samples: tuple[Interval, ...]
    plan_hash: str

    def _body(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "duration_ms": self.duration_ms,
            "params": self.params,
            "chunks": [
                {
                    "ordinal": c.ordinal,
                    "core": list(c.core),
                    "read": list(c.read),
                    "boundary": c.boundary,
                }
                for c in self.chunks
            ],  # fmt: skip
            "samples": [list(s) for s in self.samples],
        }

    def to_json(self) -> str:
        return json.dumps({**self._body(), "plan_hash": self.plan_hash}, ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> ChunkPlan:
        d = cast(dict[str, Any], json.loads(text))
        chunks = tuple(
            ChunkSpec(int(c["ordinal"]), (int(c["core"][0]), int(c["core"][1])),
                      (int(c["read"][0]), int(c["read"][1])), c["boundary"])
            for c in cast(list[dict[str, Any]], d["chunks"])
        )  # fmt: skip
        samples = tuple((int(a), int(b)) for a, b in cast(list[list[int]], d["samples"]))
        plan = cls(int(d["schema_version"]), int(d["duration_ms"]),
                   {k: int(v) for k, v in cast(dict[str, Any], d["params"]).items()},
                   chunks, samples, str(d["plan_hash"]))  # fmt: skip
        if _hash(plan._body()) != plan.plan_hash:
            raise ValueError("plan_hash não confere com o conteúdo do plano")
        return plan


def _hash(body: dict[str, Any]) -> str:
    return sha256_hex(canonical_json(body))


def _clip(iv: Interval, lo: int, hi: int) -> Interval | None:
    a, b = max(iv[0], lo), min(iv[1], hi)
    return (a, b) if b > a else None


def _snap(target: int, silences: Sequence[Interval], search_ms: int) -> int | None:
    """Center of the longest silence (clipped to target ± search); ties: closest center, then
    earliest start."""
    best: tuple[int, int, int] | None = None  # (-length, distance, start)
    center = 0
    for s in silences:
        c = _clip(s, target - search_ms, target + search_ms)
        if c is None:
            continue
        mid = (c[0] + c[1]) // 2
        key = (-(c[1] - c[0]), abs(mid - target), c[0])
        if best is None or key < best:
            best, center = key, mid
    return None if best is None else center


def plan_chunks(
    duration_ms: int,
    silences: Sequence[Interval],
    *,
    target_ms: int = 300_000,
    search_ms: int = 15_000,
    overlap_ms: int = 2_000,
) -> ChunkPlan:
    if duration_ms <= 0:
        raise ValueError(f"duração inválida: {duration_ms}")
    if target_ms <= 0 or search_ms < 0 or overlap_ms < 0:
        raise ValueError("parâmetros de chunking inválidos")
    sil = sorted((int(a), int(b)) for a, b in silences if b > a)
    bounds: list[tuple[int, Boundary]] = [(0, "end")]
    k = 1
    while k * target_ms < duration_ms - target_ms // 5:
        t = k * target_ms
        b = _snap(t, sil, search_ms)
        prev = bounds[-1][0]
        if b is None or b <= prev + _BOUNDARY_MARGIN_MS or b >= duration_ms - _BOUNDARY_MARGIN_MS:
            bounds.append((t, "forced"))
        else:
            bounds.append((b, "silence"))
        k += 1
    bounds.append((duration_ms, "end"))
    chunks: list[ChunkSpec] = []
    for i in range(len(bounds) - 1):
        (start, start_kind), (end, end_kind) = bounds[i], bounds[i + 1]
        r0 = max(0, start - overlap_ms) if start_kind == "forced" else start
        r1 = min(duration_ms, end + overlap_ms) if end_kind == "forced" else end
        chunks.append(ChunkSpec(i, (start, end), (r0, r1), end_kind))
    params = {"target_ms": target_ms, "search_ms": search_ms, "overlap_ms": overlap_ms}
    samples = language_samples(duration_ms, sil)
    plan = ChunkPlan(PLAN_SCHEMA, duration_ms, params, tuple(chunks), samples, "")
    return ChunkPlan(PLAN_SCHEMA, duration_ms, params, tuple(chunks), samples, _hash(plan._body()))


def _speech_regions(duration_ms: int, silences: Sequence[Interval]) -> list[Interval]:
    out: list[Interval] = []
    cursor = 0
    for a, b in sorted(silences):
        if a > cursor:
            out.append((cursor, min(a, duration_ms)))
        cursor = max(cursor, b)
    if cursor < duration_ms:
        out.append((cursor, duration_ms))
    return [r for r in out if r[1] > r[0]]


def language_samples(
    duration_ms: int, silences: Sequence[Interval], n: int = 5, window_ms: int = 30_000
) -> tuple[Interval, ...]:
    """Up to ``n`` windows with speech, one per n-quantile of the media: the longest speech
    region in the quantile, cut to ``window_ms`` around its center. Never touches silence."""
    speech = _speech_regions(duration_ms, silences)
    out: list[Interval] = []
    for q in range(n):
        lo, hi = q * duration_ms // n, (q + 1) * duration_ms // n
        clipped = [c for r in speech if (c := _clip(r, lo, hi)) is not None]
        if not clipped:
            continue
        r = max(clipped, key=lambda c: (c[1] - c[0], -c[0]))
        if r[1] - r[0] < MIN_SAMPLE_MS:
            continue
        mid = (r[0] + r[1]) // 2
        w = _clip((mid - window_ms // 2, mid + window_ms // 2), r[0], r[1])
        if w is not None and w[1] - w[0] >= MIN_SAMPLE_MS:
            out.append(w)
    return tuple(sorted(out))
