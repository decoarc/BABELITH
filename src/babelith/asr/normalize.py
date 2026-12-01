"""Conservative transcript normalization (spec §5.2): ``text_raw`` is always kept as-is.

Only Unicode NFC, whitespace and the Chinese script are touched; numbers and punctuation
are left alone.
"""

from __future__ import annotations

import re
import unicodedata
from functools import cache
from typing import Any

_SPACES = re.compile(r"\s+")


@cache
def _opencc(config: str) -> Any:
    from opencc import OpenCC  # pyright: ignore[reportMissingTypeStubs]

    return OpenCC(config)  # pyright: ignore[reportUnknownVariableType]


def _zh_config(locale: str) -> str | None:
    tag = locale.lower()
    if not tag.startswith("zh"):
        return None
    if "tw" in tag:
        return "s2tw"
    if "hk" in tag or "mo" in tag:
        return "s2hk"
    if "hant" in tag:
        return "s2t"
    return "t2s"  # zh, zh-CN, zh-SG, zh-Hans


def normalize_text(text: str, locale: str) -> str:
    out = _SPACES.sub(" ", unicodedata.normalize("NFC", text)).strip()
    config = _zh_config(locale)
    if config is not None and out:
        converted: str = _opencc(config).convert(out)
        out = converted
    return out
