"""M0 TTS comparison (spec §12.5 step 5): same utterances, measured duration and audio QA.

uv run python scripts/m0/tts_compare.py --adaptation <run>/adaptation_*.json \
    --engines omnivoice,qwen3_tts --voice <ws>/voices/<id>/voice.yaml --n 40 --long-seq 60
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf  # pyright: ignore[reportMissingTypeStubs]
import yaml
from common import M0Context, run_stage

from babelith.adaptation.budget import estimate_ms
from babelith.adaptation.speech import count_syllables_pt
from babelith.audio.qa import analyze_wav

ENGINES = {
    "omnivoice": ("omnivoice", "omnivoice"),
    "qwen3_tts": ("qwen3_tts", "qwen3-tts-1.7b-base"),
}


def pick(units: list[dict[str, Any]], n: int, long_seq: int) -> list[dict[str, Any]]:
    spoken = [u for u in units if u.get("dub_text", "").strip()]
    head = spoken[:n]
    seq = spoken[n : n + long_seq]
    return head + seq


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--adaptation", required=True)
    ap.add_argument("--engines", default="omnivoice,qwen3_tts")
    ap.add_argument("--voice", required=True)
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--long-seq", type=int, default=60)
    ap.add_argument("--rate", type=float, default=5.5)
    a = ap.parse_args(argv)

    ctx = M0Context.load()
    ad_path = Path(a.adaptation)
    ad = json.loads(ad_path.read_text("utf-8"))
    run_dir = ad_path.parent
    run_id = run_dir.name
    meta = json.loads((run_dir / "run_meta.json").read_text("utf-8"))
    sample = ctx.corpus.get(meta["sample_id"])
    voice = yaml.safe_load(Path(a.voice).read_text("utf-8"))
    chosen = pick(ad["units"], a.n, a.long_seq)
    summary: dict[str, Any] = {}

    for eng in a.engines.split(","):
        runtime, model = ENGINES[eng]
        model_dir = ctx.workspace / "models" / model
        rev = (model_dir / ".revision").read_text("utf-8").strip()
        wav_dir = run_dir / f"tts_{eng}"
        request = {
            "model_path": str(model_dir),
            "model_id": model,
            "model_revision": rev,
            "locale": "pt-BR",
            "seed": 1234,
            "out_dir": str(wav_dir),
            "voice": {
                "preset": voice.get("preset"),
                "reference_wav": voice["reference_wav"],
                "reference_text": voice["reference_text"],
            },  # fmt: skip
            "params": {"num_step": 32, "use_target_ms": True},
            "items": [
                {"id": u["id"], "text": u["dub_text"], "target_ms": u["budget_ms"]} for u in chosen
            ],  # fmt: skip
        }
        dur_s = sum(u["window_ms"] for u in chosen) / 1000
        out, record = run_stage(
            ctx, "tts", runtime, "run_tts.py", request, sample, f"{eng}:{model}", rev,
            {"voice": voice["id"], "params": request["params"], "n": len(chosen)},
            run_id=run_id, duration_s=dur_s,
        )  # fmt: skip
        by_id = {u["id"]: u for u in chosen}
        rates: list[float] = []
        est_err: list[float] = []
        tgt_err: list[float] = []
        clipped = 0
        silence: list[float] = []
        per_item: list[dict[str, Any]] = []
        for it in out["items"]:
            u = by_id[it["id"]]
            st = analyze_wav(Path(it["wav_path"]))
            syl = count_syllables_pt(u["dub_text"])
            dur = st.duration_ms
            speech_ms = dur * (1 - st.silence_ratio)
            if speech_ms > 0:
                rates.append(syl / (speech_ms / 1000))
            est_err.append(abs(estimate_ms(u["dub_text"], a.rate) - dur) / max(1, dur))
            tgt_err.append(abs(dur - u["budget_ms"]) / max(1, u["budget_ms"]))
            clipped += st.clipped_ratio > 0.001
            silence.append(st.silence_ratio)
            per_item.append({"id": it["id"], "duration_ms": dur, "budget_ms": u["budget_ms"],
                             "syllables": syl, "clipped_ratio": st.clipped_ratio,
                             "silence_ratio": st.silence_ratio})  # fmt: skip
        # long consecutive sequence concatenated for the consistency listening test
        seq_ids = [u["id"] for u in chosen[a.n :]]
        if seq_ids:
            parts = []
            sr = 24000
            for sid in seq_ids:
                wav = next(i["wav_path"] for i in out["items"] if i["id"] == sid)
                data, sr = sf.read(wav, dtype="float32")
                parts += [data, np.zeros(int(0.3 * sr), dtype=np.float32)]
            sf.write(str(run_dir / f"tts_{eng}_long_seq.wav"), np.concatenate(parts), sr)
        metrics: dict[str, float | int | str | None] = {
            "n_items": len(out["items"]),
            "supports_duration_control": str(out.get("supports_duration_control")),
            "rate_mean_sps": statistics.mean(rates) if rates else None,
            "rate_std_sps": statistics.pstdev(rates) if len(rates) > 1 else None,
            "estimate_err_mean": statistics.mean(est_err) if est_err else None,
            "target_err_mean": statistics.mean(tgt_err) if tgt_err else None,
            "n_clipped": clipped,
            "silence_ratio_mean": statistics.mean(silence) if silence else None,
            "warnings": "; ".join(out.get("warnings") or []),
        }
        reasons = dict(record.na_reasons)
        for k, v in metrics.items():
            if v is None:
                reasons[k] = "sem itens suficientes"
        record = record.model_copy(update={"metrics": metrics, "na_reasons": reasons})
        ctx.append(record)
        (run_dir / f"tts_{eng}.json").write_text(
            json.dumps({"engine": eng, "metrics": metrics, "items": per_item}, indent=1), "utf-8"
        )
        summary[eng] = {"rtf": record.rtf, "vram": record.peak_vram_mb, **metrics}
        print(eng, json.dumps(summary[eng], ensure_ascii=False))


if __name__ == "__main__":
    main()
