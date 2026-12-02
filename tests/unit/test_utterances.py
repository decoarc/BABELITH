from babelith.adaptation.budget import estimate_ms
from babelith.dub.utterances import UnitSpan, plan_utterances

RATE = 5.5


def _u(uid: str, a: int, b: int) -> UnitSpan:
    return UnitSpan(uid, a, b, f"source {uid}")


def _tr(*ids: str) -> dict[str, str | None]:
    return {i: f"tradução da unidade {i}" for i in ids}


def test_start_snaps_to_onset_within_search() -> None:
    units = [_u("u1", 1000, 2000), _u("u2", 5000, 6000)]
    out = plan_utterances(units, _tr("u1", "u2"), [1180, 4600], 9000, RATE)
    assert (out[0].start_ms, out[0].start_source) == (1180, "vad")
    assert (out[1].start_ms, out[1].start_source) == (5000, "asr")  # 4600 is 400 ms away


def test_lead_only_into_free_silence_and_window_ends_at_next_start() -> None:
    units = [_u("u1", 1000, 2000), _u("u2", 2100, 3000), _u("u3", 5000, 6000)]
    out = plan_utterances(units, _tr("u1", "u2", "u3"), [], 8000, RATE)
    assert (out[0].window_start_ms, out[0].window_end_ms) == (700, 2100)
    assert out[1].window_start_ms == 2000  # only 100 ms free before u2
    assert (out[1].window_end_ms, out[2].window_start_ms) == (5000, 4700)
    assert out[2].window_end_ms == 8000  # audio end


def test_budget_and_estimate() -> None:
    out = plan_utterances([_u("u1", 1000, 3000)], _tr("u1"), [], 3000, RATE)
    u = out[0]
    assert u.budget_ms == (u.window_end_ms - u.window_start_ms) * 95 // 100
    assert u.estimated_ms == estimate_ms(u.translated_text, RATE)
    assert u.source_text == "source u1"


def test_touching_units_and_zero_start() -> None:
    units = [_u("u1", 0, 1000), _u("u2", 1000, 2000)]
    out = plan_utterances(units, _tr("u1", "u2"), [], 2000, RATE)
    assert (out[0].window_start_ms, out[0].window_end_ms) == (0, 1000)
    assert (out[1].window_start_ms, out[1].window_end_ms) == (1000, 2000)
    # a snapped start never moves before the previous unit's end, and windows never go negative
    out = plan_utterances(units, _tr("u1", "u2"), [900], 2000, RATE)
    assert out[1].start_ms >= 1000 and all(u.budget_ms >= 0 for u in out)


def test_zero_window_is_kept_with_zero_budget() -> None:
    units = [_u("u1", 0, 0), _u("u2", 0, 500)]  # no lead possible at time 0
    out = plan_utterances(units, _tr("u1", "u2"), [], 1500, RATE)
    assert [u.id for u in out] == ["u1", "u2"] and out[0].budget_ms == 0


def test_untranslated_unit_is_skipped_but_still_blocks_time() -> None:
    units = [_u("u1", 1000, 2000), _u("u2", 3000, 4000), _u("u3", 6000, 7000)]
    tr = {"u1": "tradução", "u2": None, "u3": "outra tradução"}
    out = plan_utterances(units, tr, [], 9000, RATE)
    assert [u.id for u in out] == ["u1", "u3"]
    assert out[0].window_end_ms == 3000  # u2's original speech is not taken
