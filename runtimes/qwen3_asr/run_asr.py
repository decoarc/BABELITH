"""Qwen3-ASR runtime (qwen-asr, transformers backend). Same ASRResult contract as faster_whisper.

Without the ForcedAligner (out of M0 scope) the model returns text only, so audio is cut into
fixed windows (default 30 s) and each window becomes one segment: timing_granularity="segment"
at window resolution. Good enough for text-accuracy comparison, not for subtitles.
"""

import sys
import wave
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))

import rt_common  # noqa: E402

req_path, out_path = rt_common.parse_args()
rt_common.protect_stdout()

import importlib.metadata  # noqa: E402

import numpy as np  # noqa: E402
import torch  # noqa: E402
from qwen_asr import Qwen3ASRModel  # noqa: E402

LANG_NAMES = {"zh": "Chinese", "en": "English", "pt": "Portuguese"}
SR = 16000

req = rt_common.read_request(req_path)
params: dict[str, Any] = dict(req.get("params") or {})
window_s = float(params.get("window_s", 30.0))
batch = int(params.get("max_inference_batch_size", 8))
max_new_tokens = int(params.get("max_new_tokens", 512))

with wave.open(req["audio_path"], "rb") as w:
    if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (SR, 1, 2):
        raise ValueError("esperado WAV 16 kHz mono PCM16")
    audio = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
duration_ms = round(len(audio) / SR * 1000)

with rt_common.Stopwatch() as load_sw:
    model = Qwen3ASRModel.from_pretrained(
        req["model_path"],
        dtype=torch.bfloat16,
        device_map="cuda:0",
        max_inference_batch_size=batch,
        max_new_tokens=max_new_tokens,
    )

step = int(window_s * SR)
starts = list(range(0, len(audio), step))
lang = req.get("language")
language = LANG_NAMES.get(lang.split("-")[0]) if lang else None
segments: list[dict[str, Any]] = []
detected: list[str] = []
with rt_common.Stopwatch() as infer_sw:
    for i in range(0, len(starts), batch):
        group = starts[i : i + batch]
        inputs = [(audio[s : s + step], SR) for s in group]
        results = model.transcribe(
            audio=inputs, language=[language] * len(inputs) if language else None
        )
        for s, r in zip(group, results, strict=True):
            end = min(len(audio), s + step)
            detected.append(str(r.language))
            segments.append(
                {
                    "start_ms": round(s / SR * 1000),
                    "end_ms": min(duration_ms, round(end / SR * 1000)),
                    "text": r.text,
                    "avg_logprob": None,
                    "compression_ratio": None,
                    "no_speech_prob": None,
                    "words": None,
                }
            )
        print(f"[qwen3_asr] {min(i + batch, len(starts))}/{len(starts)}", file=sys.stderr)

rt_common.write_result(
    out_path,
    {
        "schema_version": 1,
        "engine_id": "qwen3_asr",
        "engine_version": importlib.metadata.version("qwen-asr"),
        "model_id": req.get("model_id", Path(req["model_path"]).name),
        "model_revision": req.get("model_revision", "unknown"),
        "device": "cuda:0",
        "compute_type": "bfloat16",
        "params": {
            "window_s": window_s,
            "max_inference_batch_size": batch,
            "max_new_tokens": max_new_tokens,
        },  # fmt: skip
        "language_detected": max(set(detected), key=detected.count) if detected else None,
        "language_probability": None,
        "audio_duration_ms": duration_ms,
        "timing_granularity": "segment",
        "load_s": load_sw.elapsed_s,
        "infer_s": infer_sw.elapsed_s,
        "segments": segments,
    },
)
