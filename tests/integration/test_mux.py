from dataclasses import replace
from pathlib import Path
from typing import Literal

import pytest

from babelith.domain.iso639 import iso639_2
from babelith.export.mux import MuxPlan, SubtitleTrack, build_mux_args, mux, plan_mux
from babelith.export.verify import video_packet_hash
from babelith.media.ffprobe import probe
from babelith.subtitles.srt import Cue, write_srt

pytestmark = pytest.mark.ffmpeg


def test_iso639_2() -> None:
    assert [iso639_2(x) for x in ("en", "en-US", "zh-CN", "pt-BR", "ja", "")] == [
        "eng", "eng", "chi", "por", "und", "und"]  # fmt: skip


def _subs(tmp_path: Path) -> list[SubtitleTrack]:
    src, dst = tmp_path / "o 明.srt", tmp_path / "p ç.srt"
    write_srt([Cue(0, 1000, "hello")], src)
    write_srt([Cue(0, 1000, "olá")], dst)
    return [SubtitleTrack(src, "eng", "Original"), SubtitleTrack(dst, "por", "PT-BR")]


def _plan(media: Path, dub: Path, tmp_path: Path, offset_ms: int = 0) -> MuxPlan:
    p = probe(media)
    audio = next(s for s in p.streams if s.codec_type == "audio")
    return plan_mux(p, media, audio.index, dub, _subs(tmp_path), "flac", offset_ms, "en")


def test_build_args_maps_and_metadata(video_with_audio: Path, sine_wav_48k: Path,
                                      tmp_path: Path) -> None:  # fmt: skip
    plan = _plan(video_with_audio, sine_wav_48k, tmp_path, 250)
    args = build_mux_args(plan, tmp_path / "o.mkv")
    joined = " ".join(args)
    assert args[:2] == ["ffmpeg", "-nostdin"] and "-n" in args and "-y" not in args
    assert "-c:v copy" in joined and "-map_chapters 0" in joined
    assert args[args.index("-itsoffset") + 1] == "0.250"
    assert "language=por" in args and "title=Dublado PT-BR" in args and "title=Original" in args
    assert args[args.index("-disposition:a:0") + 1] == "default"
    assert args[args.index("-disposition:s:0") + 1] == "0"
    assert "-c:v" in args and args[args.index("-c:v") + 1] == "copy"
    aac = build_mux_args(MuxPlan(**{**plan.__dict__, "dub_codec": "aac"}), tmp_path / "o.mkv")
    assert aac[aac.index("-c:a:0") + 1] == "aac" and aac[aac.index("-b:a:0") + 1] == "192k"


@pytest.mark.parametrize("codec", ["flac", "aac"])
def test_mux_end_to_end(
    video_with_audio: Path, sine_wav_48k: Path, tmp_path: Path, codec: Literal["flac", "aac"]
) -> None:
    plan = replace(_plan(video_with_audio, sine_wav_48k, tmp_path), dub_codec=codec)
    res = mux(plan, tmp_path / "saída 明.mkv")
    kinds = [(s["kind"], s["language"]) for s in res.streams]
    assert kinds == [("video", None), ("audio", "por"), ("audio", "eng"), ("subtitle", "eng"),
                     ("subtitle", "por")]  # fmt: skip
    audio = [s for s in res.streams if s["kind"] == "audio"]
    assert [s["default"] for s in audio] == [True, False]
    assert [s["codec"] for s in audio] == [codec, "aac"]
    assert res.video_hash == video_packet_hash(video_with_audio)
    assert abs(res.dub_duration_ms - res.original_duration_ms) <= 100
    assert not any(f.name.endswith(".partial.mkv") for f in tmp_path.iterdir())
    with pytest.raises(FileExistsError):
        mux(plan, res.path)


def test_video_hash_preserved(video_with_audio: Path, sine_wav_48k: Path, tmp_path: Path) -> None:
    res = mux(_plan(video_with_audio, sine_wav_48k, tmp_path), tmp_path / "v.mkv")
    assert video_packet_hash(res.path) == video_packet_hash(video_with_audio)


def test_dub_aligned_with_delayed_audio(video_delayed_audio: Path, tmp_path: Path) -> None:
    from babelith.media.extract import extract_audio
    from babelith.media.ffprobe import audio_timeline_offset_ms

    p = probe(video_delayed_audio)
    audio = next(s for s in p.streams if s.codec_type == "audio")
    offset = audio_timeline_offset_ms(p, audio.index)
    assert abs(offset - 1000) <= 30
    dub = tmp_path / "dub.wav"
    extract_audio(video_delayed_audio, dub, audio.index, 48000, 2)  # same length, starts at 0
    plan = plan_mux(p, video_delayed_audio, audio.index, dub, [], "flac", offset, "en")
    res = mux(plan, tmp_path / "atrasado.mkv")
    out = probe(res.path)
    dubbed, orig = [s for s in out.streams if s.codec_type == "audio"]
    assert orig.start_time_ms is not None and dubbed.start_time_ms is not None
    assert abs(orig.start_time_ms - dubbed.start_time_ms) <= 20


def test_extra_streams_dropped_and_listed(video_two_audio_chapters: Path, sine_wav_48k: Path,
                                          tmp_path: Path) -> None:  # fmt: skip
    plan = _plan(video_two_audio_chapters, sine_wav_48k, tmp_path)
    assert plan.dropped == ["audio:2 (und)"]
    res = mux(plan, tmp_path / "c.mkv")
    assert len([s for s in res.streams if s["kind"] == "audio"]) == 2
    from babelith.export.verify import chapter_count

    assert chapter_count(res.path) == 1


def test_audio_only_source(audio_1min: Path, tmp_path: Path) -> None:
    from babelith.media.extract import extract_audio

    dub = tmp_path / "dub.wav"
    extract_audio(audio_1min, dub, 0, 48000, 2)
    plan = _plan(audio_1min, dub, tmp_path)
    assert plan.video is False
    res = mux(plan, tmp_path / "a.mkv")
    assert [s["kind"] for s in res.streams] == ["audio", "audio", "subtitle", "subtitle"]
    assert res.video_hash is None


def test_mux_failure_leaves_no_partial(video_with_audio: Path, tmp_path: Path) -> None:
    plan = _plan(video_with_audio, tmp_path / "missing.wav", tmp_path)
    with pytest.raises(RuntimeError):
        mux(plan, tmp_path / "o.mkv")
    assert not list(tmp_path.glob("*.mkv"))
