from pathlib import Path

import pytest

from babelith.subtitles.srt import Cue, format_srt_timestamp, render_srt, write_srt


def test_srt_timestamp_format():
    assert format_srt_timestamp(3_723_004) == "01:02:03,004"
    assert format_srt_timestamp(0) == "00:00:00,000"


def test_render_srt_unicode_and_empty():
    assert render_srt([]) == ""
    assert (
        render_srt([Cue(0, 1500, "先看大形")]) == "1\n00:00:00,000 --> 00:00:01,500\n先看大形\n\n"
    )


def test_srt_rejects_out_of_order():
    with pytest.raises(ValueError):
        render_srt([Cue(2000, 3000, "b"), Cue(0, 1000, "a")])


def test_srt_rejects_empty_duration():
    with pytest.raises(ValueError):
        render_srt([Cue(1000, 1000, "a")])


def test_write_srt_utf8_without_bom_and_lf(tmp_path: Path):
    p = tmp_path / "legenda ç 明.srt"
    write_srt([Cue(0, 1000, "olá"), Cue(1000, 2000, "细节")], p)
    data = p.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf") and b"\r\n" not in data
    assert data.decode("utf-8").startswith("1\n00:00:00,000 --> 00:00:01,000\nolá\n\n2\n")


def test_write_srt_empty_file(tmp_path: Path):
    write_srt([], tmp_path / "e.srt")
    assert (tmp_path / "e.srt").read_bytes() == b""


def test_cues_from_segments_skips_empty_and_fixes_zero_length():
    from babelith.asr.schema import ASRSegment
    from babelith.subtitles.srt import cues_from_segments

    segs = [
        ASRSegment(start_ms=0, end_ms=1000, text=" a "),
        ASRSegment(start_ms=1000, end_ms=1000, text="b"),
        ASRSegment(start_ms=2000, end_ms=3000, text="  "),
    ]
    assert cues_from_segments(segs, offset_ms=500) == [Cue(500, 1500, "a"), Cue(1500, 1501, "b")]


def test_multiline_cue():
    out = render_srt([Cue(0, 1000, "linha um\nlinha dois"), Cue(1000, 2000, "a\n\n\nb")])
    assert out == (
        "1\n00:00:00,000 --> 00:00:01,000\nlinha um\nlinha dois\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\na\nb\n\n"
    )
