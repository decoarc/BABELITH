"""MKV mux: original video (copy) + original audio (copy) + PT-BR dub (FLAC) + SRT tracks."""

import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from babelith.media.ffprobe import FFmpegError, probe


@dataclass(frozen=True)
class SubtitleTrack:
    path: Path
    language: str  # ISO 639-2: por, eng, chi
    title: str


def build_mux_args(
    video: Path,
    original_audio_index: int,
    dub_audio: Path,
    subtitles: Sequence[SubtitleTrack],
    out_tmp: Path,
    original_language: str | None,
    dub_language: str = "por",
) -> list[str]:
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n"]
    args += ["-i", str(video), "-i", str(dub_audio)]
    for s in subtitles:
        args += ["-i", str(s.path)]
    args += ["-map", "0:v:0", "-map", f"0:{original_audio_index}", "-map", "1:a:0"]
    for k in range(len(subtitles)):
        args += ["-map", f"{k + 2}:0"]
    args += ["-c:v", "copy", "-c:a:0", "copy", "-c:a:1", "flac", "-c:s", "srt"]
    if original_language:
        args += ["-metadata:s:a:0", f"language={original_language}"]
    args += ["-metadata:s:a:0", "title=Original"]
    args += ["-metadata:s:a:1", f"language={dub_language}"]
    args += ["-metadata:s:a:1", "title=Dublado PT-BR"]
    for k, s in enumerate(subtitles):
        args += [f"-metadata:s:s:{k}", f"language={s.language}"]
        args += [f"-metadata:s:s:{k}", f"title={s.title}"]
    args += ["-disposition:a:0", "0", "-disposition:a:1", "default"]
    args += ["-f", "matroska", str(out_tmp)]
    return args


def mux(
    video: Path,
    original_audio_index: int,
    dub_audio: Path,
    subtitles: Sequence[SubtitleTrack],
    out_path: Path,
    original_language: str | None,
) -> Path:
    if out_path.exists():
        raise FileExistsError(str(out_path))
    partial = out_path.with_suffix(".partial.mkv")
    partial.unlink(missing_ok=True)
    args = build_mux_args(
        video, original_audio_index, dub_audio, subtitles, partial, original_language
    )
    try:
        proc = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False)
        if proc.returncode != 0:
            raise FFmpegError("ffmpeg", proc.returncode, proc.stderr.decode("utf-8", "replace"))
        kinds = [s.codec_type for s in probe(partial).streams]
        expected = ["video", "audio", "audio"] + ["subtitle"] * len(subtitles)
        if sorted(kinds) != sorted(expected):
            raise FFmpegError("ffprobe", 0, f"faixas inesperadas no MKV: {kinds}")
        if out_path.exists():
            raise FileExistsError(str(out_path))
        os.replace(partial, out_path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return out_path
