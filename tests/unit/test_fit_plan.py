import pytest

from babelith.dub.fit import FitInput, FitPlacement, plan_fit, reduced_budget


def _in(id: str, start: int, ws: int, we: int, d: int, ok: bool = True, est: int = 0,
        target: int | None = None) -> FitInput:  # fmt: skip
    return FitInput(id=id, start_ms=start, window_start_ms=ws, window_end_ms=we,
                    duration_ms=d if ok else 0, ok=ok, estimated_ms=est,
                    target_ms=target)  # fmt: skip


def _one(item: FitInput, max_tempo: float = 1.15) -> FitPlacement:
    (p,) = plan_fit([item], max_tempo)
    return p


def test_fits_untouched() -> None:
    p = _one(_in("a", 1000, 1000, 2000, 800))
    assert (p.status, p.placed_start_ms, p.tempo, p.shift_ms, p.final_ms, p.overflow_ms) == (
        "ok", 1000, 1.0, 0, 800, 0)  # fmt: skip


def test_leads_before_speeding() -> None:
    p = _one(_in("a", 1200, 900, 2000, 1000))
    assert (p.status, p.placed_start_ms, p.shift_ms, p.tempo) == ("ok", 1000, 200, 1.0)


def test_tempo_smallest_ratio() -> None:
    p = _one(_in("a", 1000, 1000, 2000, 1100))
    assert (p.status, p.tempo, p.final_ms, p.placed_start_ms) == ("ok", 1.1, 1000, 1000)


def test_tempo_rounded_up() -> None:
    p = _one(_in("a", 1000, 1000, 2000, 1001))
    assert p.tempo == 1.001 and p.final_ms <= 1000


def test_over_max_tempo_is_overflow() -> None:
    p = _one(_in("a", 1000, 1000, 2000, 1300))
    assert (p.status, p.tempo, p.final_ms, p.overflow_ms) == ("over_window", 1.15, 1131, 131)


def test_overflow_never_pushes_next_start() -> None:
    a, b = plan_fit([_in("b", 1000, 900, 3000, 500), _in("a", 0, 0, 1000, 1500)], 1.15)
    assert a.id == "a" and a.status == "over_window"
    assert b.id == "b" and b.status == "ok"
    assert b.placed_start_ms == 1000 and b.shift_ms == 0


def test_lead_stops_at_previous_take_end() -> None:
    a, b = plan_fit([_in("a", 300, 300, 1000, 650), _in("b", 1100, 900, 1600, 650)], 1.15)
    assert a.placed_start_ms + a.final_ms == 950
    assert (b.status, b.placed_start_ms, b.shift_ms, b.tempo) == ("ok", 950, 150, 1.0)


def test_failed_take_keeps_slot() -> None:
    a, b = plan_fit([_in("a", 0, 0, 1000, 0, ok=False), _in("b", 1000, 500, 2000, 1300)], 1.15)
    assert a.status == "failed" and a.final_ms == 0
    assert (b.status, b.placed_start_ms, b.shift_ms) == ("ok", 700, 300)


def test_zero_window() -> None:
    p = _one(_in("a", 1000, 1000, 1000, 400))
    assert p.status == "over_window" and p.tempo == 1.15
    assert p.placed_start_ms == 1000 and p.final_ms == 348 and p.overflow_ms == 348


def test_squeeze_reported() -> None:
    assert _one(_in("a", 0, 0, 5000, 2000, est=3000, target=2000)).squeeze == 1.5
    assert _one(_in("a", 0, 0, 5000, 2000, est=3000)).squeeze is None


def test_reduced_budget() -> None:
    assert reduced_budget(950, 1000, 1500) == 633
    assert reduced_budget(950, 1000, 900) == 950
    assert reduced_budget(950, 0, 1500) == 0
    assert reduced_budget(950, 1000, 0) == 950


@pytest.mark.parametrize("max_tempo", [1.0, 1.15, 2.0])
def test_never_beyond_max_tempo_nor_later_than_start(max_tempo: float) -> None:
    items = [_in(f"u{i}", i * 700, max(0, i * 700 - 200), i * 700 + 600, 400 + 97 * i)
             for i in range(12)]  # fmt: skip
    for p, it in zip(plan_fit(items, max_tempo), items, strict=True):
        assert 1.0 <= p.tempo <= max_tempo
        assert p.placed_start_ms <= it.start_ms
        assert p.placed_start_ms >= it.window_start_ms


def test_reduced_budget_always_below_the_estimate() -> None:
    """Review M5 #2: a voice slower than its rate estimate overflows while the estimate still
    fits the budget; the re-fit budget must drop below the estimate, or adapt passes the text
    through untouched and the round is wasted."""
    new = reduced_budget(2850, 3000, 4000, estimated_ms=2000)
    assert new == 1500 and new < 2000
    assert reduced_budget(950, 1000, 1500, estimated_ms=1200) == 633  # budget already smaller
    assert reduced_budget(950, 1000, 1500, estimated_ms=0) == 633  # unknown estimate
