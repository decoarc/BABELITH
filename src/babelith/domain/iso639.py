"""ISO 639-2 codes for MKV track languages, from a BCP-47 tag's primary subtag."""

from __future__ import annotations

_MAP = {"en": "eng", "zh": "chi", "pt": "por"}


def iso639_2(bcp47: str) -> str:
    return _MAP.get(bcp47.split("-")[0].strip().lower(), "und")
