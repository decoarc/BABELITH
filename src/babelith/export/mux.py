"""MKV mux (ADR 0007 §6): original video (copy) + PT-BR dub + original audio (copy) + SRT tracks.

Written to ``<name>.partial.mkv`` next to the target, verified (stream kinds and languages,
video packet hash, dub duration against the original audio), then renamed. Never overwrites;
any failure removes the partial file. Video is never re-encoded.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

from babelith.export.verify import (
    duration_within,
    raw_streams,
    stream_duration_ms,
    video_packet_hash,
)
from babelith.media.ffprobe import FFmpegError, ProbeResult, probe

DUB_TITLE = "Dublado PT-BR"
DUB_LANGUAGE = "por"
DURATION_TOLERANCE_MS = 100


class MuxVerificationError(RuntimeError):
    """The muxed file is not what was planned (the partial file was removed)."""


@dataclass(frozen=True)
class SubtitleTrack:
    path: Path
    language: str  # ISO 639-2: por, eng, chi
    title: str


@dataclass(frozen=True)
class MuxPlan:
    source: Path
    video: bool
    original_audio_index: int
    original_language: str
    dub_audio: Path
    dub_codec: Literal["flac", "aac"]
    dub_offset_ms: int
    subtitles: list[SubtitleTrack] = field(default_factory=list[SubtitleTrack])
    dropped: list[str] = field(default_factory=list[str])


@dataclass(frozen=True)
class MuxResult:
    path: Path
    streams: list[dict[str, Any]]
    video_hash: str | None
    dub_duration_ms: int
    original_duration_ms: int


def plan_mux(
    p: ProbeResult, source: Path, audio_index: int, dub_audio: Path,
    subtitles: Sequence[SubtitleTrack], codec: Literal["flac", "aac"], offset_ms: int,
    source_language: str,
) -> MuxPlan:  # fmt: skip
    """Map the first video stream and the selected audio; list every other stream as dropped."""
    from babelith.domain.iso639 import iso639_2

    videos = [s for s in p.streams if s.codec_type == "video"]
    first_video = videos[0].index if videos else None
    dropped: list[str] = []
    for s in p.streams:
        if s.index in (first_video, audio_index):
            continue
        kind = s.codec_type or "data"
        dropped.append(f"audio:{s.index} ({s.language or 'und'})" if kind == "audio"
                       else f"{kind}:{s.index}")  # fmt: skip
    return MuxPlan(source=source, video=first_video is not None, original_audio_index=audio_index,
                   original_language=iso639_2(source_language), dub_audio=dub_audio,
                   dub_codec=codec, dub_offset_ms=max(0, offset_ms), subtitles=list(subtitles),
                   dropped=dropped)  # fmt: skip


def build_mux_args(plan: MuxPlan, out_tmp: Path) -> list[str]:
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n"]
    args += ["-i", str(plan.source)]
    args += ["-itsoffset", f"{plan.dub_offset_ms / 1000:.3f}", "-i", str(plan.dub_audio)]
    for s in plan.subtitles:
        args += ["-i", str(s.path)]
    if plan.video:
        args += ["-map", "0:v:0"]
    args += ["-map", "1:a:0", "-map", f"0:{plan.original_audio_index}"]
    for k in range(len(plan.subtitles)):
        args += ["-map", f"{k + 2}:0"]
    args += ["-map_chapters", "0"]
    if plan.video:
        args += ["-c:v", "copy"]
    args += ["-c:a:0", plan.dub_codec, "-c:a:1", "copy"]
    if plan.dub_codec == "aac":
        args += ["-b:a:0", "192k"]
    args += ["-c:s", "srt"]
    args += ["-metadata:s:a:0", f"language={DUB_LANGUAGE}", "-metadata:s:a:0", f"title={DUB_TITLE}"]
    args += ["-metadata:s:a:1", f"language={plan.original_language}"]
    args += ["-metadata:s:a:1", "title=Original"]
    for k, s in enumerate(plan.subtitles):
        args += [f"-metadata:s:s:{k}", f"language={s.language}"]
        args += [f"-metadata:s:s:{k}", f"title={s.title}"]
        args += [f"-disposition:s:{k}", "0"]
    args += ["-disposition:a:0", "default", "-disposition:a:1", "0"]
    args += ["-f", "matroska", str(out_tmp)]
    return args


def _streams(p: ProbeResult) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for s in raw_streams(p.raw):
        tags = cast(dict[str, Any], s.get("tags") or {})
        disp = cast(dict[str, Any], s.get("disposition") or {})
        out.append({
            "index": int(s["index"]), "kind": str(s.get("codec_type", "")),
            "codec": str(s.get("codec_name", "")), "language": tags.get("language"),
            "title": tags.get("title"), "default": bool(disp.get("default", 0)),
        })  # fmt: skip
    return out


def _verify(plan: MuxPlan, partial: Path) -> MuxResult:
    p = probe(partial)
    streams = _streams(p)
    expected = ([("video", None)] if plan.video else []) + [
        ("audio", DUB_LANGUAGE), ("audio", plan.original_language),
        *(("subtitle", s.language) for s in plan.subtitles),
    ]  # fmt: skip
    got = [(s["kind"], s["language"] if s["kind"] != "video" else None) for s in streams]
    if got != expected:
        raise MuxVerificationError(f"faixas inesperadas no MKV: {got} (esperado {expected})")
    audio = [s for s in streams if s["kind"] == "audio"]
    if not audio[0]["default"] or audio[1]["default"] or audio[0]["codec"] != plan.dub_codec:
        raise MuxVerificationError("a faixa dublada não é a única faixa de áudio padrão")
    video_hash = None
    if plan.video:
        video_hash = video_packet_hash(partial)
        if video_hash != video_packet_hash(plan.source):
            raise MuxVerificationError("o vídeo do MKV difere do original (cópia não idêntica)")
    audio_raw = [s for s in raw_streams(p.raw) if s.get("codec_type") == "audio"]
    dub = stream_duration_ms(audio_raw[0]) or p.duration_ms
    orig = stream_duration_ms(audio_raw[1]) or p.duration_ms
    if not duration_within(dub, orig, DURATION_TOLERANCE_MS):
        raise MuxVerificationError(
            f"a dublagem dura {dub} ms e o áudio original {orig} ms (tolerância "
            f"{DURATION_TOLERANCE_MS} ms)"
        )
    return MuxResult(partial, streams, video_hash, dub, orig)


def mux(plan: MuxPlan, out_path: Path) -> MuxResult:
    if out_path.exists():
        raise FileExistsError(str(out_path))
    partial = out_path.with_name(out_path.stem + ".partial.mkv")
    partial.unlink(missing_ok=True)
    try:
        proc = subprocess.run(build_mux_args(plan, partial), capture_output=True,
                              stdin=subprocess.DEVNULL, check=False)  # fmt: skip
        if proc.returncode != 0:
            raise FFmpegError("ffmpeg", proc.returncode, proc.stderr.decode("utf-8", "replace"))
        res = _verify(plan, partial)
        if out_path.exists():
            raise FileExistsError(str(out_path))
        os.replace(partial, out_path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return MuxResult(out_path, res.streams, res.video_hash, res.dub_duration_ms,
                     res.original_duration_ms)  # fmt: skip
