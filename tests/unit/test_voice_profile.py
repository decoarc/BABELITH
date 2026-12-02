import hashlib
from pathlib import Path

import pytest

from babelith.domain.errors import BabelithError
from babelith.voices.profile import DEFAULT_RATE_SPS, add_voice, load_voice, save_rate


def _wav(tmp_path: Path) -> Path:
    src = tmp_path / "src" / "minha voz.wav"
    src.parent.mkdir()
    src.write_bytes(b"RIFF....WAVEfmt fake")
    return src


def test_add_copies_and_hashes(tmp_path: Path) -> None:
    voices = tmp_path / "voices"
    src = _wav(tmp_path)
    before = src.read_bytes()
    v = add_voice(voices, "minha-voz", src, "Olá, esta é a minha voz.", "gravada por mim")
    assert src.read_bytes() == before  # original untouched
    ref = Path(v.reference_wav)
    assert ref.parent == voices / "minha-voz" and ref.read_bytes() == before
    assert v.reference_sha256 == hashlib.sha256(before).hexdigest()
    assert v.locale == "pt-BR" and v.reference_text == "Olá, esta é a minha voz."
    assert load_voice(voices, "minha-voz") == v


def test_add_refuses_duplicate_with_exit5(tmp_path: Path) -> None:
    voices = tmp_path / "voices"
    src = _wav(tmp_path)
    add_voice(voices, "v1", src, "texto", "ok")
    with pytest.raises(BabelithError) as e:
        add_voice(voices, "v1", src, "texto", "ok")
    assert e.value.details.get("exit") == 5


def test_add_refuses_bad_id_and_missing_file(tmp_path: Path) -> None:
    voices = tmp_path / "voices"
    with pytest.raises(BabelithError):
        add_voice(voices, "../fora", _wav(tmp_path), "t", "ok")
    with pytest.raises(BabelithError):
        add_voice(voices, "v2", tmp_path / "nao-existe.wav", "t", "ok")


def test_uncalibrated_rate_and_save_rate_roundtrip(tmp_path: Path) -> None:
    voices = tmp_path / "voices"
    add_voice(voices, "v1", _wav(tmp_path), "texto", "ok")
    assert load_voice(voices, "v1").rate_for("omnivoice") == (DEFAULT_RATE_SPS, False)
    assert DEFAULT_RATE_SPS == 5.5
    save_rate(voices, "v1", "omnivoice", 5.83, 0.41, 20)
    v = load_voice(voices, "v1")
    assert v.rate_for("omnivoice") == (5.83, True)
    assert v.rate_for("qwen3_tts") == (DEFAULT_RATE_SPS, False)
    assert v.rates["omnivoice"].n == 20 and v.rates["omnivoice"].measured_at


def test_load_missing_voice_is_exit2(tmp_path: Path) -> None:
    with pytest.raises(BabelithError) as e:
        load_voice(tmp_path / "voices", "nenhuma")
    assert e.value.code.name == "INVALID_INPUT" and "nenhuma" in e.value.message
