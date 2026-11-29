from babelith.adaptation.budget import (
    budget_from_window,
    estimate_ms,
    needs_adaptation,
    target_syllables,
)


def test_budget_math():
    assert budget_from_window(2800) == 2660
    assert target_syllables(2660, 5.5) == 14
    assert not needs_adaptation("Primeiro as formas grandes, depois os detalhes.", 2660, 5.5)
    assert needs_adaptation(
        "Observe primeiro as formas principais e depois desenhe os detalhes.", 2660, 5.5
    )


def test_estimate_ms():
    assert estimate_ms("casa", 4.0) == 500
    assert estimate_ms("", 5.5) == 0
