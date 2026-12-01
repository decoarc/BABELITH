from babelith.asr.language import aggregate_language
from babelith.asr.schema import LanguageDetectResult


def _det(*pairs: tuple[str, float]) -> LanguageDetectResult:
    return LanguageDetectResult.model_validate(
        {
            "schema_version": 1,
            "samples": [
                {"window_ms": (i * 1000, i * 1000 + 500), "language": lang, "probability": p}
                for i, (lang, p) in enumerate(pairs)
            ],
        }  # fmt: skip
    )


def test_majority_confident() -> None:
    lang, share, uncertain = aggregate_language(_det(*[("zh", 0.95)] * 4, ("en", 0.6)))
    assert lang == "zh" and not uncertain and share > 0.8


def test_mixed_is_uncertain() -> None:
    lang, _, uncertain = aggregate_language(
        _det(("zh", 0.9), ("zh", 0.9), ("en", 0.9), ("en", 0.8), ("ja", 0.5))
    )
    assert lang == "zh" and uncertain  # wins only 2 of 5


def test_low_share_is_uncertain() -> None:
    lang, share, uncertain = aggregate_language(
        _det(("zh", 0.4), ("zh", 0.4), ("zh", 0.4), ("en", 0.9), ("en", 0.9))
    )
    assert lang == "en" and share < 0.7 and uncertain


def test_no_samples_returns_none_uncertain() -> None:
    assert aggregate_language(_det()) == (None, 0.0, True)
