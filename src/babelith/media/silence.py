"""Silence detection with FFmpeg ``silencedetect`` (CPU, no model) for chunk boundaries."""

from __future__ import annotations

import re
import subprocess
import wave
from pathlib import Path

from babelith.media.ffprobe import FFmpegError

_START = re.compile(r"silence_start:\s*(-?[0-9.]+)")
_END = re.compile(r"silence_end:\s*(-?[0-9.]+)")


def _wav_duration_ms(wav: Path) -> int:
    with wave.open(str(wav), "rb") as w:
        return w.getnframes() * 1000 // w.getframerate()


def build_silence_args(wav: Path, noise_db: int, min_ms: int) -> list[str]:
    return [
        "ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-n", "-i", str(wav),
        "-af", f"silencedetect=noise={noise_db}dB:d={min_ms / 1000:.3f}", "-f", "null", "-",
    ]  # fmt: skip


def detect_silences(wav: Path, noise_db: int = -35, min_ms: int = 300) -> list[tuple[int, int]]:
    """Silent intervals ``[start_ms, end_ms)`` of a PCM WAV, sorted; an open silence at the end
    of the file closes at the file duration."""
    duration = _wav_duration_ms(wav)
    cmd = build_silence_args(wav, noise_db, min_ms)
    proc = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    stderr = proc.stderr.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise FFmpegError("ffmpeg", proc.returncode, stderr)
    out: list[tuple[int, int]] = []
    start: int | None = None
    for line in stderr.splitlines():
        if (m := _START.search(line)) is not None:
            start = max(0, round(float(m.group(1)) * 1000))
        elif (m := _END.search(line)) is not None and start is not None:
            end = min(duration, round(float(m.group(1)) * 1000))
            if end > start:
                out.append((start, end))
            start = None
    if start is not None and duration > start:
        out.append((start, duration))
    return out
