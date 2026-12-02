"""``dub_report.json`` of a dubbing job (spec §5.5.1, ADR 0006 §7): numbers only, no text."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from babelith.dub.doc import DubUnit
from babelith.dub.takes import Take
from babelith.dub.utterances import UtterancesDoc

REPORT_VERSION = 1


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile (``q`` in 0..1); ``None`` for no values."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 4)


def build_dub_report(
    doc: UtterancesDoc, units: Sequence[DubUnit], takes: Sequence[Take]
) -> dict[str, Any]:
    n = len(units)
    counts: dict[str, int] = {}
    for u in units:
        counts[u.adaptation_status] = counts.get(u.adaptation_status, 0) + 1
    adaptation = {s: {"count": c, "pct": round(100 * c / n, 1)} for s, c in counts.items()}
    comp = [u.compression for u in units if u.adaptation_status in ("adapted", "manual")]
    compression = (
        {"n": len(comp), "p10": _r(percentile(comp, 0.1)), "p50": _r(percentile(comp, 0.5)),
         "p90": _r(percentile(comp, 0.9))} if comp else None
    )  # fmt: skip
    estimated = {u.id: u.estimated_ms for u in units}
    # a take with target_ms had its duration imposed: it says nothing about the estimate
    errors = [
        k.duration_ms / estimated[k.id] - 1
        for k in takes
        if k.status == "ok" and k.target_ms is None and estimated.get(k.id, 0) > 0
    ]
    estimate_error = None
    if errors:
        mean = sum(errors) / len(errors)
        estimate_error = {"n": len(errors), "mean": _r(mean), "p90": _r(percentile(errors, 0.9))}
    return {
        "schema_version": REPORT_VERSION, "units": n, "adaptation": adaptation,
        "compression": compression, "estimate_error": estimate_error,
        "over_window": sum(k.status == "ok" and k.over_window_ms > 0 for k in takes),
        "tts_failed": sum(k.status == "failed" for k in takes),
        "missing_translation": len(doc.missing_translation),
        "rate_sps": doc.rate_sps, "rate_calibrated": doc.rate_calibrated,
        "takes_cached": sum(k.cached for k in takes),
    }  # fmt: skip
