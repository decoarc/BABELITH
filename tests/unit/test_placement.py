from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from babelith.timeline.placement import PlacedClip, ms_to_sample, render_timeline


def write_wav(path: Path, data: np.ndarray, sr: int) -> Path:
    sf.write(path, data, sr, subtype="PCM_16")
    return path


def test_ms_to_sample():
    assert ms_to_sample(500, 48000) == 24000
    assert ms_to_sample(1, 44100) == 44
    assert ms_to_sample(10, 44050) == 441  # 440.5 -> half-up


def test_render_places_by_absolute_time(tmp_path: Path):
    clip = write_wav(tmp_path / "c.wav", np.full(4800, 0.5), 48000)  # 100 ms
    rep = render_timeline([PlacedClip("u1", 500, clip)], 2000, tmp_path / "o.wav")
    y, _sr = sf.read(tmp_path / "o.wav")
    assert len(y) == 96000 and rep.total_samples == 96000
    assert np.all(y[:24000] == 0) and abs(y[24000] - 0.5) < 1e-3 and np.all(y[28800:] == 0)


def test_render_spans_block_boundaries(tmp_path: Path):
    clip = write_wav(tmp_path / "c.wav", np.full(48000, 0.25), 48000)  # 1 s
    render_timeline([PlacedClip("u1", 500, clip)], 3000, tmp_path / "o.wav", block_s=1)
    y, _ = sf.read(tmp_path / "o.wav")
    assert np.allclose(y[24000:72000], 0.25, atol=1e-3) and np.all(y[72000:] == 0)


def test_render_reports_overlap(tmp_path: Path):
    c = write_wav(tmp_path / "c.wav", np.full(48000, 0.1), 48000)  # 1 s
    rep = render_timeline(
        [PlacedClip("a", 0, c), PlacedClip("b", 500, c)], 3000, tmp_path / "o.wav"
    )
    assert rep.overlaps == [("a", "b", 500)]
    y, _ = sf.read(tmp_path / "o.wav")
    assert abs(y[30000] - 0.2) < 1e-3  # summed, not dropped


def test_render_silence_only(tmp_path: Path):
    assert render_timeline([], 1000, tmp_path / "o.wav").total_samples == 48000


def test_render_rejects_wrong_rate(tmp_path: Path):
    c = write_wav(tmp_path / "c.wav", np.zeros(100), 16000)
    with pytest.raises(ValueError):
        render_timeline([PlacedClip("a", 0, c)], 1000, tmp_path / "o.wav")


def test_render_rejects_stereo(tmp_path: Path):
    c = write_wav(tmp_path / "c.wav", np.zeros((100, 2)), 48000)
    with pytest.raises(ValueError):
        render_timeline([PlacedClip("a", 0, c)], 1000, tmp_path / "o.wav")


def test_render_reports_clip_past_end(tmp_path: Path):
    c = write_wav(tmp_path / "c.wav", np.full(48000, 0.1), 48000)
    rep = render_timeline([PlacedClip("a", 500, c)], 1000, tmp_path / "o.wav")
    assert rep.total_samples == 48000 and rep.truncated == [("a", 500)]


def test_render_refuses_existing_output(tmp_path: Path):
    (tmp_path / "o.wav").write_bytes(b"")
    with pytest.raises(FileExistsError):
        render_timeline([], 1000, tmp_path / "o.wav")
