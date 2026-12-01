import random

from babelith.text.sentences import SentenceInput, join_texts, segment_sentences


def seg(i: int, start: int, end: int, text: str) -> SentenceInput:
    return SentenceInput(f"seg_{i:05d}", start, end, text)


def test_split_on_punctuation_and_join_no_loss() -> None:
    segs = [
        seg(0, 0, 1500, "First the big"),
        seg(1, 1500, 3000, "shapes now."),
        seg(2, 3100, 5000, "Then the small details."),
    ]
    units = segment_sentences(segs, "en")
    assert [u.text for u in units] == ["First the big shapes now.", "Then the small details."]
    assert [u.segment_ids for u in units] == [["seg_00000", "seg_00001"], ["seg_00002"]]
    assert (units[0].start_ms, units[0].end_ms) == (0, 3000)
    assert units[0].segment_bounds == [(0, 1500), (1500, 3000)]
    assert [u.split_reason for u in units] == ["punctuation", "end"]
    assert [u.id for u in units] == ["sen_00000", "sen_00001"]


def test_cjk_without_punctuation_splits_on_pause_no_space() -> None:
    segs = [
        seg(0, 0, 2000, "先看大形然后"),
        seg(1, 2050, 4000, "再画细节部分"),
        seg(2, 5000, 7000, "这里是新的一句"),
    ]
    units = segment_sentences(segs, "zh-CN")
    assert [u.text for u in units] == ["先看大形然后再画细节部分", "这里是新的一句"]
    assert [u.split_reason for u in units] == ["pause", "end"]


def test_short_fragment_by_words_merged() -> None:
    segs = [
        seg(0, 0, 3000, "Paint the light first."),
        seg(1, 3050, 5000, "Okay then."),  # 2 s but only 2 words
        seg(2, 6000, 9000, "Now the shadows go here."),
    ]
    units = segment_sentences(segs, "en")
    assert len(units) == 2
    assert units[0].text == "Paint the light first. Okay then."
    zh = [seg(0, 0, 3000, "先画亮部的颜色。"), seg(1, 3050, 5000, "好的。"),
          seg(2, 6000, 9000, "然后再画暗部的颜色。")]  # fmt: skip
    assert len(segment_sentences(zh, "zh-CN")) == 2


def test_max_duration_split_at_largest_gap() -> None:
    segs = [seg(0, 0, 6000, "a b c"), seg(1, 6100, 12000, "d e f"), seg(2, 12600, 18000, "g h i")]
    units = segment_sentences(segs, "en")
    assert [u.segment_ids for u in units] == [["seg_00000", "seg_00001"], ["seg_00002"]]
    assert units[0].split_reason == "max_duration"
    assert all(u.end_ms - u.start_ms <= 15_000 for u in units)


def test_invariant_concat_equals_input() -> None:
    words = ["画", "线稿", "the", "light,", "sombra.", "。", "好", "ok?", "明暗交界线"]
    for s in range(200):
        rng = random.Random(s)
        t, segs = 0, []
        for i in range(rng.randint(1, 40)):
            t += rng.choice([0, 50, 300, 800, 2000])
            dur = rng.choice([200, 900, 1500, 4000, 9000, 16000])
            text = " ".join(rng.choice(words) for _ in range(rng.randint(1, 6)))
            segs.append(seg(i, t, t + dur, text))
            t += dur
        for locale, cjk in (("zh-CN", True), ("en", False)):
            units = segment_sentences(segs, locale)
            assert join_texts([u.text for u in units], cjk) == join_texts(
                [x.text for x in segs], cjk
            )
            ids = [i for u in units for i in u.segment_ids]
            assert ids == [x.segment_id for x in segs]
            assert all(u.end_ms - u.start_ms <= 15_000 or len(u.segment_ids) == 1 for u in units)


def test_single_segment_longer_than_max_kept_whole() -> None:
    (u,) = segment_sentences([seg(0, 0, 20_000, "one very long segment without timestamps")], "en")
    assert u.end_ms == 20_000 and u.split_reason == "end"


def test_every_segment_used_exactly_once() -> None:
    segs = [seg(i, i * 900, i * 900 + 800, f"word number {i}.") for i in range(30)]
    units = segment_sentences(segs, "en")
    assert [i for u in units for i in u.segment_ids] == [s.segment_id for s in segs]


def test_empty_input() -> None:
    assert segment_sentences([], "en") == []


def test_mixed_script_join_keeps_latin_words_apart() -> None:
    segs = [seg(0, 0, 2000, "我们打开Photoshop"), seg(1, 2050, 4000, "CC然后新建一个图层"),
            seg(2, 4050, 6000, "click the"), seg(3, 6050, 8000, "button 就可以了。")]  # fmt: skip
    (u,) = segment_sentences(segs, "zh-CN")
    assert u.text == "我们打开Photoshop CC然后新建一个图层click the button 就可以了。"
    assert segment_sentences([seg(0, 0, 2000, "先画"), seg(1, 2050, 4000, "线稿再上色")],
                             "zh-CN")[0].text == "先画线稿再上色"  # fmt: skip
