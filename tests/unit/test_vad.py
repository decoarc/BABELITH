from pathlib import Path

import numpy as np
import soundfile as sf

from babelith.audio.vad import speech_onsets


def _wav(path: Path, spans_ms: list[tuple[int, int]], total_ms: int, sr: int = 16_000) -> Path:
    x = np.zeros(total_ms * sr // 1000, dtype=np.float32)
    t = np.arange(x.size) / sr
    for a, b in spans_ms:
        i, j = a * sr // 1000, b * sr // 1000
        x[i:j] = 0.3 * np.sin(2 * np.pi * 220 * t[i:j])
    sf.write(str(path), x, sr, subtype="PCM_16")
    return path


def test_onsets_of_two_tones(tmp_path: Path) -> None:
    wav = _wav(tmp_path / "a.wav", [(1000, 1500), (2500, 3000)], 4000)
    on = speech_onsets(wav)
    assert len(on) == 2
    assert abs(on[0] - 1000) <= 20 and abs(on[1] - 2500) <= 20


def test_short_click_is_not_speech_and_silence_has_none(tmp_path: Path) -> None:
    wav = _wav(tmp_path / "b.wav", [(500, 520), (2000, 2600)], 3000)
    assert [abs(o - 2000) <= 20 for o in speech_onsets(wav)] == [True]
    assert speech_onsets(_wav(tmp_path / "c.wav", [], 1000)) == []


def test_speech_from_time_zero(tmp_path: Path) -> None:
    on = speech_onsets(_wav(tmp_path / "d.wav", [(0, 800)], 1500))
    assert on == [0]
