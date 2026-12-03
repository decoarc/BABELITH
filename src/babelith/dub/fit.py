"""Take placement inside utterance windows (spec §5.5, ADR 0007 §2). Pure: no I/O.

Policy, per ``ok`` take in time order: start as planned if it fits; else lead (start earlier,
never before the window start nor before the previous take's end); else speed up with the
smallest ``atempo`` ratio that fits, up to ``max_tempo``; else place it sped up at
``max_tempo`` and report the overflow (``over_window``). A start is never delayed and an
overflowing take never pushes the next one: for its neighbour it ends at its window end.
Tempo ratios are kept in thousandths and rounded up, so integer math decides "fits".
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

FitStatus = Literal["ok", "over_window", "failed"]


@dataclass(frozen=True)
class FitInput:
    id: str
    start_ms: int
    window_start_ms: int
    window_end_ms: int
    duration_ms: int  # natural take duration; 0 when the take is not ok
    ok: bool
    estimated_ms: int
    target_ms: int | None


@dataclass(frozen=True)
class FitPlacement:
    id: str
    status: FitStatus
    placed_start_ms: int
    tempo: float  # 1.0 = untouched; 3 decimals, rounded up
    shift_ms: int  # how much earlier than start_ms
    final_ms: int  # duration after tempo
    overflow_ms: int
    squeeze: float | None  # estimated_ms / target_ms when the TTS got a target


def _sped(duration_ms: int, tempo_k: int) -> int:
    return -(-duration_ms * 1000 // tempo_k)


def plan_fit(items: Sequence[FitInput], max_tempo: float) -> list[FitPlacement]:
    """Placements in time order (``start_ms``, ``id``)."""
    max_k = round(max_tempo * 1000)
    out: list[FitPlacement] = []
    prev_end = 0
    for it in sorted(items, key=lambda i: (i.start_ms, i.id)):
        squeeze = round(it.estimated_ms / it.target_ms, 3) if it.target_ms else None
        start, ws, we, d = it.start_ms, it.window_start_ms, it.window_end_ms, it.duration_ms
        earliest = max(ws, min(prev_end, start))
        if not it.ok:
            out.append(FitPlacement(it.id, "failed", start, 1.0, 0, 0, 0, squeeze))
            continue
        status: FitStatus = "ok"
        tempo_k, overflow = 1000, 0
        if start + d <= we:
            placed = start
        elif earliest + d <= we:
            placed = we - d
        else:
            placed = earliest
            avail = we - earliest
            need_k = -(-d * 1000 // avail) if avail > 0 else math.inf
            if need_k <= max_k:
                tempo_k = int(need_k)
            else:
                tempo_k = max_k
                status = "over_window"
        final = _sped(d, tempo_k)
        if status == "over_window":
            overflow = placed + final - we
        out.append(FitPlacement(it.id, status, placed, tempo_k / 1000, start - placed, final,
                                overflow, squeeze))  # fmt: skip
        prev_end = min(placed + final, we)
    return out


def reduced_budget(budget_ms: int, window_ms: int, natural_ms: int, estimated_ms: int = 0) -> int:
    """Budget for the next re-fit round: the smaller of the current budget and the text's
    estimate (when known), scaled by window / natural duration; never above the current budget,
    never below 0. Scaling the estimate keeps the new budget below it, so the adaptation
    always shortens the text even when the voice is slower than its estimated rate."""
    base = min(budget_ms, estimated_ms) if estimated_ms > 0 else budget_ms
    if natural_ms <= 0:
        return max(0, budget_ms)
    return max(0, min(budget_ms, base * max(0, window_ms) // natural_ms))
