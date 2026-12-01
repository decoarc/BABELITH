from pathlib import Path

import pytest

from babelith.domain.errors import BabelithError, ErrorCode
from babelith.engines.registry import load_registry, require_model

REPO = Path(__file__).resolve().parents[2]
ENGINES = REPO / "config" / "engines.yaml"


def _fw():
    return load_registry(ENGINES)["faster_whisper"]


def test_faster_whisper_registered_as_gpu_runtime() -> None:
    d = _fw()
    assert d.kind == "runtime" and d.stage == "asr" and d.gpu and d.runtime == "faster_whisper"
    assert d.entry == "fw_engine.py" and d.launcher == "uv"
    assert set(d.models) == {"large-v3", "large-v3-turbo", "faster-whisper-tiny"}


def test_require_model_returns_dir(tmp_path: Path) -> None:
    (tmp_path / "large-v3").mkdir()
    (tmp_path / "large-v3" / "model.bin").write_bytes(b"x")
    spec, path = require_model(_fw(), "large-v3", tmp_path)
    assert spec.model_revision == "edaa852ec7e145841d8ffdb056a99866b5f0a478"
    assert path == tmp_path / "large-v3"


def test_require_model_missing_weights_is_model_not_installed(tmp_path: Path) -> None:
    with pytest.raises(BabelithError) as e:
        require_model(_fw(), "large-v3", tmp_path)
    assert e.value.code is ErrorCode.MODEL_NOT_INSTALLED


def test_require_model_without_root_is_model_not_installed() -> None:
    with pytest.raises(BabelithError) as e:
        require_model(_fw(), "large-v3", None)
    assert e.value.code is ErrorCode.MODEL_NOT_INSTALLED


def test_require_model_unknown_id(tmp_path: Path) -> None:
    with pytest.raises(BabelithError) as e:
        require_model(_fw(), "medium", tmp_path)
    assert e.value.code is ErrorCode.MODEL_NOT_INSTALLED


def test_fake_model_needs_no_weights() -> None:
    spec, path = require_model(load_registry(ENGINES)["fake_asr"], "fake", None)
    assert spec.model_id == "fake" and path is None


def test_profiles_carry_chunking_and_model() -> None:
    from babelith.config.settings import load_profile

    for name, model in (("balanced", "large-v3"), ("fast", "large-v3-turbo"), ("fake", "fake")):
        p = load_profile(name, REPO / "config" / "profiles")
        assert p.params["asr"]["model"] == model
        assert p.params["chunking"]["target_ms"] > 0
    b = load_profile("balanced", REPO / "config" / "profiles").params["asr"]
    assert b["condition_on_previous_text"] is False and b["compute_type"] == "int8_float16"
    assert b["beam_size"] == 5 and b["vad_filter"] is True and b["batched"] is False


def test_hy_mt2_registered_with_config_marker(tmp_path: Path) -> None:
    hy = load_registry(ENGINES)["hy_mt2"]
    assert hy.stage == "translate" and hy.gpu and hy.entry == "hy_engine.py"
    assert hy.models["hy-mt2-7b"].marker == "config.json"
    (tmp_path / "hy-mt2-7b").mkdir()
    with pytest.raises(BabelithError) as e:
        require_model(hy, "hy-mt2-7b", tmp_path)
    assert e.value.code is ErrorCode.MODEL_NOT_INSTALLED
    (tmp_path / "hy-mt2-7b" / "config.json").write_text("{}")
    spec, path = require_model(hy, "hy-mt2-7b", tmp_path)
    assert spec.model_revision == "9b0eb4e8f001def3e5ff6469a0ac96fdb39ec223"
    assert path == tmp_path / "hy-mt2-7b"


def test_profiles_carry_translate_sentences_subtitles() -> None:
    from babelith.config.settings import load_profile

    models = {"balanced": "hy-mt2-7b", "fast": "hy-mt2-1.8b", "fake": "fake"}
    for name, model in models.items():
        p = load_profile(name, REPO / "config" / "profiles")
        assert p.params["translate"]["model"] == model
        assert p.params["translate"]["seed"] == 1234
        assert p.params["sentences"]["pause_ms"] == 700
        assert p.params["subtitles"]["max_chars"] == 42
        assert p.params["glossary"]["id"] == "digital-painting-en-zh-ptbr"
