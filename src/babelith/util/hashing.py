"""SHA-256 helpers."""

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from babelith.util.canonical import canonical_json


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def config_hash(config: Mapping[str, Any]) -> str:
    return sha256_hex(canonical_json(dict(config)))


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()
