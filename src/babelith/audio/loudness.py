"""Two-pass EBU R128 loudness normalization with FFmpeg ``loudnorm`` (ADR 0007 §4).

Pass 1 measures (``print_format=json``, parsed from the last ``{…}`` block of stderr); pass 2
applies the measured values with ``linear=true``. ``ebur128`` re-measures for verification.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from babelith.media.ffprobe import FFmpegError


@dataclass(frozen=True)
class LoudnessStats:
    input_i: float  # -inf for digital silence
    input_tp: float
    input_lra: float
    input_thresh: float
    target_offset: float


def _run(args: list[str]) -> str:
    proc = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    stderr = proc.stderr.decode("utf-8", "replace")
    if proc.returncode != 0:
        raise FFmpegError("ffmpeg", proc.returncode, stderr)
    return stderr


def _loudnorm(i: float, tp: float, lra: float) -> str:
    return f"loudnorm=I={i:g}:TP={tp:g}:LRA={lra:g}"


def measure_loudness(src: Path, i: float, tp: float, lra: float) -> LoudnessStats:
    af = f"{_loudnorm(i, tp, lra)}:print_format=json"
    stderr = _run(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-n", "-i", str(src),
                   "-af", af, "-f", "null", "-"])  # fmt: skip
    start = stderr.rfind("{")
    end = stderr.rfind("}")
    if start < 0 or end < start:
        raise FFmpegError("ffmpeg", 0, "loudnorm não imprimiu as medidas")
    data = json.loads(stderr[start : end + 1])
    return LoudnessStats(
        input_i=float(data["input_i"]), input_tp=float(data["input_tp"]),
        input_lra=float(data["input_lra"]), input_thresh=float(data["input_thresh"]),
        target_offset=float(data["target_offset"]),
    )  # fmt: skip


def _num(x: float) -> str:
    if not math.isfinite(x):
        raise ValueError("medida de loudness não finita")
    return f"{x:.2f}"


def build_loudnorm_args(
    src: Path, dst: Path, stats: LoudnessStats, *, i: float, tp: float, lra: float,
    sample_rate: int, channels: int, codec: Literal["flac", "pcm_s16le"],
) -> list[str]:  # fmt: skip
    af = (f"{_loudnorm(i, tp, lra)}:measured_I={_num(stats.input_i)}"
          f":measured_TP={_num(stats.input_tp)}:measured_LRA={_num(stats.input_lra)}"
          f":measured_thresh={_num(stats.input_thresh)}:offset={_num(stats.target_offset)}"
          f":linear=true,aresample={sample_rate}")  # fmt: skip
    return ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n", "-i", str(src),
            "-af", af, "-ac", str(channels), "-ar", str(sample_rate), "-c:a", codec,
            "-sample_fmt", "s16", str(dst)]  # fmt: skip


_I_RE = re.compile(r"I:\s+(-?(?:\d+(?:\.\d+)?|inf))\s+LUFS")


def integrated_loudness(src: Path) -> float:
    """Integrated loudness (LUFS) of ``src`` from FFmpeg's ``ebur128`` summary."""
    stderr = _run(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-n", "-i", str(src),
                   "-af", "ebur128=framelog=verbose", "-f", "null", "-"])  # fmt: skip
    found = _I_RE.findall(stderr)
    if not found:
        raise FFmpegError("ffmpeg", 0, "ebur128 não imprimiu o loudness integrado")
    return float(found[-1])
