"""Duration budget for dubbed speech (spec §5.5.1). Defaults are to be measured, not validated."""

import math

from babelith.adaptation.speech import count_syllables_pt


def budget_from_window(window_ms: int, safety_margin: float = 0.95) -> int:
    return round(window_ms * safety_margin)


def estimate_ms(text: str, rate_sps: float) -> int:
    return round(count_syllables_pt(text) / rate_sps * 1000)


def needs_adaptation(text: str, budget_ms: int, rate_sps: float) -> bool:
    return estimate_ms(text, rate_sps) > budget_ms


def target_syllables(budget_ms: int, rate_sps: float) -> int:
    return math.floor(budget_ms * rate_sps / 1000)
