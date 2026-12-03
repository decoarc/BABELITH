"""Per-utterance TTS take cache (ADR 0006 §5): ``<cache>/tts/<k[:2]>/<k>.wav`` + ``.json``.

The key hashes everything that shapes the audio, so an unchanged utterance is never synthesized
again (edits, kills, re-runs). The sidecar records the file size: a truncated or foreign file
is a miss. Writes are temp + rename; a ``.partial`` leftover is never read.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from babelith.dub.cache import cache_key

TTS_CACHE_VERSION = 1


def tts_cache_key(
    *, dub_text: str, target_ms: int | None, voice_sha: str | None, engine_id: str,
    model_revision: str, params: Mapping[str, Any], seed: int,
) -> str:  # fmt: skip
    return cache_key({
        "v": TTS_CACHE_VERSION, "text": dub_text, "target_ms": target_ms, "voice": voice_sha,
        "engine": engine_id, "revision": model_revision, "params": dict(params), "seed": seed,
    })  # fmt: skip


@dataclass(frozen=True)
class CachedTake:
    path: Path
    duration_ms: int
    sample_rate: int
    meta: dict[str, Any] = field(default_factory=dict[str, Any])


class TTSCache:
    def __init__(self, cache_root: Path, name: str = "tts") -> None:
        """``name`` picks the cache (``tts`` takes, ``fit`` fitted takes): own dir and staging."""
        self.dir = cache_root / name

    @property
    def staging_dir(self) -> Path:
        """Where runtimes write finished takes (``<key>.wav``, temp + rename) before the core
        measures and caches them: survives kills, never read as a cache hit."""
        return self.dir / "staging"

    def _paths(self, key: str) -> tuple[Path, Path]:
        if len(key) != 64 or not all(c in "0123456789abcdef" for c in key):
            raise ValueError("chave de cache inválida")
        base = self.dir / key[:2]
        return base / f"{key}.wav", base / f"{key}.json"

    def get(self, key: str) -> CachedTake | None:
        wav, meta = self._paths(key)
        try:
            data: dict[str, Any] = json.loads(meta.read_text("utf-8"))
            if wav.stat().st_size != int(data["size"]):
                return None
            return CachedTake(
                wav,
                int(data["duration_ms"]),
                int(data["sample_rate"]),
                dict(data.get("meta") or {}),
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def put(
        self, key: str, src: Path, *, duration_ms: int, sample_rate: int,
        meta: dict[str, Any] | None = None,
    ) -> CachedTake:  # fmt: skip
        wav, sidecar = self._paths(key)
        wav.parent.mkdir(parents=True, exist_ok=True)
        tmp = wav.with_name(f"{wav.name}.{os.getpid()}.partial")
        shutil.copyfile(src, tmp)
        os.replace(tmp, wav)
        info = {"size": wav.stat().st_size, "duration_ms": duration_ms,
                "sample_rate": sample_rate, "meta": meta or {}}  # fmt: skip
        tmp_meta = sidecar.with_name(f"{sidecar.name}.{os.getpid()}.partial")
        tmp_meta.write_text(json.dumps(info), encoding="utf-8")
        os.replace(tmp_meta, sidecar)
        return CachedTake(wav, duration_ms, sample_rate, meta or {})
