"""Persistent OmniVoice TTS runtime (ADR 0006 §5). Weights CC-BY-NC: personal use only.

Loads the model once (fp16 on cuda:0), caches the voice-clone prompt per reference hash and
serves ``tts`` requests until ``shutdown``. ``duration = target_ms / 1000`` is passed only when
the core sends ``target_ms``. The core measures every take; this runtime reports no duration.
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
from omnivoice import OmniVoice  # noqa: E402

Failure = rt_protocol.EngineFailure
SR = 24_000
DEVICE = "cuda:0"


class OmniBackend:
    supports_duration_control = True

    def __init__(self, model: Any) -> None:
        self.model = model
        self.num_step = 32
        self.speed: float | None = None

    def configure(self, params: dict[str, Any]) -> None:
        self.num_step = int(params.get("num_step", 32))
        speed = params.get("speed")
        self.speed = float(speed) if speed is not None else None

    def clone_prompt(self, wav: str, text: str) -> Any:
        return self.model.create_voice_clone_prompt(ref_audio=wav, ref_text=text or None)

    def synthesize(
        self, text: str, prompt: Any, target_ms: int | None, seed: int, path: Path
    ) -> int:
        torch.manual_seed(seed)
        kw: dict[str, Any] = {"text": text, "num_step": self.num_step, "language": "pt"}
        if prompt is not None:
            kw["voice_clone_prompt"] = prompt
        if target_ms:
            kw["duration"] = target_ms / 1000
        elif self.speed is not None:
            kw["speed"] = self.speed
        with torch.no_grad():
            audio = self.model.generate(**kw)[0]
        sf.write(str(path), audio, SR, subtype="PCM_16")
        return SR

    def is_oom(self, e: BaseException) -> bool:
        return isinstance(e, torch.cuda.OutOfMemoryError) or "out of memory" in str(e).lower()

    def free(self) -> None:
        torch.cuda.empty_cache()


class OmniEngine:
    def __init__(self) -> None:
        self.core: tts_core.TTSCore | None = None

    def load(self, payload: dict[str, Any]) -> dict[str, Any]:
        model_path = str(payload.get("model_path") or "")
        if not model_path or not (Path(model_path) / "config.json").is_file():
            raise Failure("MODEL_NOT_INSTALLED", f"pesos ausentes em {model_path or '<vazio>'}")
        if not torch.cuda.is_available():
            raise Failure("ENGINE_INCOMPATIBLE", "CUDA indisponível para o OmniVoice")
        dtype = getattr(torch, str(payload.get("dtype") or "float16"))
        t0 = time.perf_counter()
        try:
            model = OmniVoice.from_pretrained(model_path, device_map=DEVICE, dtype=dtype)
        except Exception as e:  # noqa: BLE001 - classify for the supervisor
            if "out of memory" in str(e).lower():
                raise Failure("OOM", "sem memória ao carregar o OmniVoice") from None
            raise Failure("ENGINE_INCOMPATIBLE", f"falha ao carregar: {type(e).__name__}") from None
        meta = {
            "engine_id": "omnivoice", "model_id": payload.get("model_id") or "omnivoice",
            "model_revision": payload.get("model_revision") or "unknown", "device": DEVICE,
            "load_s": round(time.perf_counter() - t0, 3),
            "vram_mb": round(torch.cuda.max_memory_allocated() / 2**20),
        }  # fmt: skip
        self.core = tts_core.TTSCore(OmniBackend(model), meta)
        return dict(meta)

    def handle(self, payload: dict[str, Any], progress: Any) -> dict[str, Any]:
        if self.core is None:
            raise Failure("INVALID_INPUT", "modelo não carregado")
        return self.core.handle(payload, progress)


if __name__ == "__main__":
    raise SystemExit(rt_protocol.serve(OmniEngine()))
