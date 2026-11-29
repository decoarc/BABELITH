"""Markdown summary of benchmark records, one table per stage."""

from collections.abc import Sequence

from babelith.bench.records import RunRecord

_COLUMNS = ("rtf", "cold_start_s", "peak_vram_mb", "peak_ram_mb")


def _fmt(value: float | int | str | None, reason: str | None) -> str:
    if value is None:
        return f"NA ({reason or 'sem motivo'})"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def _metrics(r: RunRecord) -> str:
    parts: list[str] = []
    for k in sorted(r.metrics):
        v = r.metrics[k]
        shown = (
            _fmt(v, r.na_reasons.get(k))
            if v is None
            else (f"{v:g}" if isinstance(v, float) else str(v))
        )
        parts.append(f"{k}={shown}")
    return "; ".join(parts).replace("|", "\\|")


def summarize_records(records: Sequence[RunRecord]) -> str:
    if not records:
        return "_Nenhum registro._\n"
    stages: dict[str, list[RunRecord]] = {}
    for r in records:
        stages.setdefault(r.stage, []).append(r)
    out: list[str] = []
    for stage, rows in stages.items():
        out.append(f"## {stage}\n")
        out.append("| engine_id | sample_id | " + " | ".join(_COLUMNS) + " | métricas |")
        out.append("|" + "---|" * (len(_COLUMNS) + 3))
        for r in rows:
            cells = [_fmt(getattr(r, c), r.na_reasons.get(c)) for c in _COLUMNS]
            out.append(
                f"| {r.engine_id} | {r.sample_id} | " + " | ".join(cells) + f" | {_metrics(r)} |"
            )
        out.append("")
    return "\n".join(out) + "\n"
