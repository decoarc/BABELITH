"""Export verification helpers."""

import json
import re
import subprocess
from pathlib import Path
from typing import Any, cast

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


def stream_duration_ms(raw_stream: dict[str, Any]) -> int | None:
    """Duration of one ffprobe stream: ``duration`` or the Matroska ``DURATION`` tag."""
    d = raw_stream.get("duration")
    if d not in (None, "N/A"):
        return round(float(str(d)) * 1000)
    tags: dict[str, Any] = raw_stream.get("tags") or {}
    tag = next((str(v) for k, v in tags.items() if k.upper().startswith("DURATION")), None)
    if tag is None:
        return None
    h, m, s = tag.split(":")
    return round((int(h) * 3600 + int(m) * 60 + float(s)) * 1000)


def chapter_count(path: Path) -> int:
    args = ["ffprobe", "-v", "error", "-print_format", "json", "-show_chapters", str(path)]
    proc = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    if proc.returncode != 0:
        raise FFmpegError("ffprobe", proc.returncode, proc.stderr.decode("utf-8", "replace"))
    data: dict[str, Any] = json.loads(proc.stdout.decode("utf-8"))
    return len(data.get("chapters") or [])


def raw_streams(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """The ``streams`` of ffprobe JSON, typed."""
    return cast(list[dict[str, Any]], raw.get("streams") or [])
