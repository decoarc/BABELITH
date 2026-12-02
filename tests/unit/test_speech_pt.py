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


# M4: phrase-level accuracy table (±1 syllable per phrase) and the new normalizations
PHRASES = [
    ("casa", 2),
    ("pincel", 2),
    ("camada", 3),
    ("opacidade", 5),
    ("perspectiva", 4),
    ("ilustração", 4),
    ("personagem", 4),
    ("sombra", 2),
    ("traço", 2),
    ("silhueta", 4),
    ("anatomia", 5),
    ("proporção", 3),
    ("detalhes", 3),
    ("rascunho", 3),
    ("esboço", 3),
    ("agora vamos pintar", 7),
    ("não apague a camada", 8),
    ("primeiro as formas grandes", 8),
    ("preste atenção nos olhos", 8),
    ("mantenha o pulso solto", 8),
    ("a luz vem da esquerda", 7),
    ("salve o arquivo", 6),
    ("use a borracha", 6),
    ("depois os detalhes", 6),
    ("o storyboard serve para planejar", 10),
    ("observe a silhueta", 8),
    ("três partes iguais", 5),
    ("pinte os tons médios", 6),
    ("nunca feche a camada", 8),
    ("na próxima aula", 6),
]


@pytest.mark.parametrize(("phrase", "n"), PHRASES)
def test_syllable_table_within_one(phrase: str, n: int) -> None:
    assert abs(count_syllables_pt(phrase) - n) <= 1


def test_units_fractions_and_acronyms_are_spoken() -> None:
    assert normalize_for_speech_pt("3,5 cm") == "três vírgula cinco centímetros"
    assert normalize_for_speech_pt("30 px") == "trinta pixels"
    assert normalize_for_speech_pt("2 mm") == "dois milímetros"
    assert normalize_for_speech_pt("1/4 da tela") == "um quarto da tela"
    assert normalize_for_speech_pt("1/2") == "meio"
    assert normalize_for_speech_pt("3/8") == "três oitavos"
    assert normalize_for_speech_pt("50%") == "cinquenta por cento"
    assert normalize_for_speech_pt("abra o PS agora") == "abra o pê ésse agora"
    assert count_syllables_pt("PS") == 3
    assert normalize_for_speech_pt("Photoshop") == "Photoshop"  # only short all-caps tokens
