"""Place TTS clips on the dub track by absolute time (M0: no fit; overlaps are reported).

The output is mono PCM16 written block by block; the full track is never held in memory.
"""

import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf  # pyright: ignore[reportMissingTypeStubs]


def ms_to_sample(ms: int, sample_rate: int) -> int:
    """Deterministic half-up rounding."""
    return (ms * sample_rate + 500) // 1000


@dataclass(frozen=True)
class PlacedClip:
    id: str
    start_ms: int
    wav_path: Path


@dataclass(frozen=True)
class TimelineReport:
    total_samples: int
    overlaps: list[tuple[str, str, int]]
    truncated: list[tuple[str, int]] = field(default_factory=lambda: [])


@dataclass(frozen=True)
class _Clip:
    id: str
    start: int
    frames: int
    path: Path


def render_timeline(
    clips: Sequence[PlacedClip],
    duration_ms: int,
    out_path: Path,
    sample_rate: int = 48_000,
    block_s: int = 10,
) -> TimelineReport:
    if out_path.exists():
        raise FileExistsError(str(out_path))
    placed: list[_Clip] = []
    for c in clips:
        info = sf.info(str(c.wav_path))
        if info.samplerate != sample_rate:
            raise ValueError(f"{c.id}: sample rate {info.samplerate} != {sample_rate}")
        if info.channels != 1:
            raise ValueError(f"{c.id}: {info.channels} canais; esperado mono")
        placed.append(_Clip(c.id, ms_to_sample(c.start_ms, sample_rate), info.frames, c.wav_path))
    placed.sort(key=lambda c: c.start)

    total = ms_to_sample(duration_ms, sample_rate)
    overlaps: list[tuple[str, str, int]] = []
    for prev, nxt in zip(placed, placed[1:], strict=False):
        over = prev.start + prev.frames - nxt.start
        if over > 0:
            overlaps.append((prev.id, nxt.id, round(over * 1000 / sample_rate)))
    truncated = [
        (c.id, round((c.start + c.frames - total) * 1000 / sample_rate))
        for c in placed
        if c.start + c.frames > total
    ]

    partial = out_path.with_name(out_path.stem + ".partial" + out_path.suffix)
    partial.unlink(missing_ok=True)
    block = max(1, block_s * sample_rate)
    try:
        with sf.SoundFile(
            str(partial), "w", samplerate=sample_rate, channels=1, subtype="PCM_16", format="WAV"
        ) as out:
            for b0 in range(0, total, block):
                b1 = min(total, b0 + block)
                buf = np.zeros(b1 - b0, dtype=np.float32)
                for c in placed:
                    s0, s1 = max(b0, c.start), min(b1, c.start + c.frames)
                    if s0 >= s1:
                        continue
                    with sf.SoundFile(str(c.path)) as src:
                        src.seek(s0 - c.start)
                        data = src.read(s1 - s0, dtype="float32")
                    buf[s0 - b0 : s0 - b0 + len(data)] += data
                np.clip(buf, -1.0, 1.0, out=buf)
                out.write(buf)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    os.replace(partial, out_path)
    return TimelineReport(total_samples=total, overlaps=overlaps, truncated=truncated)
