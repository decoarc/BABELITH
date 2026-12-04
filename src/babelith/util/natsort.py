"""Natural sort key for lesson file names (ADR 0008 §2): ``02`` before ``10``, case-insensitive,
NFC/NFD-insensitive, and a total order (the raw string breaks ties)."""

from __future__ import annotations

import re
import unicodedata

_DIGITS = re.compile(r"(\d+)")

type NaturalKey = tuple[tuple[tuple[int, int | str], ...], str]


def natural_key(name: str) -> NaturalKey:
    norm = unicodedata.normalize("NFC", name).casefold()
    parts: list[tuple[int, int | str]] = []
    for i, chunk in enumerate(_DIGITS.split(norm)):
        if not chunk:
            continue
        parts.append((0, int(chunk)) if i % 2 else (1, chunk))
    return tuple(parts), unicodedata.normalize("NFC", name)
