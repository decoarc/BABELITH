from pathlib import Path

import numpy as np
import soundfile as sf

from babelith.audio.qa import analyze_wav


def test_analyze_detects_clipping_and_silence(tmp_path: Path):
    sr = 48000
    x = np.concatenate([np.zeros(sr), np.clip(np.sin(np.arange(sr) / 3) * 1.5, -1, 1)])
    sf.write(tmp_path / "a.wav", x, sr)
    s = analyze_wav(tmp_path / "a.wav")
    assert s.duration_ms == 2000 and s.sample_rate == sr and s.channels == 1
    assert s.clipped_ratio > 0.1 and 0.45 <= s.silence_ratio <= 0.55
    assert s.peak > 0.99


def test_analyze_empty_audio(tmp_path: Path):
    sf.write(tmp_path / "e.wav", np.zeros(0), 48000)
    s = analyze_wav(tmp_path / "e.wav")
    assert s.duration_ms == 0 and s.clipped_ratio == 0 and s.silence_ratio == 0


def test_analyze_clean_tone(tmp_path: Path):
    sr = 16000
    sf.write(tmp_path / "t ç.wav", 0.3 * np.sin(np.arange(sr) * 0.1), sr)
    s = analyze_wav(tmp_path / "t ç.wav")
    assert s.clipped_ratio == 0 and s.silence_ratio == 0 and s.duration_ms == 1000
