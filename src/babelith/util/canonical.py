"""Canonical JSON serialization used for hashing."""

import json
from typing import Any


def canonical_json(obj: Any) -> bytes:
    """Serialize with sorted keys, no whitespace, UTF-8 and non-ASCII kept verbatim."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
