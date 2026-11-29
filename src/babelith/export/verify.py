"""Export verification helpers."""

import re
import subprocess
from pathlib import Path

from babelith.media.ffprobe import FFmpegError

_HEX64 = re.compile(r"[0-9a-fA-F]{64}")


def parse_streamhash(output: str) -> str:
    """Hash of stream 0 from ``-f streamhash`` output.

    FFmpeg <= 7 prints ``0,v,SHA256=<hex>``; FFmpeg 9 prints ``#`` header lines (including an
    ``#extradata`` hash that must be ignored) followed by ``0, <size>, <hex>``.
    """
    for line in output.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = _HEX64.search(line.rsplit(",", 1)[-1])
        if m is not None:
            return m.group(0).lower()
    raise ValueError(f"streamhash sem SHA-256: {output[:300]!r}")


def video_packet_hash(path: Path) -> str:
    """SHA-256 over the first video stream's packets (container independent with -c copy)."""
    args = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-i", str(path), "-map", "0:v:0", "-c", "copy",
        "-f", "streamhash", "-hash", "sha256", "-",
    ]  # fmt: skip
    proc = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    if proc.returncode != 0:
        raise FFmpegError("ffmpeg", proc.returncode, proc.stderr.decode("utf-8", "replace"))
    return parse_streamhash(proc.stdout.decode("utf-8", "replace"))


def duration_within(dub_ms: int, original_ms: int, tolerance_ms: int = 100) -> bool:
    return abs(dub_ms - original_ms) <= tolerance_ms
