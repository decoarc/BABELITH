from pathlib import Path

from babelith.asr.hallucination import (
    HallucinationFlag,
    compression_ratio,
    flag_segments,
    has_repeated_ngram,
    load_phantom_phrases,
)
from babelith.asr.schema import ASRSegment

REPO = Path(__file__).resolve().parents[2]


def seg(
    start: int,
    end: int,
    text: str,
    no_speech_prob: float | None = None,
    avg_logprob: float | None = None,
    compression: float | None = None,
) -> ASRSegment:
    return ASRSegment(
        start_ms=start,
        end_ms=end,
        text=text,
        avg_logprob=avg_logprob,
        compression_ratio=compression,
        no_speech_prob=no_speech_prob,
        words=None,
    )


def test_repetition_loop_flagged():
    text = "and then you paint and then you paint and then you paint and then you paint"
    assert has_repeated_ngram(text, "en")
    assert not has_repeated_ngram("first the big shapes then the details", "en")
    assert has_repeated_ngram("画细节画细节画细节画细节", "zh-CN")
    assert not has_repeated_ngram("先看大形，再画细节。", "zh-CN")


def test_short_legit_repetition_not_flagged():
    assert not has_repeated_ngram("哈哈哈", "zh-CN")
    assert not has_repeated_ngram("no no no", "en")


def test_compression_ratio_high_for_loops():
    assert compression_ratio("la " * 200) > 2.4
    assert compression_ratio("First the big shapes, then the details.") < 2.4


def test_flags():
    phantoms = {"pt": ["obrigado por assistir"]}
    segs = [
        seg(0, 2000, "Obrigado por assistir!"),
        seg(10_000, 12_000, "texto", no_speech_prob=0.9, avg_logprob=-1.5),
        seg(20_000, 22_000, "fala normal"),
    ]
    flags = flag_segments(segs, "pt-BR", phantoms, speech_intervals=[(0, 2000), (20_000, 22_000)])
    assert flags[0] == [HallucinationFlag.PHANTOM]
    assert set(flags[1]) == {
        HallucinationFlag.LOW_CONFIDENCE_NO_SPEECH,
        HallucinationFlag.TEXT_IN_SILENCE,
    }
    assert 2 not in flags


def test_text_in_silence_skipped_without_vad():
    flags = flag_segments([seg(10_000, 12_000, "texto")], "pt-BR", {}, speech_intervals=None)
    assert flags == {}


def test_compression_and_repeat_flags():
    loop = "and then you paint " * 10
    flags = flag_segments([seg(0, 5000, loop, compression=3.1)], "en", {})
    assert set(flags[0]) == {HallucinationFlag.COMPRESSION, HallucinationFlag.REPEAT}


def test_phantom_nfkc_and_zh_prefix():
    flags = flag_segments([seg(0, 1000, "谢谢观看！")], "zh-CN", {"zh": ["谢谢观看"]})
    assert flags[0] == [HallucinationFlag.PHANTOM]


def test_phantom_config_file():
    phantoms = load_phantom_phrases(REPO / "config" / "asr" / "phantom_phrases.yaml")
    assert "thanks for watching" in phantoms["en"]
    assert "obrigado por assistir" in phantoms["pt"]
    assert "字幕由" in phantoms["zh"]


def test_consecutive_identical_segments_flagged_as_repeat():
    segs = [seg(0, 1000, "开始"), *[seg(1000 + i * 500, 1400 + i * 500, "嗯") for i in range(4)],
            seg(4000, 5000, "结束")]  # fmt: skip
    flags = flag_segments(segs, "zh-CN", {})
    assert sorted(i for i, f in flags.items() if HallucinationFlag.REPEAT in f) == [1, 2, 3, 4]
    assert 0 not in flags and 5 not in flags


def test_two_identical_segments_not_flagged():
    segs = [seg(0, 500, "好"), seg(600, 1000, "好")]
    assert flag_segments(segs, "zh-CN", {}) == {}


def test_phantom_config_has_chinese_subtitle_credit():
    phantoms = load_phantom_phrases(REPO / "config" / "asr" / "phantom_phrases.yaml")
    flags = flag_segments([seg(0, 1000, "中文字幕提供")], "zh-CN", phantoms)
    assert flags[0] == [HallucinationFlag.PHANTOM]
