from pathlib import Path

from babelith.export.mux import SubtitleTrack, build_mux_args


def _pairs(args: list[str], flag: str) -> list[str]:
    return [args[i + 1] for i, a in enumerate(args) if a == flag]


def test_mux_args():
    args = build_mux_args(
        Path("v.mp4"),
        1,
        Path("d.wav"),
        [
            SubtitleTrack(Path("o.srt"), "eng", "Original"),
            SubtitleTrack(Path("p.srt"), "por", "PT-BR"),
        ],
        Path("out.partial.mkv"),
        "eng",
    )
    assert "-y" not in args and "-n" in args and "-nostdin" in args
    assert _pairs(args, "-map") == ["0:v:0", "0:1", "1:a:0", "2:0", "3:0"]
    assert args[args.index("-c:v") : args.index("-c:v") + 2] == ["-c:v", "copy"]
    assert args[args.index("-c:a:1") : args.index("-c:a:1") + 2] == ["-c:a:1", "flac"]
    assert _pairs(args, "-metadata:s:a:1") == ["language=por", "title=Dublado PT-BR"]
    assert _pairs(args, "-metadata:s:s:1") == ["language=por", "title=PT-BR"]
    assert _pairs(args, "-disposition:a:1") == ["default"]
    assert args[-3:] == ["-f", "matroska", "out.partial.mkv"]


def test_mux_args_without_original_language():
    args = build_mux_args(Path("v.mp4"), 1, Path("d.wav"), [], Path("o.mkv"), None)
    assert "language=None" not in args
    assert _pairs(args, "-map") == ["0:v:0", "0:1", "1:a:0"]
