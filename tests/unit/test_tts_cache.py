from pathlib import Path

import numpy as np
import soundfile as sf

from babelith.dub.tts_cache import TTSCache, tts_cache_key


def _key(**kw: object) -> str:
    base: dict[str, object] = {
        "dub_text": "Olá.", "target_ms": None, "voice_sha": "a" * 64, "engine_id": "omnivoice",
        "model_revision": "r", "params": {}, "seed": 1,
    }  # fmt: skip
    base.update(kw)
    return tts_cache_key(**base)  # type: ignore[arg-type]


def _wav(path: Path, ms: int = 500) -> Path:
    sf.write(str(path), np.zeros(24 * ms, dtype=np.float32), 24_000, subtype="PCM_16")
    return path


def test_key_changes_with_every_input() -> None:
    k = _key()
    assert len(k) == 64
    assert len({k, _key(dub_text="Oi."), _key(voice_sha="b" * 64), _key(seed=2),
                _key(target_ms=900), _key(params={"num_step": 16}), _key(model_revision="s"),
                _key(engine_id="qwen3_tts")}) == 8  # fmt: skip


def test_put_get_roundtrip(tmp_path: Path) -> None:
    cache = TTSCache(tmp_path / "cache")
    key = _key()
    assert cache.get(key) is None
    take = cache.put(key, _wav(tmp_path / "x.wav"), duration_ms=500, sample_rate=24_000)
    assert take.path.is_file() and take.path.parent.parent == tmp_path / "cache" / "tts"
    got = cache.get(key)
    assert got is not None and (got.path, got.duration_ms, got.sample_rate) == (
        take.path,
        500,
        24_000,
    )


def test_partial_or_truncated_file_is_never_returned(tmp_path: Path) -> None:
    cache = TTSCache(tmp_path / "cache")
    key = _key()
    take = cache.put(key, _wav(tmp_path / "x.wav"), duration_ms=500, sample_rate=24_000)
    take.path.write_bytes(take.path.read_bytes()[:100])  # truncated after the fact
    assert cache.get(key) is None
    other = _key(seed=9)
    (take.path.parent / f"{other}.wav.123.partial").write_bytes(b"x")  # leftover temp
    assert cache.get(other) is None


def test_named_cache_has_its_own_dir_and_staging(tmp_path: Path) -> None:
    fit = TTSCache(tmp_path / "cache", "fit")
    assert fit.dir == tmp_path / "cache" / "fit"
    assert fit.staging_dir == tmp_path / "cache" / "fit" / "staging"
    take = fit.put(_key(), _wav(tmp_path / "x.wav"), duration_ms=500, sample_rate=24_000)
    assert take.path.parent.parent == tmp_path / "cache" / "fit"
    assert TTSCache(tmp_path / "cache").get(_key()) is None


def test_meta_roundtrip(tmp_path: Path) -> None:
    cache = TTSCache(tmp_path / "cache", "fit")
    cache.put(_key(), _wav(tmp_path / "x.wav"), duration_ms=500, sample_rate=48_000,
              meta={"gain_db": -3.5})  # fmt: skip
    got = cache.get(_key())
    assert got is not None and got.meta == {"gain_db": -3.5}
