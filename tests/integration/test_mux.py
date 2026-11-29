from pathlib import Path

import pytest

from babelith.export.mux import SubtitleTrack, mux
from babelith.export.verify import video_packet_hash
from babelith.media.ffprobe import probe
from babelith.subtitles.srt import Cue, write_srt


@pytest.mark.ffmpeg
def test_mux_end_to_end(video_with_audio: Path, sine_wav_48k: Path, tmp_path: Path):
    srt = tmp_path / "p ç 明.srt"
    write_srt([Cue(0, 1000, "olá")], srt)
    out = mux(
        video_with_audio,
        1,
        sine_wav_48k,
        [SubtitleTrack(srt, "por", "PT-BR")],
        tmp_path / "saída 明.mkv",
        "eng",
    )
    p = probe(out)
    assert [s.codec_type for s in p.streams] == ["video", "audio", "audio", "subtitle"]
    assert [s.language for s in p.streams[1:]] == ["eng", "por", "por"]
    assert video_packet_hash(out) == video_packet_hash(video_with_audio)
    assert not any(f.name.endswith(".partial.mkv") for f in tmp_path.iterdir())
    with pytest.raises(FileExistsError):
        mux(video_with_audio, 1, sine_wav_48k, [], out, "eng")


@pytest.mark.ffmpeg
def test_mux_failure_leaves_no_partial(video_with_audio: Path, tmp_path: Path):
    with pytest.raises(RuntimeError):
        mux(video_with_audio, 1, tmp_path / "missing.wav", [], tmp_path / "o.mkv", "eng")
    assert list(tmp_path.iterdir()) == []
