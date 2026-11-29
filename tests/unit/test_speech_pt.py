import pytest

from babelith.adaptation.speech import count_syllables_pt, normalize_for_speech_pt


@pytest.mark.parametrize(
    "word,n",
    [
        ("casa", 2),
        ("pintura", 3),
        ("desenho", 3),
        ("luz", 1),
        ("água", 2),
        ("saída", 3),
        ("país", 2),
        ("primeiro", 3),
        ("detalhes", 3),
    ],
)
def test_syllables(word: str, n: int):
    assert count_syllables_pt(word) == n


def test_sentence_syllables():
    assert count_syllables_pt("Primeiro as formas grandes, depois os detalhes.") == 14


def test_numbers_counted_as_spoken():
    assert count_syllables_pt("3") == count_syllables_pt("três") == 1


def test_speech_normalization():
    assert (
        normalize_for_speech_pt("use 3 camadas a 50%") == "use três camadas a cinquenta por cento"
    )
    assert normalize_for_speech_pt("opacidade 2,5") == "opacidade dois vírgula cinco"
