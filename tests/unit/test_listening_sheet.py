import csv
import itertools
from pathlib import Path

import numpy as np
import soundfile as sf

from babelith.audio.qa import make_listening_sheet

_counter = itertools.count()


def make_wav(d: Path) -> Path:
    p = d / f"src_{next(_counter)}.wav"
    sf.write(p, np.zeros(480), 48000)
    return p


def test_listening_sheet_hides_engine(tmp_path: Path):
    wavs = [("omnivoice", "u1", make_wav(tmp_path)), ("qwen3_tts", "u1", make_wav(tmp_path))]
    sheet, key = make_listening_sheet(wavs, tmp_path / "out", seed=1)
    assert "omnivoice" not in sheet.read_text("utf-8") and "omnivoice" in key.read_text("utf-8")
    assert sheet.parent != key.parent or sheet.name != key.name


def test_listening_sheet_files_copied_and_keyed(tmp_path: Path):
    wavs = [("omnivoice", f"u{i}", make_wav(tmp_path)) for i in range(5)]
    sheet, key = make_listening_sheet(wavs, tmp_path / "out", seed=3)
    with sheet.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == [
        "file",
        "naturalidade_1a5",
        "inteligibilidade_1a5",
        "consistencia_1a5",
        "sotaque_ptbr_1a5",
        "notas",
    ]
    files = [r["file"] for r in rows]
    assert all((tmp_path / "out" / "audio" / f).exists() for f in files)
    assert all("omnivoice" not in f and "u1" not in f for f in files)
    with key.open(encoding="utf-8", newline="") as f:
        keyed = {r["file"]: r["utterance_id"] for r in csv.DictReader(f)}
    assert set(keyed) == set(files) and sorted(keyed.values()) == [f"u{i}" for i in range(5)]


def test_listening_sheet_seed_is_deterministic(tmp_path: Path):
    wavs = [("a", f"u{i}", make_wav(tmp_path)) for i in range(4)]
    s1, _ = make_listening_sheet(wavs, tmp_path / "o1", seed=9)
    s2, _ = make_listening_sheet(wavs, tmp_path / "o2", seed=9)
    assert s1.read_text("utf-8") == s2.read_text("utf-8")
