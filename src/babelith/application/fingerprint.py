"""Task fingerprints (spec §8.3): SHA-256 of canonical JSON of everything that shapes the output."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from babelith.engines.contracts import EngineDescriptor
from babelith.util.canonical import canonical_json
from babelith.util.hashing import sha256_hex


def task_fingerprint(
    stage: str,
    engine: EngineDescriptor,
    input_hashes: Mapping[str, str],
    params: Mapping[str, Any],
    schema: int = 1,
) -> str:
    return sha256_hex(
        canonical_json(
            {
                "schema": schema,
                "stage": stage,
                "engine_id": engine.engine_id,
                "engine_version": engine.engine_version,
                "model_id": engine.model_id,
                "model_revision": engine.model_revision,
                "inputs": dict(input_hashes),
                "params": dict(params),
            }
        )
    )
