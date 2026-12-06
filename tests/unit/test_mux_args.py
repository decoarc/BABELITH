from pathlib import Path

from babelith.export.mux import MuxPlan, SubtitleTrack, build_mux_args


def _pairs(args: list[str], flag: str) -> list[str]:
    return [args[i + 1] for i, a in enumerate(args) if a == flag]


def _plan(**kw: object) -> MuxPlan:
    base: dict[str, object] = {
        "source": Path("v.mp4"), "video": True, "original_audio_index": 1,
        "original_language": "eng", "dub_audio": Path("d.wav"), "dub_codec": "flac",
        "dub_offset_ms": 0,
        "subtitles": [SubtitleTrack(Path("o.srt"), "eng", "Original"),
                      SubtitleTrack(Path("p.srt"), "por", "PT-BR")],
    }  # fmt: skip
    base.update(kw)
    return MuxPlan(**base)  # type: ignore[arg-type]


def test_mux_args() -> None:
    args = build_mux_args(_plan(), Path("out.partial.mkv"))
    assert "-y" not in args and "-n" in args and "-nostdin" in args
    assert _pairs(args, "-map") == ["0:v:0", "1:a:0", "0:1", "2:0", "3:0"]
    assert args[args.index("-c:v") : args.index("-c:v") + 2] == ["-c:v", "copy"]
    assert args[args.index("-c:a:0") : args.index("-c:a:0") + 2] == ["-c:a:0", "flac"]
    assert _pairs(args, "-metadata:s:a:0") == ["language=por", "title=Dublado PT-BR"]
    assert _pairs(args, "-metadata:s:s:1") == ["language=por", "title=PT-BR"]
    assert _pairs(args, "-disposition:a:0") == ["default"]
    assert _pairs(args, "-disposition:a:1") == ["0"]
    assert args[-3:] == ["-f", "matroska", "out.partial.mkv"]


def test_mux_args_audio_only_source() -> None:
    args = build_mux_args(_plan(video=False, subtitles=[], original_language="und"),
                          Path("o.mkv"))  # fmt: skip
    assert "-c:v" not in args and "language=und" in args
    assert _pairs(args, "-map") == ["1:a:0", "0:1"]
