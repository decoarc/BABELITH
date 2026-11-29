"""Audio extraction to PCM WAV via FFmpeg (argument list, never a shell)."""

import os
import subprocess
from pathlib import Path

from babelith.media.ffprobe import FFmpegError


def _sec(ms: int) -> str:
    return f"{ms / 1000:.3f}"


def build_extract_args(
    src: Path,
    dst: Path,
    stream_index: int,
    sample_rate: int,
    channels: int,
    start_ms: int | None = None,
    duration_ms: int | None = None,
) -> list[str]:
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n"]
    if start_ms is not None:
        args += ["-ss", _sec(start_ms)]
    args += ["-i", str(src)]
    if duration_ms is not None:
        args += ["-t", _sec(duration_ms)]
    args += [
        "-map",
        f"0:{stream_index}",
        "-vn",
        "-sn",
        "-dn",
        "-c:a",
        "pcm_s16le",
        "-ar",
        str(sample_rate),
        "-ac",
        str(channels),
        "-f",
        "wav",
        str(dst),
    ]
    return args


def extract_audio(
    src: Path,
    dst: Path,
    stream_index: int,
    sample_rate: int,
    channels: int,
    start_ms: int | None = None,
    duration_ms: int | None = None,
) -> Path:
    if os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(dst)):
        raise ValueError("origem e destino são o mesmo arquivo")
    if dst.exists():
        raise FileExistsError(str(dst))
    partial = dst.with_name(dst.stem + ".partial" + dst.suffix)
    partial.unlink(missing_ok=True)
    args = build_extract_args(
        src, partial, stream_index, sample_rate, channels, start_ms, duration_ms
    )
    proc = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    if proc.returncode != 0:
        partial.unlink(missing_ok=True)
        raise FFmpegError("ffmpeg", proc.returncode, proc.stderr.decode("utf-8", "replace"))
    if dst.exists():
        partial.unlink(missing_ok=True)
        raise FileExistsError(str(dst))
    os.replace(partial, dst)
    return dst
