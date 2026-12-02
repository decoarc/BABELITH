import pytest

from babelith.adaptation.budget import estimate_ms
from babelith.dub.adapt_validate import validate_adaptation, validate_ids

TR = "Então, use um pincel de 30 pixels e não feche a camada de lineart agora."
RATE = 5.5
BIG = 60_000


def _ok(dub: str, budget: int = BIG, terms: tuple[str, ...] = ("lineart",)) -> list[str]:
    v = validate_adaptation(
        TR, dub, list(terms), budget, RATE, known_terms=["lineart", "storyboard"]
    )
    return v.reasons


def test_valid_adaptation_passes_with_compression() -> None:
    dub = "Use pincel de 30 pixels e não feche o lineart."
    v = validate_adaptation(TR, dub, ["lineart"], BIG, RATE, known_terms=["lineart"])
    assert v.ok and v.reasons == [] and 0 < v.compression < 1


@pytest.mark.parametrize(
    ("dub", "code"),
    [
        ("Use pincel de 20 pixels e não feche o lineart.", "NUMBERS"),
        ("Use pincel de pixels e não feche o lineart.", "NUMBERS"),
        ("Use pincel de 30 pixels e feche o lineart.", "NEGATION"),
        ("Use pincel de 30 pixels e não feche a camada.", "GLOSSARY"),
        ("Use pincel de 30 pixels, não feche o lineart do storyboard.", "NEW_TERM"),
        ("   ", "EMPTY"),
        ("使用30像素的画笔,不要关闭lineart。", "WRONG_LANGUAGE"),
    ],
)
def test_each_rule_has_its_reason(dub: str, code: str) -> None:
    assert code in _ok(dub)


def test_over_budget_uses_tolerance() -> None:
    dub = "Use pincel de 30 pixels e não feche o lineart."
    est = estimate_ms(dub, RATE)
    assert "OVER_BUDGET" in _ok(dub, budget=int(est / 1.05) - 50)
    assert "OVER_BUDGET" not in _ok(dub, budget=int(est / 1.05) + 50)


def test_glossary_term_absent_from_translation_is_not_required() -> None:
    v = validate_adaptation("Pinte a sombra com 2 cores.", "Pinte a sombra com 2 cores.",
                            ["storyboard"], BIG, RATE, known_terms=["storyboard"])  # fmt: skip
    assert v.ok


def test_compression_is_reported() -> None:
    v = validate_adaptation(TR, "Use 30 pixels, não feche lineart.", ["lineart"], BIG, RATE)
    assert v.compression < 0.6


def test_shifted_ids_rejected() -> None:
    answered = [("u2", "b"), ("u3", "c"), ("u4", "d")]  # shifted by one
    got, missing = validate_ids(["u1", "u2", "u3"], answered)
    assert got == {"u2": "b", "u3": "c"} and missing == {"u1"}


def test_duplicated_id_counts_as_missing() -> None:
    got, missing = validate_ids(["u1", "u2"], [("u1", "a"), ("u1", "x"), ("u2", "b")])
    assert got == {"u2": "b"} and missing == {"u1"}


def test_digits_only_text_is_not_wrong_language() -> None:
    v = validate_adaptation("São 30 pixels.", "30.", [], BIG, RATE)
    assert "WRONG_LANGUAGE" not in v.reasons
