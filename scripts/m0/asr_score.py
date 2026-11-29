"""Score an ASR run against annotated reference windows (WER for en/pt, CER for zh).

uv run python scripts/m0/asr_score.py --run RUN_ID --reference <ws>/corpus/refs/en_01.yaml
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from common import M0Context

from babelith.asr.schema import ASRResult, ASRSegment
from babelith.bench.asr_scoring import hyp_text_in_window, load_reference
from babelith.bench.records import RunRecord
from babelith.quality.text_metrics import error_rate
from babelith.util.hashing import config_hash


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--reference", required=True)
    a = ap.parse_args(argv)

    ctx = M0Context.load()
    out = ctx.out_dir(a.run)
    meta = json.loads((out / "run_meta.json").read_text("utf-8"))
    asr = ASRResult.model_validate_json((out / "asr.json").read_text("utf-8"))
    offset = int(meta["offset_ms"])
    segs = [
        ASRSegment(start_ms=s.start_ms + offset, end_ms=s.end_ms + offset, text=s.text, words=None)
        for s in asr.segments
    ]
    locale = meta["locale"]
    windows = [
        w
        for w in load_reference(Path(a.reference))
        if w.start_ms >= offset and w.end_ms <= offset + int(meta["duration_ms"])
    ]
    per_window: list[float] = []
    refs: list[str] = []
    hyps: list[str] = []
    metric = "cer" if locale.lower().startswith("zh") else "wer"
    for w in windows:
        hyp = hyp_text_in_window(segs, w.start_ms, w.end_ms)
        metric, value = error_rate(w.text, hyp, locale)
        per_window.append(value)
        refs.append(w.text)
        hyps.append(hyp)
    joiner = "" if locale.lower().startswith("zh") else " "
    aggregate = error_rate(joiner.join(refs), joiner.join(hyps), locale)[1] if refs else None
    fields = ("cold_start_s", "wall_s", "rtf", "peak_vram_mb", "peak_ram_mb", "disk_peak_bytes")
    reasons: dict[str, str] = dict.fromkeys(fields, "estágio de pontuação, sem runtime")
    if aggregate is None:
        reasons[metric] = "nenhuma janela de referência dentro do trecho transcrito"
    record = RunRecord(
        run_id=a.run,
        corpus_hash=ctx.corpus_hash(),
        sample_id=meta["sample_id"],
        duration_s=meta["duration_ms"] / 1000,
        locale=locale,
        stage="asr_score",
        engine_id=meta["engine_id"],
        model_revision=meta["model_revision"],
        config_hash=config_hash({"reference": a.reference, "metric": metric}),
        cold_start_s=None,
        wall_s=None,
        rtf=None,
        peak_vram_mb=None,
        peak_ram_mb=None,
        disk_peak_bytes=None,
        metrics={
            metric: aggregate,
            f"{metric}_window_mean": sum(per_window) / len(per_window) if per_window else None,
            "n_windows": len(windows),
        },
        na_reasons=reasons | ({f"{metric}_window_mean": "sem janelas"} if not per_window else {}),
    )
    ctx.append(record)
    print(f"{metric}={aggregate} windows={len(windows)}")


if __name__ == "__main__":
    main()
