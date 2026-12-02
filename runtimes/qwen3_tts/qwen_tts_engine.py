"""Persistent Qwen3-TTS runtime (ADR 0006 §5): Base model, voice cloning from a reference.

Loads the model once (bf16 on cuda:0), caches the clone prompt per reference hash and serves
``tts`` requests until ``shutdown``. Qwen3-TTS has no duration control: ``target_ms`` is ignored
with a warning (``tts_core``). The Base model needs a reference voice.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))

import rt_protocol  # noqa: E402

rt_protocol.isolate_channel()  # before any AI import: libraries may print to stdout

import soundfile as sf  # noqa: E402
import torch  # noqa: E402
import tts_core  # noqa: E402
from qwen_tts import Qwen3TTSModel  # noqa: E402

Failure = rt_protocol.EngineFailure
DEVICE = "cuda:0"
LANGUAGE = "Portuguese"


class QwenBackend:
    supports_duration_control = False

    def __init__(self, model: Any) -> None:
        self.model = model

    def configure(self, params: dict[str, Any]) -> None:
        return None

    def clone_prompt(self, wav: str, text: str) -> Any:
        return self.model.create_voice_clone_prompt(ref_audio=wav, ref_text=text or None)

    def synthesize(
        self, text: str, prompt: Any, target_ms: int | None, seed: int, path: Path
    ) -> int:
        if prompt is None:
            raise Failure("INVALID_INPUT", "o Qwen3-TTS Base precisa de uma voz de referência")
        torch.manual_seed(seed)
        with torch.no_grad():
            wavs, sr = self.model.generate_voice_clone(
                text=text, language=LANGUAGE, voice_clone_prompt=prompt
            )
        sf.write(str(path), wavs[0], int(sr), subtype="PCM_16")
        return int(sr)

    def is_oom(self, e: BaseException) -> bool:
        return isinstance(e, torch.cuda.OutOfMemoryError) or "out of memory" in str(e).lower()

    def free(self) -> None:
        torch.cuda.empty_cache()


class QwenTTSEngine:
    def __init__(self) -> None:
        self.core: tts_core.TTSCore | None = None

    def load(self, payload: dict[str, Any]) -> dict[str, Any]:
        model_path = str(payload.get("model_path") or "")
        if not model_path or not (Path(model_path) / "config.json").is_file():
            raise Failure("MODEL_NOT_INSTALLED", f"pesos ausentes em {model_path or '<vazio>'}")
        if not torch.cuda.is_available():
            raise Failure("ENGINE_INCOMPATIBLE", "CUDA indisponível para o Qwen3-TTS")
        dtype = getattr(torch, str(payload.get("dtype") or "bfloat16"))
        t0 = time.perf_counter()
        try:
            model = Qwen3TTSModel.from_pretrained(model_path, device_map=DEVICE, dtype=dtype)
        except Exception as e:  # noqa: BLE001 - classify for the supervisor
            if "out of memory" in str(e).lower():
                raise Failure("OOM", "sem memória ao carregar o Qwen3-TTS") from None
            raise Failure("ENGINE_INCOMPATIBLE", f"falha ao carregar: {type(e).__name__}") from None
        meta = {
            "engine_id": "qwen3_tts", "model_id": payload.get("model_id") or "qwen3_tts",
            "model_revision": payload.get("model_revision") or "unknown", "device": DEVICE,
            "load_s": round(time.perf_counter() - t0, 3),
            "vram_mb": round(torch.cuda.max_memory_allocated() / 2**20),
        }  # fmt: skip
        self.core = tts_core.TTSCore(QwenBackend(model), meta)
        return dict(meta)

    def handle(self, payload: dict[str, Any], progress: Any) -> dict[str, Any]:
        if self.core is None:
            raise Failure("INVALID_INPUT", "modelo não carregado")
        return self.core.handle(payload, progress)


if __name__ == "__main__":
    raise SystemExit(rt_protocol.serve(QwenTTSEngine()))
