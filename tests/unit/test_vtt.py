from babelith.subtitles.srt import Cue
from babelith.subtitles.vtt import render_vtt


def test_vtt_header_and_timestamps() -> None:
    out = render_vtt([Cue(0, 1_500, "olá\nmundo"), Cue(3_723_004, 3_724_000, "a < b & c")])
    assert out == (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:01.500\nolá\nmundo\n\n"
        "01:02:03.004 --> 01:02:04.000\na &lt; b &amp; c\n\n"
    )
    assert render_vtt([]) == "WEBVTT\n\n"
