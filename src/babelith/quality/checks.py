"""Preservation checks: numbers, negations and glossary terms (spec §5.3, §5.5.1)."""

import re
from collections import Counter
from dataclasses import dataclass
from typing import Literal

from babelith.glossary import Glossary

ViolationCode = Literal[
    "NUMBER_MISSING", "NUMBER_ADDED", "NEGATION_MISSING", "GLOSSARY_MISSING", "GLOSSARY_ADDED"
]

PT_NEGATIONS = frozenset(
    {"não", "nunca", "nem", "sem", "nenhum", "nenhuma", "jamais", "ninguém", "nada"}
)

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_WORD = re.compile(r"\w+")


@dataclass(frozen=True)
class Violation:
    code: ViolationCode
    detail: str


def extract_numbers(text: str) -> Counter[str]:
    return Counter(m.replace(",", ".") for m in _NUMBER.findall(text))


def _negations(text: str) -> int:
    return sum(1 for w in _WORD.findall(text.lower()) if w in PT_NEGATIONS)


def check_preservation(
    reference: str, candidate: str, glossary: Glossary | None
) -> list[Violation]:
    out: list[Violation] = []
    ref_n, cand_n = extract_numbers(reference), extract_numbers(candidate)
    missing = ref_n - cand_n
    added = cand_n - ref_n
    if missing:
        out.append(Violation("NUMBER_MISSING", ", ".join(sorted(missing.elements()))))
    if added:
        out.append(Violation("NUMBER_ADDED", ", ".join(sorted(added.elements()))))

    ref_neg, cand_neg = _negations(reference), _negations(candidate)
    if cand_neg < ref_neg:
        out.append(Violation("NEGATION_MISSING", f"referência {ref_neg}, candidato {cand_neg}"))

    if glossary is not None:
        ref_l, cand_l = reference.lower(), candidate.lower()
        for term in dict.fromkeys(e.preferred.lower() for e in glossary.entries):
            in_ref, in_cand = term in ref_l, term in cand_l
            if in_ref and not in_cand:
                out.append(Violation("GLOSSARY_MISSING", term))
            elif in_cand and not in_ref:
                out.append(Violation("GLOSSARY_ADDED", term))
    return out


def check_translation(source: str, translation: str, glossary: Glossary | None) -> list[Violation]:
    """Cross-lingual checks for source -> translation (spec §5.3).

    Numbers are compared as digit multisets (a number written out in words in the translation
    counts as missing: limitation recorded in M0). Glossary: every entry whose ``source``
    occurs in the source text must have its ``preferred`` term in the translation.
    Negation cannot be compared across languages and is left to human review.
    """
    out: list[Violation] = []
    src_n, tr_n = extract_numbers(source), extract_numbers(translation)
    missing, added = src_n - tr_n, tr_n - src_n
    if missing:
        out.append(Violation("NUMBER_MISSING", ", ".join(sorted(missing.elements()))))
    if added:
        out.append(Violation("NUMBER_ADDED", ", ".join(sorted(added.elements()))))
    if glossary is not None:
        src_l, tr_l = source.lower(), translation.lower()
        for e in glossary.entries:
            if e.source.lower() in src_l and e.preferred.lower() not in tr_l:
                out.append(Violation("GLOSSARY_MISSING", e.preferred))
    return out
