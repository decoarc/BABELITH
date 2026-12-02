"""Energy-based speech onsets (spec §5.5: anchor dubbed utterances on detected speech).

The transcript does not keep the ASR's VAD, so the core measures onsets itself on the extracted
16 kHz WAV: 20 ms frames, RMS above ``threshold_db`` dBFS, a run of at least ``min_speech_ms``.
Streamed in blocks; the whole file is never loaded.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf  # pyright: ignore[reportMissingTypeStubs]


def speech_onsets(
    wav: Path, frame_ms: int = 20, threshold_db: float = -40.0, min_speech_ms: int = 60
) -> list[int]:
    """Start (ms) of every speech run: ``min_speech_ms`` of frames above the threshold."""
    info = sf.info(str(wav))
    sr = int(info.samplerate)
    frame = max(1, sr * frame_ms // 1000)
    need = max(1, -(-min_speech_ms // frame_ms))
    threshold = 10 ** (threshold_db / 20)
    onsets: list[int] = []
    run_start, run_len, index = -1, 0, 0
    for block in sf.blocks(str(wav), blocksize=frame * 500, dtype="float32", always_2d=True):
        mono = block.mean(axis=1)
        n = mono.size // frame
        if n == 0:
            continue
        frames = mono[: n * frame].reshape(n, frame)
        rms = np.sqrt(np.mean(frames * frames, axis=1))
        for loud in rms > threshold:
            if loud:
                if run_len == 0:
                    run_start = index
                run_len += 1
                if run_len == need:
                    onsets.append(run_start * frame_ms)
            else:
                run_len = 0
            index += 1
    return onsets
