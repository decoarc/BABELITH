"""faster-whisper ASR runtime. Request -> ASRResult JSON (validated by the core).

Request: {"audio_path", "model_path", "language": str|None, "model_id", "model_revision",
          "params": {compute_type, batch_size, vad_filter, condition_on_previous_text,
                     word_timestamps, batched, beam_size, ...}}
Unknown params are passed through to ``transcribe``.
"""

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rt_common  # noqa: E402

req_path, out_path = rt_common.parse_args()
rt_common.protect_stdout()

import _cuda_dlls  # noqa: E402

_cuda_dlls.register()

import wave  # noqa: E402

import numpy as np  # noqa: E402
from faster_whisper import BatchedInferencePipeline, WhisperModel  # noqa: E402
from faster_whisper import __version__ as fw_version  # noqa: E402


def read_pcm16_wav(path: str) -> "np.ndarray":
    """The core always hands over 16 kHz mono PCM16 WAV; read it without PyAV.

    (faster-whisper 1.2.1's decode_audio passes ``metadata_errors`` to PyAV, which recent
    PyAV versions reject.)
    """
    with wave.open(path, "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
            raise ValueError(
                f"esperado WAV 16 kHz mono PCM16, recebido "
                f"{w.getframerate()} Hz, {w.getnchannels()} canais, {8 * w.getsampwidth()} bits"
            )
        data = w.readframes(w.getnframes())
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


req = rt_common.read_request(req_path)
params: dict[str, Any] = dict(req.get("params") or {})
compute_type = params.pop("compute_type", "int8_float16")
device = params.pop("device", "cuda")
batched = bool(params.pop("batched", False))
batch_size = int(params.pop("batch_size", 8))
word_timestamps = bool(params.get("word_timestamps", False))

with rt_common.Stopwatch() as load_sw:
    model = WhisperModel(req["model_path"], device=device, compute_type=compute_type)
    pipeline = BatchedInferencePipeline(model=model) if batched else None

audio = read_pcm16_wav(req["audio_path"])
duration_ms = round(len(audio) / 16000 * 1000)

segments_out: list[dict[str, Any]] = []
with rt_common.Stopwatch() as infer_sw:
    if pipeline is not None:
        segments, info = pipeline.transcribe(
            audio, language=req.get("language"), batch_size=batch_size, **params
        )
    else:
        segments, info = model.transcribe(audio, language=req.get("language"), **params)
    for s in segments:
        start_ms = max(0, round(s.start * 1000))
        end_ms = min(duration_ms, max(start_ms, round(s.end * 1000)))
        start_ms = min(start_ms, end_ms)
        words = None
        if word_timestamps and s.words:
            words = []
            for w in s.words:
                ws = min(max(0, round(w.start * 1000)), duration_ms)
                we = min(max(ws, round(w.end * 1000)), duration_ms)
                words.append(
                    {"start_ms": ws, "end_ms": we, "word": w.word, "probability": w.probability}
                )
        segments_out.append(
            {
                "start_ms": start_ms,
                "end_ms": end_ms,
                "text": s.text,
                "avg_logprob": s.avg_logprob,
                "compression_ratio": s.compression_ratio,
                "no_speech_prob": s.no_speech_prob,
                "words": words,
            }
        )
segments_out.sort(key=lambda d: d["start_ms"])

rt_common.write_result(
    out_path,
    {
        "schema_version": 1,
        "engine_id": "faster_whisper",
        "engine_version": fw_version,
        "model_id": req.get("model_id", Path(req["model_path"]).name),
        "model_revision": req.get("model_revision", "unknown"),
        "device": device,
        "compute_type": compute_type,
        "params": {
            **params,
            "batched": batched,
            "batch_size": batch_size if batched else None,
        },
        "language_detected": info.language,
        "language_probability": info.language_probability,
        "audio_duration_ms": duration_ms,
        "timing_granularity": "word" if word_timestamps else "segment",
        "load_s": load_sw.elapsed_s,
        "infer_s": infer_sw.elapsed_s,
        "segments": segments_out,
    },
)
