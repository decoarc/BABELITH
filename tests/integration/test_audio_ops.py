import math
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf  # pyright: ignore[reportMissingTypeStubs]

from babelith.audio.fitops import apply_gain, build_atempo_args, level_gain_db, render_take
from babelith.audio.loudness import (
    build_loudnorm_args,
    integrated_loudness,
    measure_loudness,
)
from babelith.media.ffprobe import FFmpegError

pytestmark = pytest.mark.ffmpeg


def _write(path: Path, x: np.ndarray, sr: int) -> Path:
    sf.write(str(path), x, sr, subtype="PCM_16")
    return path


def _sine(path: Path, ms: int, sr: int = 24000, amp: float = 0.5, hz: float = 440.0) -> Path:
    t = np.arange(sr * ms // 1000) / sr
    return _write(path, amp * np.sin(2 * np.pi * hz * t), sr)


def _rms_dbfs(path: Path) -> float:
    x, _ = sf.read(str(path), dtype="float64")
    return 20 * math.log10(float(np.sqrt(np.mean(np.square(x)))))


def _peak_dbfs(path: Path) -> float:
    x, _ = sf.read(str(path), dtype="float64")
    return 20 * math.log10(float(np.abs(x).max()))


def test_build_atempo_args_shape(tmp_path: Path) -> None:
    args = build_atempo_args(tmp_path / "a.wav", tmp_path / "b.wav", 1.1)
    assert args[:2] == ["ffmpeg", "-nostdin"] and "-n" in args and "-y" not in args
    assert "atempo=1.1,aresample=48000" in args
    plain = build_atempo_args(tmp_path / "a.wav", tmp_path / "b.wav", 1.0)
    assert plain[plain.index("-af") + 1] == "aresample=48000"


def test_atempo_shortens(tmp_path: Path) -> None:
    src = _sine(tmp_path / "s.wav", 1000)
    ms = render_take(src, tmp_path / "o.wav", 1.10)
    assert abs(ms - 909) <= 15
    info = sf.info(str(tmp_path / "o.wav"))
    assert (info.samplerate, info.channels) == (48000, 1)


def test_tempo_one_only_resamples(tmp_path: Path) -> None:
    src = _sine(tmp_path / "s.wav", 1000)
    assert abs(render_take(src, tmp_path / "o.wav", 1.0) - 1000) <= 2


def test_never_overwrites(tmp_path: Path) -> None:
    src = _sine(tmp_path / "s.wav", 500)
    dst = tmp_path / "o.wav"
    dst.write_bytes(b"keep")
    with pytest.raises((FFmpegError, FileExistsError)):
        render_take(src, dst, 1.1)
    assert dst.read_bytes() == b"keep"


def test_level_gain_hits_rms_target(tmp_path: Path) -> None:
    amp = 10 ** (-30 / 20) * math.sqrt(2)  # sine RMS = amp / sqrt(2) → −30 dBFS
    src = _sine(tmp_path / "s.wav", 1000, sr=48000, amp=amp)
    g = level_gain_db(src, -20.0)
    assert abs(g - 10.0) < 0.3
    apply_gain(src, tmp_path / "o.wav", g)
    assert abs(_rms_dbfs(tmp_path / "o.wav") + 20.0) <= 0.5


def test_level_gain_caps_peak(tmp_path: Path) -> None:
    amp = 10 ** (-3 / 20)
    n = 48000
    sq = amp * np.sign(np.sin(2 * np.pi * 100 * np.arange(n) / n))
    src = _write(tmp_path / "s.wav", sq, 48000)
    g = level_gain_db(src, -10.0)
    apply_gain(src, tmp_path / "o.wav", g)
    assert _peak_dbfs(tmp_path / "o.wav") <= -1.0 + 0.01


def test_level_gain_silence_is_zero(tmp_path: Path) -> None:
    src = _write(tmp_path / "z.wav", np.zeros(4800), 48000)
    assert level_gain_db(src, -20.0) == 0.0


def _bursts(path: Path, seconds: int = 20, sr: int = 48000) -> Path:
    t = np.arange(sr * seconds) / sr
    env = (np.floor(t) % 2 == 0).astype(np.float64)  # 1 s on, 1 s off
    return _write(path, 0.05 * np.sin(2 * np.pi * 300 * t) * env, sr)


def test_loudnorm_two_pass_hits_target(tmp_path: Path) -> None:
    src = _bursts(tmp_path / "m.wav")
    stats = measure_loudness(src, -16, -1, 11)
    assert math.isfinite(stats.input_i)
    dst = tmp_path / "o.flac"
    import subprocess

    args = build_loudnorm_args(src, dst, stats, i=-16, tp=-1, lra=11, sample_rate=48000,
                               channels=2, codec="flac")  # fmt: skip
    assert "-n" in args and "-y" not in args and any("linear=true" in a for a in args)
    subprocess.run(args, check=True, capture_output=True, stdin=subprocess.DEVNULL)
    info = sf.info(str(dst))
    assert (info.samplerate, info.channels, info.format) == (48000, 2, "FLAC")
    assert info.frames == sf.info(str(src)).frames
    assert abs(integrated_loudness(dst) + 16) <= 1.0
    assert _peak_dbfs(dst) <= -1.0 + 0.3


def test_measure_silence_is_minus_inf(tmp_path: Path) -> None:
    src = _write(tmp_path / "z.wav", np.zeros(48000 * 3), 48000)
    assert measure_loudness(src, -16, -1, 11).input_i == -math.inf
