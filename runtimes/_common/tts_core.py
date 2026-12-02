"""Shared request handling of the persistent TTS runtimes (ADR 0006 §5). Stdlib only.

The engine supplies a small backend (clone prompt, one synthesis to a WAV, OOM test, cache
free); this module validates ``tts`` requests, caches the clone prompt per reference hash,
seeds every item (``seed + n``; the core already adds the attempt), honours ``target_ms`` only
with duration control, and maps failures. Error messages never contain lesson text.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import rt_protocol

Failure = rt_protocol.EngineFailure
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


class TTSBackend(Protocol):
    supports_duration_control: bool

    def clone_prompt(self, wav: str, text: str) -> Any: ...

    def synthesize(
        self, text: str, prompt: Any, target_ms: int | None, seed: int, path: Path
    ) -> int: ...  # returns the sample rate written

    def configure(self, params: dict[str, Any]) -> None: ...  # per-request engine params

    def is_oom(self, e: BaseException) -> bool: ...

    def free(self) -> None: ...


def _write(out: Path, data: dict[str, Any]) -> None:
    tmp = out.with_name(out.name + ".partial")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out)


def _validate(payload: dict[str, Any]) -> list[dict[str, Any]]:
    if payload.get("kind") != "tts":
        raise Failure("INVALID_INPUT", f"pedido não suportado: {payload.get('kind')!r}")
    items: list[dict[str, Any]] = list(payload.get("items") or [])
    if not items or not payload.get("out_dir") or not payload.get("output_path"):
        raise Failure("INVALID_INPUT", "pedido de TTS sem itens ou sem destino")
    seen: set[str] = set()
    for it in items:
        iid = str(it.get("id") or "")
        if not _SAFE_ID.match(iid) or ".." in iid or iid in seen:
            raise Failure("INVALID_INPUT", "id de item inválido ou repetido")
        if not str(it.get("text") or "").strip():
            raise Failure("INVALID_INPUT", f"item sem texto: {iid}")
        stem = str(it.get("file") or iid)
        if not _SAFE_ID.match(stem) or ".." in stem:
            raise Failure("INVALID_INPUT", f"nome de arquivo inválido: {iid}")
        seen.add(iid)
    return items


class TTSCore:
    def __init__(self, backend: TTSBackend, meta: dict[str, Any]) -> None:
        self.backend = backend
        self.meta = meta
        self._prompts: dict[str, Any] = {}

    def _prompt(self, voice: dict[str, Any]) -> Any:
        wav, sha = voice.get("reference_wav"), voice.get("reference_sha256")
        if not wav:
            return None
        key = str(sha or wav)
        if key not in self._prompts:
            text = str(voice.get("reference_text") or "")
            self._prompts[key] = self.backend.clone_prompt(str(wav), text)
        return self._prompts[key]

    def handle(
        self, payload: dict[str, Any], progress: Callable[[float, str], None]
    ) -> dict[str, Any]:
        items = _validate(payload)
        out_dir = Path(str(payload["out_dir"]))
        out_dir.mkdir(parents=True, exist_ok=True)
        seed = int(payload.get("seed", 0))
        warnings: list[str] = []
        voice: dict[str, Any] = dict(payload.get("voice") or {})
        dc = bool(self.backend.supports_duration_control)
        if not dc and any(it.get("target_ms") for it in items):
            warnings.append("target_ms ignorado: a engine não tem controle de duração")
        out_items: list[dict[str, Any]] = []
        t0 = time.perf_counter()
        try:
            self.backend.configure(dict(payload.get("params") or {}))
            prompt = self._prompt(voice)
            if prompt is None and voice.get("id") not in (None, "none"):
                warnings.append("voz sem referência")
            for n, it in enumerate(items):
                wav = out_dir / f"{it.get('file') or it['id']}.wav"
                tmp = wav.with_name(f"{wav.stem}.{os.getpid()}.partial.wav")
                target = int(it["target_ms"]) if dc and it.get("target_ms") else None
                try:
                    sr = self.backend.synthesize(str(it["text"]), prompt, target, seed + n, tmp)
                    os.replace(tmp, wav)  # a take is complete or absent, never partial
                except Failure:
                    raise
                except Exception as e:  # noqa: BLE001 - one bad item must not sink the batch
                    tmp.unlink(missing_ok=True)
                    if self.backend.is_oom(e):
                        raise
                    warnings.append(f"item {it['id']} falhou: {type(e).__name__}")
                    continue
                out_items.append({"id": str(it["id"]), "wav_path": str(wav), "sample_rate": sr})
                progress((n + 1) / len(items), "tts")
        except Failure:
            raise
        except Exception as e:  # noqa: BLE001 - classify for the supervisor
            if self.backend.is_oom(e):
                self.backend.free()
                raise Failure("OOM", "CUDA sem memória durante a síntese") from None
            raise Failure("UNKNOWN", f"{type(e).__name__} na síntese") from None
        result = {
            "schema_version": 1, "engine_id": self.meta.get("engine_id", ""),
            "model_id": self.meta.get("model_id", ""),
            "model_revision": self.meta.get("model_revision", ""),
            "supports_duration_control": dc, "load_s": float(self.meta.get("load_s") or 0.0),
            "infer_s": round(time.perf_counter() - t0, 3), "items": out_items,
            "warnings": warnings, "synthesized": len(out_items),
        }  # fmt: skip
        _write(Path(str(payload["output_path"])), result)
        return {"output_path": str(payload["output_path"]), "items": len(out_items)}
