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


_FRACTION = re.compile(r"\b(\d+)/(\d+)\b")
_HALF = {2: "meio", 3: "terço", 4: "quarto"}
_ORDINAL = {5: "quinto", 6: "sexto", 7: "sétimo", 8: "oitavo", 9: "nono", 10: "décimo"}
_UNITS = {"cm": "centímetros", "mm": "milímetros", "px": "pixels", "km": "quilômetros",
          "kg": "quilos", "ms": "milissegundos"}  # fmt: skip
_UNIT = re.compile(r"(\d)\s*(" + "|".join(_UNITS) + r")\b")
_ACRONYM = re.compile(r"\b[A-Z]{2,4}\b")
_LETTERS = {
    "A": "á", "B": "bê", "C": "cê", "D": "dê", "E": "é", "F": "éfe", "G": "gê", "H": "agá",
    "I": "i", "J": "jota", "K": "cá", "L": "éle", "M": "ême", "N": "êne", "O": "ó", "P": "pê",
    "Q": "quê", "R": "érre", "S": "ésse", "T": "tê", "U": "u", "V": "vê", "W": "dáblio",
    "X": "xis", "Y": "ípsilon", "Z": "zê",
}  # fmt: skip


def _fraction(m: re.Match[str]) -> str:
    num, den = int(m.group(1)), int(m.group(2))
    if num == 1 and den == 2:
        return "meio"
    name = _HALF.get(den) or _ORDINAL.get(den)
    if name is None or num == 0:
        return f"{_words(num)} sobre {_words(den)}"
    return f"{_words(num)} {name}{'s' if num > 1 else ''}"


def normalize_for_speech_pt(text: str) -> str:
    """Text as it is spoken: fractions, units, numbers and short acronyms read aloud."""
    text = _FRACTION.sub(_fraction, text)
    text = _UNIT.sub(lambda m: f"{m.group(1)} {_UNITS[m.group(2)]}", text)
    text = _NUMBER.sub(_spell, text)
    return _ACRONYM.sub(lambda m: " ".join(_LETTERS[c] for c in m.group(0)), text)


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
