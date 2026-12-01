"""Source language from per-sample detections (spec §5.2, ADR 0004 §4)."""

from __future__ import annotations

from collections import Counter, defaultdict

from babelith.asr.schema import LanguageDetectResult

MIN_SHARE = 0.7
MIN_WINS_FRACTION = 0.6  # 3 of 5


def aggregate_language(det: LanguageDetectResult) -> tuple[str | None, float, bool]:
    """(language, probability share, uncertain). The winner has the largest summed
    probability; uncertain if its share < 0.7 or it wins fewer than 60 % of the samples."""
    if not det.samples:
        return None, 0.0, True
    total: defaultdict[str, float] = defaultdict(float)
    wins: Counter[str] = Counter()
    for s in det.samples:
        total[s.language] += s.probability
        wins[s.language] += 1
    lang = max(total, key=lambda k: (total[k], wins[k], k))
    mass = sum(total.values())
    share = total[lang] / mass if mass > 0 else 0.0
    uncertain = share < MIN_SHARE or wins[lang] < MIN_WINS_FRACTION * len(det.samples)
    return lang, round(share, 4), uncertain
