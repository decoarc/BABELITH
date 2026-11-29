from babelith.asr.schema import ASRSegment
from babelith.text.sentences import segment_sentences


def seg(start: int, end: int, text: str) -> ASRSegment:
    return ASRSegment(start_ms=start, end_ms=end, text=text)


def test_split_on_punctuation_and_join_no_loss():
    segs = [
        seg(0, 1500, "First the big"),
        seg(1500, 3000, "shapes."),
        seg(3100, 5000, "Then details."),
    ]
    units = segment_sentences(segs, "en")
    assert [u.text for u in units] == ["First the big shapes.", "Then details."]
    assert [u.segment_indices for u in units] == [[0, 1], [2]]
    assert (units[0].start_ms, units[0].end_ms) == (0, 3000)
    assert [u.split_reason for u in units] == ["punctuation", "end"]
    assert [u.ordinal for u in units] == [0, 1] and len({u.id for u in units}) == 2


def test_zh_without_punctuation_splits_on_pause_and_max():
    segs = [seg(i * 2000, i * 2000 + 1900, "画") for i in range(20)]  # gaps 100 ms, 40 s total
    units = segment_sentences(segs, "zh-CN")
    assert all(u.end_ms - u.start_ms <= 15_000 for u in units)
    assert "".join(u.text for u in units) == "画" * 20
    assert "max_duration" in [u.split_reason for u in units]


def test_zh_fullwidth_punctuation():
    segs = [seg(0, 2000, "先看大形。"), seg(2050, 4000, "再画细节")]
    units = segment_sentences(segs, "zh-CN")
    assert [u.text for u in units] == ["先看大形。", "再画细节"]


def test_max_split_uses_largest_internal_gap():
    segs = [seg(0, 6000, "a"), seg(6100, 12000, "b"), seg(12600, 18000, "c")]
    units = segment_sentences(segs, "en")
    assert [u.segment_indices for u in units] == [[0, 1], [2]]


def test_pause_split():
    segs = [seg(0, 2000, "olhe aqui"), seg(2800, 4500, "agora a sombra")]
    assert [u.split_reason for u in segment_sentences(segs, "pt-BR")] == ["pause", "end"]


def test_short_fragment_merged():
    segs = [
        seg(0, 3000, "Paint the light."),
        seg(3050, 3400, "Ok."),
        seg(5000, 8000, "Now shadows."),
    ]
    units = segment_sentences(segs, "en")
    assert len(units) == 2
    assert units[0].text == "Paint the light. Ok." and units[0].segment_indices == [0, 1]


def test_every_segment_used_exactly_once():
    segs = [seg(i * 900, i * 900 + 800, f"w{i}.") for i in range(30)]
    units = segment_sentences(segs, "en")
    assert [i for u in units for i in u.segment_indices] == list(range(30))


def test_empty_input():
    assert segment_sentences([], "en") == []
