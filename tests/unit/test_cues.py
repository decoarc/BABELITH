import unicodedata

from babelith.subtitles.cues import (
    CueLimits,
    place_cues,
    readability,
    split_unit,
    wrap_lines,
)
from babelith.subtitles.srt import Cue

L = CueLimits()
LONG_PT = (
    "Agora vamos pegar o pincel grande e fazer as formas principais da figura, sem se preocupar "
    "com os detalhes ainda, porque o mais importante neste momento é o movimento geral do corpo "
    "e a relação entre as massas de luz e sombra."
)


def test_long_unit_becomes_several_cues_inside_window() -> None:
    pieces = split_unit(LONG_PT, L, cjk=False)
    assert len(pieces) >= 3
    assert all(len(wrap_lines(p, 42, cjk=False)) <= 2 for p in pieces)
    cues = place_cues(10_000, 25_000, pieces, anchors=[], next_start=None, limits=L)
    assert len(cues) == len(pieces)
    assert cues[0].start_ms == 10_000 and cues[-1].end_ms == 25_000
    assert all(a.end_ms <= b.start_ms for a, b in zip(cues, cues[1:], strict=False))
    assert all(10_000 <= c.start_ms < c.end_ms <= 25_000 for c in cues)


def test_short_unit_extended_not_overlapping_next() -> None:
    (c,) = place_cues(5_000, 5_400, ["Ok."], anchors=[], next_start=5_900, limits=L)
    assert (c.start_ms, c.end_ms) == (5_000, 5_900)  # wanted 6 000, stops at the next cue
    (c,) = place_cues(5_000, 5_400, ["Ok."], anchors=[], next_start=None, limits=L)
    assert c.end_ms == 6_000  # min 1 s
    (c,) = place_cues(5_000, 5_100, ["Ok."], anchors=[], next_start=20_000, limits=L)
    assert c.end_ms == 6_000  # extension capped at extend_ms (1 s) past the unit end


def test_cjk_wrap_never_splits_grapheme() -> None:
    text = "先画线稿然后再把明暗交界线找出来这样画面会更加清楚" + "é" + "好的"
    lines = wrap_lines(text, 16, cjk=True)
    assert len(lines) == 2 and "".join(lines) == text
    assert all(len(line) <= 17 for line in lines)
    for line in lines:
        assert not unicodedata.combining(line[0])  # no line starts with a combining mark
    mixed = wrap_lines("我们用Photoshop来画这一张图的线稿部分好吗", 16, cjk=True)
    assert "Photoshop" in "".join(mixed) and any("Photoshop" in x for x in mixed)
    assert all(
        not x.startswith(("，", "。"))
        for x in wrap_lines("一二三四五六七八九十一二三四五六，七八", 16, cjk=True)
    )


def test_long_word_never_truncated() -> None:
    word = "pneumoultramicroscopicossilicovulcanoconiose"  # 44 > 42 chars
    lines = wrap_lines(f"a palavra {word} existe", 42, cjk=False)
    assert word in lines and " ".join(lines) == f"a palavra {word} existe"
    pieces = split_unit(f"{word} " * 5, L, cjk=False)
    assert all(word in p.split() for p in pieces)
    assert " ".join(pieces).split() == [word] * 5


def test_boundary_snaps_to_segment_anchor() -> None:
    pieces = ["Primeira parte da frase longa aqui,", "e a segunda parte da frase longa."]
    cues = place_cues(0, 10_000, pieces, anchors=[5_600], next_start=None, limits=L)
    assert cues[0].end_ms == 5_600 and cues[1].start_ms == 5_600
    far = place_cues(0, 10_000, pieces, anchors=[9_000], next_start=None, limits=L)
    assert far[0].end_ms != 9_000  # outside ±25 % of the piece duration: proportional


def test_text_preserved_exactly_across_cues() -> None:
    pieces = split_unit(LONG_PT, L, cjk=False)
    assert " ".join(pieces) == " ".join(LONG_PT.split())
    zh = (
        "先画线稿然后再把明暗交界线找出来，这样画面会更加清楚，"
        "接下来我们开始铺大的色块，注意色温的变化。"
    )
    zp = split_unit(zh, L, cjk=True)
    assert len(zp) >= 2 and "".join(zp) == zh
    assert all(len(wrap_lines(p, 16, cjk=True)) <= 2 for p in zp)
    cues = place_cues(0, 9_000, zp, anchors=[], next_start=None, limits=L)
    assert "".join(c.text.replace("\n", "") for c in cues) == zh


def test_over_cps_reported_not_cut() -> None:
    text = "Isto é uma frase rápida demais para ler."
    (c,) = place_cues(0, 1_000, [text], anchors=[], next_start=1_000, limits=L)
    assert c.text.replace("\n", " ") == text
    rep = readability([c, Cue(2_000, 2_500, "a"), Cue(3_000, 12_000, "b")], L, cjk=False)
    assert rep.over_cps == [0] and rep.too_short == [1] and rep.too_long == [2]
