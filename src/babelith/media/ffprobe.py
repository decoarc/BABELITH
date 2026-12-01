"""FFprobe wrapper and audio-stream selection."""

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast


class FFmpegError(RuntimeError):
    def __init__(self, tool: str, returncode: int, stderr: str) -> None:
        super().__init__(f"{tool} saiu com código {returncode}: {stderr[-2000:]}")
        self.tool = tool
        self.returncode = returncode
        self.stderr = stderr


class NoAudioStream(Exception):
    code = "NO_AUDIO_STREAM"


@dataclass(frozen=True)
class StreamInfo:
    index: int
    codec_type: str
    codec_name: str
    language: str | None
    default: bool
    channels: int | None
    sample_rate: int | None
    start_time_ms: int | None


@dataclass(frozen=True)
class ProbeResult:
    duration_ms: int
    format_name: str
    streams: list[StreamInfo]
    raw: dict[str, Any]
    start_time_ms: int | None = None


def _seconds_to_ms(value: object) -> int | None:
    if value is None:
        return None
    try:
        return round(float(str(value)) * 1000)
    except ValueError:
        return None


def _int_or_none(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value))
    except ValueError:
        return None


def _parse_stream(s: dict[str, Any]) -> StreamInfo:
    tags = cast(dict[str, Any], s.get("tags") or {})
    disposition = cast(dict[str, Any], s.get("disposition") or {})
    lang = tags.get("language")
    return StreamInfo(
        index=int(s["index"]),
        codec_type=str(s.get("codec_type", "")),
        codec_name=str(s.get("codec_name", "")),
        language=str(lang) if lang else None,
        default=bool(disposition.get("default", 0)),
        channels=_int_or_none(s.get("channels")),
        sample_rate=_int_or_none(s.get("sample_rate")),
        start_time_ms=_seconds_to_ms(s.get("start_time")),
    )


def probe(path: Path) -> ProbeResult:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    stderr = proc.stderr.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise FFmpegError("ffprobe", proc.returncode, stderr)
    raw = cast(dict[str, Any], json.loads(proc.stdout.decode("utf-8")))
    duration = _seconds_to_ms(cast(dict[str, Any], raw.get("format") or {}).get("duration"))
    if duration is None:
        raise FFmpegError("ffprobe", 0, f"duração ausente em {path}")
    return probe_from_raw(raw)


def probe_from_raw(raw: dict[str, Any]) -> ProbeResult:
    """Rebuild a ProbeResult from stored ffprobe JSON (``MediaAsset.probe_json``)."""
    fmt = cast(dict[str, Any], raw.get("format") or {})
    streams = [_parse_stream(s) for s in cast(list[dict[str, Any]], raw.get("streams") or [])]
    return ProbeResult(
        duration_ms=_seconds_to_ms(fmt.get("duration")) or 0,
        format_name=str(fmt.get("format_name", "")),
        streams=streams,
        raw=raw,
        start_time_ms=_seconds_to_ms(fmt.get("start_time")),
    )


def select_audio_stream(p: ProbeResult, override: int | None = None) -> StreamInfo:
    audio = [s for s in p.streams if s.codec_type == "audio"]
    if override is not None:
        for s in audio:
            if s.index == override:
                return s
        raise NoAudioStream(f"faixa {override} não existe ou não é de áudio")
    if not audio:
        raise NoAudioStream("arquivo sem faixa de áudio")
    for s in audio:
        if s.default:
            return s
    return audio[0]


def audio_timeline_offset_ms(p: ProbeResult, stream_index: int) -> int:
    """Where sample 0 of the extracted audio sits on the media timeline (spec §5.1).

    FFmpeg drops a leading gap when writing WAV, so a track that starts after the container
    origin must be shifted back by this much when its times are placed on the video.
    Missing start times count as 0; a track starting before the origin is clamped to 0.
    """
    stream = next((s for s in p.streams if s.index == stream_index), None)
    stream_start = stream.start_time_ms if stream is not None else None
    return max(0, (stream_start or 0) - (p.start_time_ms or 0))
