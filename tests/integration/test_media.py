from pathlib import Path

import pytest
import soundfile

from babelith.media.extract import build_extract_args, extract_audio
from babelith.media.ffprobe import (
    NoAudioStream,
    ProbeResult,
    StreamInfo,
    probe,
    select_audio_stream,
)


@pytest.mark.ffmpeg
def test_probe_unicode_path(video_with_audio: Path):
    p = probe(video_with_audio)
    assert abs(p.duration_ms - 3000) <= 50
    assert select_audio_stream(p).codec_type == "audio"
    assert [s.codec_type for s in p.streams] == ["video", "audio"]


@pytest.mark.ffmpeg
def test_no_audio_stream(video_no_audio: Path):
    with pytest.raises(NoAudioStream) as e:
        select_audio_stream(probe(video_no_audio))
    assert e.value.code == "NO_AUDIO_STREAM"


@pytest.mark.ffmpeg
def test_extract_16k_mono(video_with_audio: Path, tmp_path: Path):
    out = extract_audio(video_with_audio, tmp_path / "a ç 明.wav", 1, 16000, 1)
    info = soundfile.info(out)
    assert (info.samplerate, info.channels) == (16000, 1)
    assert abs(info.frames - 48000) <= 160
    assert list(tmp_path.iterdir()) == [out]  # no partial file left behind


@pytest.mark.ffmpeg
def test_extract_window(sine_wav: Path, tmp_path: Path):
    out = extract_audio(sine_wav, tmp_path / "w.wav", 0, 16000, 1, start_ms=1000, duration_ms=1500)
    assert abs(soundfile.info(out).frames - 24000) <= 160


@pytest.mark.ffmpeg
def test_extract_refuses_existing(video_with_audio: Path, tmp_path: Path):
    (tmp_path / "x.wav").write_bytes(b"")
    with pytest.raises(FileExistsError):
        extract_audio(video_with_audio, tmp_path / "x.wav", 1, 16000, 1)


def test_extract_refuses_src_equal_dst(tmp_path: Path):
    p = tmp_path / "same.wav"
    with pytest.raises(ValueError):
        extract_audio(p, p, 0, 16000, 1)


def test_extract_args_have_no_overwrite_and_map():
    args = build_extract_args(
        Path("in.mkv"), Path("o.wav"), 2, 16000, 1, start_ms=1500, duration_ms=2000
    )
    assert "-y" not in args and "-n" in args and "-nostdin" in args
    assert args[args.index("-map") : args.index("-map") + 2] == ["-map", "0:2"]
    assert args[args.index("-ss") : args.index("-ss") + 2] == ["-ss", "1.500"]
    assert args[args.index("-t") : args.index("-t") + 2] == ["-t", "2.000"]
    assert args[args.index("-c:a") : args.index("-c:a") + 2] == ["-c:a", "pcm_s16le"]


def _stream(index: int, kind: str, default: bool) -> StreamInfo:
    return StreamInfo(
        index=index,
        codec_type=kind,
        codec_name="x",
        language=None,
        default=default,
        channels=None,
        sample_rate=None,
        start_time_ms=None,
    )


def test_select_prefers_default_then_override():
    p = ProbeResult(
        duration_ms=1,
        format_name="matroska",
        streams=[_stream(0, "video", True), _stream(1, "audio", False), _stream(2, "audio", True)],
        raw={},
    )
    assert select_audio_stream(p).index == 2
    assert select_audio_stream(p, override=1).index == 1
    with pytest.raises(NoAudioStream):
        select_audio_stream(p, override=0)


@pytest.mark.ffmpeg
def test_audio_offset_from_delayed_audio(video_delayed_audio: Path):
    from babelith.media.ffprobe import audio_timeline_offset_ms

    p = probe(video_delayed_audio)
    assert 950 <= audio_timeline_offset_ms(p, select_audio_stream(p).index) <= 1050


@pytest.mark.ffmpeg
def test_audio_offset_zero_for_aligned_media(video_with_audio: Path):
    from babelith.media.ffprobe import audio_timeline_offset_ms

    p = probe(video_with_audio)
    assert audio_timeline_offset_ms(p, select_audio_stream(p).index) <= 30


def test_audio_offset_missing_start_times_is_zero():
    from babelith.media.ffprobe import audio_timeline_offset_ms

    s = StreamInfo(1, "audio", "aac", None, True, 1, 48000, None)
    assert audio_timeline_offset_ms(ProbeResult(1000, "x", [s], {}), 1) == 0
