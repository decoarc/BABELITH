from pathlib import Path

import pytest

from babelith.glossary import Glossary, load_glossary
from babelith.quality.checks import check_preservation, extract_numbers

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def glossary() -> Glossary:
    return load_glossary(REPO / "config" / "glossaries" / "digital-painting-en-zh-ptbr.yaml")


def test_number_violation():
    v = check_preservation("Use 3 camadas e 2 pincéis", "Use 3 camadas e dois pincéis", None)
    assert [x.code for x in v] == ["NUMBER_MISSING"]


def test_number_added():
    v = check_preservation("Use camadas", "Use 4 camadas", None)
    assert [x.code for x in v] == ["NUMBER_ADDED"]


def test_decimal_comma_equivalence():
    assert check_preservation("opacidade 2,5", "opacidade 2.5", None) == []
    assert extract_numbers("2,5 e 2.5 e 10") == {"2.5": 2, "10": 1}


def test_negation_missing():
    v = check_preservation("Não misture as cores agora.", "Misture as cores depois.", None)
    assert [x.code for x in v] == ["NEGATION_MISSING"]


def test_negation_kept_case_insensitive():
    assert check_preservation("Não misture.", "NÃO misture nunca.", None) == []


def test_glossary_rules(glossary: Glossary):
    ok = check_preservation(
        "Ajuste a temperatura de cor.", "Ajuste a temperatura de cor.", glossary
    )
    assert ok == []
    v = check_preservation("Ajuste a temperatura de cor.", "Ajuste o tom.", glossary)
    assert [x.code for x in v] == ["GLOSSARY_MISSING"]


def test_glossary_added(glossary: Glossary):
    v = check_preservation("Ajuste o tom.", "Ajuste o Desenho Gestual.", glossary)
    assert [x.code for x in v] == ["GLOSSARY_ADDED"]


def test_translation_check_cross_lingual_glossary(glossary: Glossary):
    from babelith.quality.checks import check_translation

    ok = check_translation(
        "注意色温和明暗交界线",
        "Atenção à temperatura de cor e ao limite entre luz e sombra",
        glossary,
    )
    assert ok == []
    v = check_translation("注意色温", "Atenção ao tom", glossary)
    assert [(x.code, x.detail) for x in v] == [("GLOSSARY_MISSING", "temperatura de cor")]


def test_translation_check_numbers_digits_only():
    from babelith.quality.checks import check_translation

    assert [x.code for x in check_translation("用3层", "Use três camadas", None)] == [
        "NUMBER_MISSING"
    ]
    assert check_translation("用3层", "Use 3 camadas", None) == []
