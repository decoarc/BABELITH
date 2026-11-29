import pytest

from babelith.quality.text_metrics import cer, error_rate, normalize_text, wer


def test_wer_basic():
    assert wer("o gato preto", "o gato branco", "pt-BR") == pytest.approx(1 / 3)


def test_wer_ignores_case_and_punctuation():
    assert wer("First, the BIG shapes.", "first the big shapes", "en") == 0.0


def test_cer_ignores_script_and_punctuation():
    assert cer("先看大形，再画细节。", "先看大形再畫細節", "zh-CN") == 0.0
    assert cer("先看大形", "先看大型", "zh-CN") == pytest.approx(0.25)


def test_normalize_zh_removes_spaces_and_converts():
    assert normalize_text("畫 細節！", "zh-TW") == "画细节"


def test_error_rate_picks_metric_by_locale():
    assert error_rate("先看大形", "先看大形", "zh-CN") == ("cer", 0.0)
    assert error_rate("a b", "a c", "en")[0] == "wer"


def test_empty_reference_rejected():
    with pytest.raises(ValueError):
        wer("", "algo", "pt-BR")
