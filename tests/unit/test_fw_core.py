"""Pure helpers of the faster-whisper runtime (runtimes/faster_whisper/fw_core.py).

The module is loaded by path: it lives in the isolated runtime but imports only stdlib + numpy.
"""

import importlib.util
import wave
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

FW_CORE = Path(__file__).resolve().parents[2] / "runtimes" / "faster_whisper" / "fw_core.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fw_core", FW_CORE)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fw = _load()


def _wav(path: Path, samples: np.ndarray, rate: int = 16000) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.astype("<i2").tobytes())
    return path


def test_read_window_exact_samples(tmp_path: Path) -> None:
    ramp = (np.arange(48_000) % 30_000).astype(np.int16)
    wav = _wav(tmp_path / "rampa 明.wav", ramp)
    audio = fw.read_window(str(wav), 1000, 2000)
    assert audio.dtype == np.float32 and audio.shape == (16_000,)
    expected = ramp[16_000:32_000].astype(np.float32) / 32768.0
    assert np.array_equal(audio, expected)


def test_read_window_clips_at_end_of_file(tmp_path: Path) -> None:
    wav = _wav(tmp_path / "a.wav", np.zeros(16_000, dtype=np.int16))
    assert fw.read_window(str(wav), 500, 5000).shape == (8_000,)


def test_read_window_rejects_48k(tmp_path: Path) -> None:
    wav = _wav(tmp_path / "a.wav", np.zeros(4800, dtype=np.int16), rate=48_000)
    with pytest.raises(ValueError, match="16 kHz"):
        fw.read_window(str(wav), 0, 100)


def test_to_abs_clamps() -> None:
    assert fw.to_abs(1.2344, 2.5, 10_000, 20_000) == (11_234, 12_500)
    assert fw.to_abs(9.5, 11.0, 10_000, 20_000) == (19_500, 20_000)
    assert fw.to_abs(-0.2, 0.1, 10_000, 20_000) == (10_000, 10_100)


def test_is_oom_variants() -> None:
    assert fw.is_oom(RuntimeError("CUDA failed with error out of memory"))
    assert fw.is_oom(RuntimeError("CUDA_ERROR_OUT_OF_MEMORY"))
    assert fw.is_oom(MemoryError("cudaErrorMemoryAllocation"))
    assert not fw.is_oom(ValueError("bad input"))


def test_transcribe_kwargs_defaults_and_zh_prompt() -> None:
    params = {"model": "large-v3", "compute_type": "int8_float16", "device": "cuda",
              "batched": False, "beam_size": 5, "behavior": {},
              "initial_prompt": {"zh": "以下是普通话的句子。"}}  # fmt: skip
    kw = fw.transcribe_kwargs(params, "zh")
    assert kw["condition_on_previous_text"] is False and kw["vad_filter"] is True
    assert kw["temperature"] == [0.0, 0.2, 0.4, 0.6, 0.8, 1.0]
    assert kw["compression_ratio_threshold"] == 2.4 and kw["log_prob_threshold"] == -1.0
    assert kw["no_speech_threshold"] == 0.6 and kw["beam_size"] == 5
    assert kw["initial_prompt"] == "以下是普通话的句子。" and kw["language"] == "zh"
    for k in ("model", "compute_type", "device", "batched", "behavior"):
        assert k not in kw
    assert "initial_prompt" not in fw.transcribe_kwargs(params, "en")


def test_transcribe_kwargs_never_translate() -> None:
    assert fw.transcribe_kwargs({"task": "translate"}, "en")["task"] == "transcribe"


def test_transcribe_kwargs_profile_overrides_defaults() -> None:
    kw = fw.transcribe_kwargs({"condition_on_previous_text": True, "beam_size": 1}, None)
    assert kw["condition_on_previous_text"] is True and kw["beam_size"] == 1
    assert kw["language"] is None


def test_speech_samples_to_abs_ms() -> None:
    stamps = [{"start": 0, "end": 8000}, {"start": 16_000, "end": 40_000}]
    assert fw.speech_to_abs_ms(stamps, 10_000, 20_000) == [(10_000, 10_500), (11_000, 12_500)]
