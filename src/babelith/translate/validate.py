"""Per-unit validation of a model translation (spec §5.3, ADR 0005 §4). Pure functions.

Retry codes (the output is not a usable translation): EMPTY, WRONG_SCRIPT, LENGTH_RATIO,
EXPLANATION. Warning codes (kept, flagged for review): NUMBER_MISSING, NUMBER_ADDED,
GLOSSARY_MISSING. ``detail`` carries codes, numbers and glossary terms, never lesson text.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from babelith.glossary import Glossary
from babelith.quality.checks import check_translation

RETRY_CODES = (
    "EMPTY", "WRONG_SCRIPT", "UNTRANSLATED", "LENGTH_RATIO", "DUPLICATED", "EXPLANATION",
)  # fmt: skip
WARNING_CODES = ("NUMBER_MISSING", "NUMBER_ADDED", "GLOSSARY_MISSING")

_CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿가-힯]")
_CJK_LANGS = ("zh", "ja", "ko")
WRONG_SCRIPT_SHARE = 0.2
MIN_SOURCE_CHARS = 5  # denominator floor: very short sources are not penalized
_RATIO_RANGES = {"cjk_source": (0.5, 8.0), "cjk_target": (0.125, 2.0), "default": (0.2, 4.0)}
# a label ending in a colon before the text ("Here is the translation:", "Tradução:", "译文：")
_EXPLANATION = re.compile(
    r"^\s*(?:(?:here\s+is|here's|this\s+is)\s+)?(?:the\s+|a\s+)?"
    r"(?:translation|translated\s+text|tradução|texto\s+traduzido|segue\s+a\s+tradução"
    r"|翻译|译文)\s*[:：]",
    re.IGNORECASE,
)
_TOKEN = re.compile(r"\w+")
MIN_ECHO_WORDS = 3
MIN_ECHO_CJK = 4
MIN_PERIOD = 3  # tokens in the repeated chunk
PERIOD_MATCH = 0.9


@dataclass(frozen=True)
class UnitVerdict:
    ok: bool
    retry: bool
    codes: list[str] = field(default_factory=lambda: [])
    detail: str = ""


def _lang(locale: str) -> str:
    return locale.lower().split("-")[0]


def _chars(text: str) -> int:
    return sum(1 for c in text if not c.isspace())


def _cjk_share(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if _CJK.match(c)) / len(letters)


def _ratio_range(source_locale: str, target_locale: str) -> tuple[float, float]:
    if _lang(source_locale) in _CJK_LANGS:
        return _RATIO_RANGES["cjk_source"]
    if _lang(target_locale) in _CJK_LANGS:
        return _RATIO_RANGES["cjk_target"]
    return _RATIO_RANGES["default"]


def _is_explanation(source: str, translated: str) -> bool:
    if _EXPLANATION.match(translated) and not _EXPLANATION.match(source):
        return True
    return "\n" in translated.strip() and "\n" not in source.strip()


def _tokens(text: str) -> list[str]:
    """Words, with every CJK character as its own token (casefolded)."""
    out: list[str] = []
    for w in _TOKEN.findall(text.casefold()):
        if _CJK.search(w):
            out += [c for c in w]
        else:
            out.append(w)
    return out


def _is_echo(source: str, translated: str) -> bool:
    src = _tokens(source)
    long_enough = (
        sum(1 for t in src if not _CJK.match(t)) >= MIN_ECHO_WORDS
        or sum(1 for t in src if _CJK.match(t)) >= MIN_ECHO_CJK
    )
    return long_enough and src == _tokens(translated)


def _periodic(tokens: list[str]) -> bool:
    """The token sequence is a chunk of ≥ MIN_PERIOD tokens repeated (nearly) ≥ 2 times."""
    n = len(tokens)
    for p in range(MIN_PERIOD, n // 2 + 1):
        same = sum(1 for i in range(n - p) if tokens[i] == tokens[i + p])
        if same / (n - p) >= PERIOD_MATCH:
            return True
    return False


def _is_duplicated(source: str, translated: str) -> bool:
    return _periodic(_tokens(translated)) and not _periodic(_tokens(source))


def validate_unit(
    source: str,
    translated: str | None,
    source_locale: str,
    target_locale: str,
    glossary: Glossary | None,
) -> UnitVerdict:
    if translated is None or not translated.strip():
        return UnitVerdict(False, True, ["EMPTY"], "EMPTY")
    retry: list[str] = []
    details: list[str] = []
    share = _cjk_share(translated)
    cjk_target = _lang(target_locale) in _CJK_LANGS
    if (not cjk_target and share > WRONG_SCRIPT_SHARE) or (
        cjk_target and _lang(source_locale) not in _CJK_LANGS and share < WRONG_SCRIPT_SHARE
    ):
        retry.append("WRONG_SCRIPT")
        details.append(f"WRONG_SCRIPT: {share:.0%} CJK")
    if _is_echo(source, translated):
        retry.append("UNTRANSLATED")
        details.append("UNTRANSLATED")
    lo, hi = _ratio_range(source_locale, target_locale)
    ratio = _chars(translated) / max(_chars(source), MIN_SOURCE_CHARS)
    if not lo <= ratio <= hi:
        retry.append("LENGTH_RATIO")
        details.append(f"LENGTH_RATIO: {ratio:.2f} fora de [{lo}, {hi}]")
    if _is_duplicated(source, translated):
        retry.append("DUPLICATED")
        details.append("DUPLICATED")
    if _is_explanation(source, translated):
        retry.append("EXPLANATION")
        details.append("EXPLANATION")
    if retry:
        return UnitVerdict(False, True, retry, "; ".join(details))
    violations = check_translation(source, translated, glossary)
    codes = list(dict.fromkeys(v.code for v in violations))
    detail = "; ".join(f"{v.code}: {v.detail}" for v in violations)
    return UnitVerdict(True, False, codes, detail)


def validate_batch_ids(request_ids: Sequence[str], result_ids: Sequence[str]) -> list[str]:
    """Problems with the ids a runtime returned: ``missing:<id>``, ``extra:<id>``,
    ``duplicate:<id>`` (in that order)."""
    wanted = set(request_ids)
    seen = Counter(result_ids)
    out = [f"missing:{i}" for i in request_ids if i not in seen]
    out += [f"extra:{i}" for i in dict.fromkeys(result_ids) if i not in wanted]
    out += [f"duplicate:{i}" for i, n in seen.items() if n > 1 and i in wanted]
    return out
