"""Cue distribution for one sentence unit (spec §5.4, ADR 0005 §5). Pure functions.

A unit becomes one or more cues inside its own window: the text is split into pieces of at
most ``max_lines`` lines (preferring punctuation, then commas/connectives, then spaces), time
is shared in proportion to characters, and internal boundaries snap to segment anchors.
Text is never cut inside a word or a grapheme and never dropped; readability problems are
reported, not "fixed" by truncation.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from babelith.subtitles.srt import Cue

_CJK = re.compile(r"[　-〿぀-ヿ㐀-䶿一-鿿豈-﫿＀-￯가-힯]")
_CLOSERS = set("，。！？、；：」』）》〉】”’,.!?;:)]…")
_STRONG = set("。！？；：.!?;:…")
_WEAK = set("，、,—")
CONNECTIVES = frozenset({"e", "mas", "que", "porque", "então", "and", "but", "so", "because"})
SNAP_TOLERANCE = 0.25
MIN_PIECE_SHARE = 0.4


@dataclass(frozen=True)
class CueLimits:
    max_lines: int = 2
    max_chars: int = 42
    max_chars_cjk: int = 16
    max_cps: float = 17.0
    min_ms: int = 1_000
    max_ms: int = 7_000
    extend_ms: int = 1_000

    def chars(self, cjk: bool) -> int:
        return self.max_chars_cjk if cjk else self.max_chars

    @classmethod
    def from_params(cls, params: Mapping[str, Any]) -> CueLimits:
        names = cls.__dataclass_fields__
        return cls(**{k: type(getattr(cls(), k))(v) for k, v in params.items() if k in names})


@dataclass(frozen=True)
class ReadabilityReport:
    over_cps: list[int] = field(default_factory=lambda: [])
    too_short: list[int] = field(default_factory=lambda: [])
    too_long: list[int] = field(default_factory=lambda: [])


def _graphemes(text: str) -> list[str]:
    """Approximate extended grapheme clusters: combining marks, variation selectors and ZWJ
    sequences stay attached to their base character."""
    out: list[str] = []
    for ch in text:
        joins = unicodedata.combining(ch) or ch == "‍" or "︀" <= ch <= "️"
        if out and (joins or out[-1].endswith("‍")):
            out[-1] += ch
        else:
            out.append(ch)
    return out


def _width(text: str) -> int:
    return sum(1 for ch in text if not unicodedata.combining(ch) and ch != "‍")


def _cjk_tokens(text: str) -> list[str]:
    """Breakable tokens of CJK text: one per CJK grapheme, one per run of other non-space
    characters (a Latin word is never split), " " for whitespace; closing punctuation sticks
    to the previous token so no line starts with it."""
    tokens: list[str] = []
    run = ""
    for g in _graphemes(text):
        if g.isspace():
            if run:
                tokens.append(run)
                run = ""
            if tokens and tokens[-1] != " ":
                tokens.append(" ")
        elif g in _CLOSERS and (run or tokens):
            if run:
                run += g
            else:
                tokens[-1] += g
        elif _CJK.match(g):
            if run:
                tokens.append(run)
                run = ""
            tokens.append(g)
        else:
            run += g
    if run:
        tokens.append(run)
    return tokens


def wrap_lines(text: str, max_chars: int, cjk: bool) -> list[str]:
    """Greedy line breaking. A token longer than ``max_chars`` stays whole on its own line."""
    if not cjk:
        lines: list[str] = []
        cur = ""
        for word in text.split():
            if cur and _width(cur) + 1 + _width(word) > max_chars:
                lines.append(cur)
                cur = word
            else:
                cur = f"{cur} {word}" if cur else word
        if cur:
            lines.append(cur)
        return lines
    out: list[str] = []
    line = ""
    for tok in _cjk_tokens(text.strip()):
        if tok == " ":
            if line:
                line += " "
            continue
        if line.strip() and _width(line) + _width(tok) > max_chars:
            out.append(line.rstrip())
            line = tok
        else:
            line += tok
    if line.strip():
        out.append(line.rstrip())
    return out


def _cut_points(text: str, cjk: bool) -> list[tuple[int, int, int]]:
    """(left_end, right_start, rank) of every allowed cut; rank 0 strong punctuation,
    1 comma/connective, 2 any other boundary."""
    out: list[tuple[int, int, int]] = []
    if not cjk:
        for m in re.finditer(r" ", text):
            i = m.start()
            prev = text[i - 1] if i > 0 else ""
            nxt = text[i + 1 :].split(" ", 1)[0].strip(".,;:!?").lower()
            rank = 0 if prev in _STRONG else 1 if prev in _WEAK or nxt in CONNECTIVES else 2
            out.append((i, i + 1, rank))
        return out
    pos = 0
    tokens = _cjk_tokens(text)
    for k, tok in enumerate(tokens[:-1]):
        pos += len(tok)
        if tok == " ":
            continue
        start = pos + (1 if tokens[k + 1] == " " else 0)
        rank = 0 if tok[-1] in _STRONG else 1 if tok[-1] in _WEAK else 2
        out.append((pos, start, rank))
    return out


def split_unit(text: str, limits: CueLimits, cjk: bool) -> list[str]:
    """Pieces of at most ``max_lines`` lines each; joining them (with " ", or "" for CJK)
    gives back the whitespace-normalized text."""
    norm = text.strip() if cjk else " ".join(text.split())
    max_chars = limits.chars(cjk)
    capacity = limits.max_lines * max_chars

    def fits(s: str) -> bool:
        return len(wrap_lines(s, max_chars, cjk)) <= limits.max_lines

    pieces: list[str] = []
    rest = norm
    while rest and not fits(rest):
        cuts = _cut_points(rest, cjk)
        if not cuts:
            break
        chosen: tuple[int, int, int] | None = None
        for rank in (0, 1, 2):
            ok = [c for c in cuts if c[2] <= rank and fits(rest[: c[0]])
                  and _width(rest[: c[0]]) >= MIN_PIECE_SHARE * capacity]  # fmt: skip
            if ok:
                chosen = max(ok)
                break
        if chosen is None:
            ok = [c for c in cuts if fits(rest[: c[0]])]
            chosen = max(ok) if ok else min(cuts)
        pieces.append(rest[: chosen[0]].strip())
        rest = rest[chosen[1] :].strip()
    if rest:
        pieces.append(rest)
    return pieces


def place_cues(
    unit_start: int,
    unit_end: int,
    pieces: Sequence[str],
    anchors: Sequence[int],
    next_start: int | None,
    limits: CueLimits,
    *,
    cjk: bool = False,
) -> list[Cue]:
    """Cues for one unit inside ``[unit_start, unit_end)``; only the last cue may extend into
    the following gap (up to ``extend_ms``, to reach ``min_ms``), never reaching
    ``next_start``."""
    if not pieces:
        return []
    span = max(1, unit_end - unit_start)
    weights = [max(1, _width(p)) for p in pieces]
    total = sum(weights)
    prop = [unit_start]
    acc = 0
    for w in weights[:-1]:
        acc += w
        prop.append(unit_start + round(span * acc / total))
    prop.append(unit_start + span)
    bounds = list(prop)
    for i in range(1, len(pieces)):
        tol = SNAP_TOLERANCE * (prop[i] - prop[i - 1])
        near = [a for a in anchors
                if abs(a - prop[i]) <= tol and bounds[i - 1] < a < prop[i + 1]]  # fmt: skip
        if near:
            bounds[i] = min(near, key=lambda a: (abs(a - prop[i]), a))
    for i in range(1, len(bounds)):  # strictly increasing, at least 1 ms per cue
        bounds[i] = max(bounds[i], bounds[i - 1] + 1)
    max_chars = limits.chars(cjk)
    cues = [Cue(bounds[i], bounds[i + 1], "\n".join(wrap_lines(p, max_chars, cjk)))
            for i, p in enumerate(pieces)]  # fmt: skip
    last = cues[-1]
    if last.end_ms - last.start_ms < limits.min_ms:
        end = min(last.start_ms + limits.min_ms, last.end_ms + limits.extend_ms)
        if next_start is not None:
            end = min(end, next_start)
        cues[-1] = Cue(last.start_ms, max(end, last.end_ms), last.text)
    return cues


def readability(cues: Sequence[Cue], limits: CueLimits, cjk: bool) -> ReadabilityReport:
    rep = ReadabilityReport()
    for i, c in enumerate(cues):
        dur = c.end_ms - c.start_ms
        chars = sum(1 for ch in c.text if not ch.isspace())
        if dur > 0 and chars / (dur / 1000) > limits.max_cps:
            rep.over_cps.append(i)
        if dur < limits.min_ms:
            rep.too_short.append(i)
        if dur > limits.max_ms:
            rep.too_long.append(i)
    return rep
