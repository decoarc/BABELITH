"""PT-BR speech heuristics: read numbers aloud and count syllables.

The syllable count is a heuristic (maximal vowel groups, accented í/ú forming hiatus); its
error against measured TTS duration is calibrated in M0 Task 13.
"""

import re

from num2words import num2words  # pyright: ignore[reportMissingTypeStubs, reportUnknownVariableType]

_VOWEL_GROUP = re.compile(r"[aeiouáéíóúâêôãõàü]+")
_HIATUS = "íú"
_NUMBER = re.compile(r"(\d+)(?:([.,])(\d+))?(\s*%)?")


def _words(n: int) -> str:
    return str(num2words(n, lang="pt_BR"))  # pyright: ignore[reportUnknownArgumentType]


def _spell(m: re.Match[str]) -> str:
    int_part, sep, frac, pct = m.group(1), m.group(2), m.group(3), m.group(4)
    if sep == "." and frac is not None and len(frac) == 3:
        text = _words(int(int_part + frac))  # thousands separator: 1.000
    elif sep is not None and frac is not None:
        text = f"{_words(int(int_part))} vírgula {_words(int(frac))}"
    else:
        text = _words(int(int_part))
    return text + (" por cento" if pct else "")


def normalize_for_speech_pt(text: str) -> str:
    return _NUMBER.sub(_spell, text)


def _group_syllables(group: str) -> int:
    n = 1
    last = len(group) - 1
    for i, c in enumerate(group):
        if c in _HIATUS:
            n += (i > 0) + (i < last)
    return n


def count_syllables_pt(text: str) -> int:
    spoken = normalize_for_speech_pt(text).lower()
    return sum(_group_syllables(g) for g in _VOWEL_GROUP.findall(spoken))
