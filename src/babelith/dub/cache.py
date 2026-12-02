"""Per-utterance content-addressed caches (ADR 0006 §5–6).

A batch that re-runs (after an edit or a kill) reuses every utterance whose inputs did not
change: adaptation results (JSON) and TTS takes (WAV + JSON sidecar). Writes are temp + rename,
so a partial file is never returned.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from babelith.util.canonical import canonical_json
from babelith.util.hashing import sha256_hex


def cache_key(fields: Mapping[str, Any]) -> str:
    return sha256_hex(canonical_json(dict(fields)))


class JsonCache:
    def __init__(self, root: Path, kind: str) -> None:
        self.dir = root / kind

    def _path(self, key: str) -> Path:
        if len(key) != 64 or not all(c in "0123456789abcdef" for c in key):
            raise ValueError("chave de cache inválida")
        return self.dir / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        try:
            data: Any = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None  # pyright: ignore[reportUnknownVariableType]

    def put(self, key: str, data: Mapping[str, Any]) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.partial")
        tmp.write_text(json.dumps(dict(data), ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
