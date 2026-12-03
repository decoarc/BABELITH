"""Per-take fit operations (ADR 0007 §2): ``atempo`` render to 48 kHz mono and level gain.

FFmpeg runs as an argument list with ``-nostdin -n``; outputs go to a ``.partial`` name and are
renamed only when complete. Level math streams the WAV in blocks (numpy), never whole files.
"""

from __future__ import annotations

import math
import os
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf  # pyright: ignore[reportMissingTypeStubs]

from babelith.media.ffprobe import FFmpegError

BLOCK_S = 10
_INT16_MAX = 32767 / 32768


def _partial(dst: Path) -> Path:
    return dst.with_name(dst.stem + ".partial" + dst.suffix)


def build_atempo_args(src: Path, dst: Path, tempo: float, sample_rate: int = 48000) -> list[str]:
    """``tempo == 1.0`` only resamples; otherwise ``atempo`` (pitch kept) then resample."""
    af = f"aresample={sample_rate}" if tempo == 1.0 else f"atempo={tempo:g},aresample={sample_rate}"
    return ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n", "-i", str(src),
            "-af", af, "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le", "-f", "wav",
            str(dst)]  # fmt: skip


def render_take(src: Path, dst: Path, tempo: float, sample_rate: int = 48000) -> int:
    """Render ``src`` at ``tempo`` into ``dst``; returns the measured duration in ms."""
    if dst.exists():
        raise FileExistsError(str(dst))
    partial = _partial(dst)
    partial.unlink(missing_ok=True)
    proc = subprocess.run(build_atempo_args(src, partial, tempo, sample_rate),
                          capture_output=True, stdin=subprocess.DEVNULL, check=False)  # fmt: skip
    if proc.returncode != 0:
        partial.unlink(missing_ok=True)
        raise FFmpegError("ffmpeg", proc.returncode, proc.stderr.decode("utf-8", "replace"))
    if dst.exists():
        partial.unlink(missing_ok=True)
        raise FileExistsError(str(dst))
    os.replace(partial, dst)
    info = sf.info(str(dst))
    return round(int(info.frames) * 1000 / int(info.samplerate))


def level_gain_db(wav: Path, rms_target_dbfs: float, peak_cap_dbfs: float = -1.0) -> float:
    """Gain (dB) that brings the RMS to ``rms_target_dbfs`` without the sample peak passing
    ``peak_cap_dbfs``. 0.0 for digital silence."""
    total = 0
    sq = 0.0
    peak = 0.0
    info = sf.info(str(wav))
    with sf.SoundFile(str(wav)) as f:
        while True:
            x = f.read(int(info.samplerate) * BLOCK_S, dtype="float64", always_2d=True)
            if len(x) == 0:
                break
            total += x.size
            sq += float(np.square(x).sum())
            peak = max(peak, float(np.abs(x).max()))
    if total == 0 or peak == 0.0 or sq == 0.0:
        return 0.0
    rms_db = 10 * math.log10(sq / total)
    peak_db = 20 * math.log10(peak)
    return round(min(rms_target_dbfs - rms_db, peak_cap_dbfs - peak_db), 3)


def apply_gain(src: Path, dst: Path, gain_db: float, max_frames: int | None = None) -> None:
    """PCM16 copy of ``src`` scaled by ``gain_db``, clipped to the int16 range; at most
    ``max_frames`` frames (the slot the fit planned) when given."""
    if dst.exists():
        raise FileExistsError(str(dst))
    partial = _partial(dst)
    partial.unlink(missing_ok=True)
    g = 10 ** (gain_db / 20)
    info = sf.info(str(src))
    sr, ch = int(info.samplerate), int(info.channels)
    try:
        with (
            sf.SoundFile(str(src)) as fin,
            sf.SoundFile(
                str(partial), "w", samplerate=sr, channels=ch, subtype="PCM_16", format="WAV"
            ) as fout,
        ):
            left = max_frames if max_frames is not None else -1
            while left != 0:
                n = sr * BLOCK_S if left < 0 else min(sr * BLOCK_S, left)
                x = fin.read(n, dtype="float64", always_2d=True)
                if len(x) == 0:
                    break
                if left > 0:
                    left -= len(x)
                fout.write(np.clip(x * g, -1.0, _INT16_MAX))
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    os.replace(partial, dst)
