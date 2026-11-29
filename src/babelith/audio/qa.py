"""Audio QA (clipping, silence, duration) and the blind listening sheet."""

import csv
import random
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf  # pyright: ignore[reportMissingTypeStubs]


@dataclass(frozen=True)
class AudioStats:
    duration_ms: int
    sample_rate: int
    channels: int
    peak: float
    clipped_ratio: float
    silence_ratio: float


def analyze_wav(
    path: Path,
    clip_threshold: float = 0.999,
    silence_dbfs: float = -50.0,
    frame_ms: int = 20,
) -> AudioStats:
    """Stream the file in frame-aligned blocks; never loads the whole signal."""
    info = sf.info(str(path))
    sr, channels = int(info.samplerate), int(info.channels)
    frame = max(1, sr * frame_ms // 1000)
    block = frame * 500
    threshold = 10 ** (silence_dbfs / 20)
    total = clipped = frames = silent = 0
    peak = 0.0
    with sf.SoundFile(str(path)) as f:
        while True:
            data = f.read(block, dtype="float32", always_2d=True)
            if len(data) == 0:
                break
            total += len(data)
            mag = np.abs(data)
            peak = max(peak, float(mag.max()))
            clipped += int((mag >= clip_threshold).any(axis=1).sum())
            mono = data.mean(axis=1)
            n_full = len(mono) // frame
            chunks = [mono[: n_full * frame].reshape(n_full, frame)] if n_full else []
            if len(mono) % frame:
                chunks.append(mono[n_full * frame :].reshape(1, -1))
            for c in chunks:
                rms = np.sqrt(np.mean(np.square(c, dtype=np.float64), axis=1))
                frames += len(rms)
                silent += int((rms < threshold).sum())
    return AudioStats(
        duration_ms=round(total * 1000 / sr) if sr else 0,
        sample_rate=sr,
        channels=channels,
        peak=peak,
        clipped_ratio=clipped / total if total else 0.0,
        silence_ratio=silent / frames if frames else 0.0,
    )


SHEET_COLUMNS = [
    "file",
    "naturalidade_1a5",
    "inteligibilidade_1a5",
    "consistencia_1a5",
    "sotaque_ptbr_1a5",
    "notas",
]


def make_listening_sheet(
    items: Sequence[tuple[str, str, Path]], out_dir: Path, seed: int
) -> tuple[Path, Path]:
    """Copy wavs under random names and write the rating sheet and the answer key separately.

    ``items`` are ``(engine_id, utterance_id, wav)``. The key lives in ``out_dir/_key/`` so
    it can be kept away from the listener.
    """
    rng = random.Random(seed)
    audio_dir = out_dir / "audio"
    key_dir = out_dir / "_key"
    audio_dir.mkdir(parents=True, exist_ok=False)
    key_dir.mkdir(parents=True, exist_ok=False)
    order = list(items)
    rng.shuffle(order)
    names: list[str] = []
    used: set[str] = set()
    for _ in order:
        name = f"{rng.getrandbits(48):012x}.wav"
        while name in used:
            name = f"{rng.getrandbits(48):012x}.wav"
        used.add(name)
        names.append(name)
    for (_, _, wav), name in zip(order, names, strict=True):
        shutil.copyfile(wav, audio_dir / name)

    sheet = out_dir / "sheet.csv"
    key = key_dir / "key.csv"
    with sheet.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(SHEET_COLUMNS)
        for name in names:
            w.writerow([name, "", "", "", "", ""])
    with key.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["file", "engine_id", "utterance_id"])
        for (engine_id, utt_id, _), name in zip(order, names, strict=True):
            w.writerow([name, engine_id, utt_id])
    return sheet, key
