"""WER/CER with locale-aware normalization (zh: Traditional folded to Simplified)."""

import unicodedata
from functools import cache
from typing import Any, Literal

import jiwer  # pyright: ignore[reportMissingTypeStubs]


def _is_zh(locale: str) -> bool:
    return locale.lower().startswith("zh")


@cache
def _t2s() -> Any:
    from opencc import OpenCC  # pyright: ignore[reportMissingTypeStubs]

    return OpenCC("t2s")  # pyright: ignore[reportUnknownVariableType]


def normalize_text(text: str, locale: str) -> str:
    norm = unicodedata.normalize("NFKC", text).lower()
    norm = "".join(" " if unicodedata.category(c).startswith("P") else c for c in norm)
    if _is_zh(locale):
        converted: str = _t2s().convert(norm)
        return "".join(converted.split())
    return " ".join(norm.split())


def _pair(ref: str, hyp: str, locale: str) -> tuple[str, str]:
    r = normalize_text(ref, locale)
    if not r:
        raise ValueError("referência vazia após normalização")
    return r, normalize_text(hyp, locale)


def wer(ref: str, hyp: str, locale: str) -> float:
    r, h = _pair(ref, hyp, locale)
    return float(jiwer.wer(r, h))  # pyright: ignore[reportUnknownMemberType]


def cer(ref: str, hyp: str, locale: str) -> float:
    r, h = _pair(ref, hyp, locale)
    return float(jiwer.cer(r, h))  # pyright: ignore[reportUnknownMemberType]


def error_rate(ref: str, hyp: str, locale: str) -> tuple[Literal["wer", "cer"], float]:
    if _is_zh(locale):
        return "cer", cer(ref, hyp, locale)
    return "wer", wer(ref, hyp, locale)
