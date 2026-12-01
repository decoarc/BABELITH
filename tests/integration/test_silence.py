import subprocess
from pathlib import Path

import pytest

from babelith.media.silence import build_silence_args, detect_silences


def _wav(path: Path, filtergraph: str) -> Path:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-n", "-f", "lavfi", "-i", filtergraph,
         "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(path)],
        check=True,
    )  # fmt: skip
    return path


@pytest.mark.ffmpeg
def test_detects_gap_between_tones(tmp_path: Path) -> None:
    graph = (
        "sine=f=440:d=2:sample_rate=16000[a];anullsrc=r=16000:cl=mono:d=3[b];"
        "sine=f=440:d=2:sample_rate=16000[c];[a][b][c]concat=n=3:v=0:a=1"
    )
    wav = _wav(tmp_path / "gap 明.wav", graph)
    (s, e), *rest = detect_silences(wav)
    assert rest == []
    assert abs(s - 2000) <= 100 and abs(e - 5000) <= 100


@pytest.mark.ffmpeg
def test_tone_only_has_no_silence(tmp_path: Path) -> None:
    wav = _wav(tmp_path / "tom.wav", "sine=f=440:d=3:sample_rate=16000")
    assert detect_silences(wav) == []


@pytest.mark.ffmpeg
def test_trailing_silence_closes_at_duration(tmp_path: Path) -> None:
    graph = (
        "sine=f=440:d=1:sample_rate=16000[a];anullsrc=r=16000:cl=mono:d=2[b];"
        "[a][b]concat=n=2:v=0:a=1"
    )
    wav = _wav(tmp_path / "fim.wav", graph)
    (s, e), *_ = detect_silences(wav)
    assert abs(s - 1000) <= 100 and e == 3000


def test_silence_args_follow_ffmpeg_rules() -> None:
    args = build_silence_args(Path("a 明.wav"), -35, 300)
    assert args[0] == "ffmpeg" and "-nostdin" in args and "-n" in args and "-y" not in args
    assert "silencedetect=noise=-35dB:d=0.300" in args
