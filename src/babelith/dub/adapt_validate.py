"""Deterministic validation of an adapted dub text (spec §5.5.1, ADR 0006 §3).

Reason codes are sent back to the LLM on retry (config/prompts/adaptation_v2.md; the v3 prompt
words them in plain language):
NUMBERS, NEGATION, GLOSSARY, NEW_TERM, EMPTY, WRONG_LANGUAGE, OVER_BUDGET.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from babelith.adaptation.budget import estimate_ms
from babelith.adaptation.speech import count_syllables_pt
from babelith.quality.checks import PT_NEGATIONS, extract_numbers

_WORD = re.compile(r"\w+")
_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")
_LETTER = re.compile(r"[^\W\d_]")


@dataclass(frozen=True)
class AdaptVerdict:
    ok: bool
    reasons: list[str] = field(default_factory=lambda: [])
    compression: float = 1.0


def _negations(text: str) -> int:
    return sum(1 for w in _WORD.findall(text.lower()) if w in PT_NEGATIONS)


def _is_portuguese_script(text: str) -> bool:
    if _CJK.search(text):
        return False
    letters = _LETTER.findall(text)
    if not letters:
        return True  # digits and punctuation only: nothing to judge (and nothing CJK)
    latin = sum(1 for c in letters if ord(c) < 0x250)  # Basic Latin + Latin-1 + Extended-A/B
    return latin / len(letters) >= 0.9


def _has(text_l: str, term: str) -> bool:
    return term.lower() in text_l


def validate_adaptation(
    translated: str,
    dub: str,
    glossary_terms: Sequence[str],
    budget_ms: int,
    rate: float,
    tolerance: float = 1.05,
    known_terms: Iterable[str] = (),
) -> AdaptVerdict:
    """``glossary_terms``: preferred terms the item must keep (only those present in the
    translation are required); ``known_terms``: every preferred term of the job's glossary,
    to detect a term the LLM added."""
    reasons: list[str] = []
    text = dub.strip()
    if not text:
        return AdaptVerdict(False, ["EMPTY"], 0.0)
    if not _is_portuguese_script(text):
        reasons.append("WRONG_LANGUAGE")
    if extract_numbers(text) != extract_numbers(translated):
        reasons.append("NUMBERS")
    if _negations(text) < _negations(translated):
        reasons.append("NEGATION")
    tr_l, dub_l = translated.lower(), text.lower()
    if any(_has(tr_l, t) and not _has(dub_l, t) for t in glossary_terms):
        reasons.append("GLOSSARY")
    if any(_has(dub_l, t) and not _has(tr_l, t) for t in known_terms):
        reasons.append("NEW_TERM")
    if estimate_ms(text, rate) > budget_ms * tolerance:
        reasons.append("OVER_BUDGET")
    tr_syl = count_syllables_pt(translated)
    compression = count_syllables_pt(text) / tr_syl if tr_syl else 1.0
    return AdaptVerdict(not reasons, reasons, round(compression, 3))


def validate_ids(
    expected: Sequence[str], answered: Sequence[tuple[str, str]]
) -> tuple[dict[str, str], set[str]]:
    """Answers keyed by expected id, and the expected ids without a usable answer.

    Extra ids are dropped; an id answered more than once is ambiguous and counts as missing.
    Texts are never moved between ids.
    """
    want = set(expected)
    seen: dict[str, int] = {}
    for iid, _ in answered:
        seen[iid] = seen.get(iid, 0) + 1
    got = {iid: text for iid, text in answered if iid in want and seen[iid] == 1}
    return got, want - set(got)
