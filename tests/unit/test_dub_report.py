from typing import Any

from babelith.dub.doc import DubUnit
from babelith.dub.report import build_dub_report, percentile
from babelith.dub.takes import Take
from babelith.dub.utterances import UtterancesDoc


def _unit(uid: str, status: str, est: int, comp: float = 1.0) -> DubUnit:
    return DubUnit(id=uid, start_ms=0, end_ms=1000, window_start_ms=0, window_end_ms=1000,
                   budget_ms=950, translated_text="t", dub_text="d", estimated_ms=est,
                   adaptation_status=status, attempts=0, compression=comp,  # type: ignore[arg-type]
                   reasons=[])  # fmt: skip


def _take(uid: str, dur: int, status: str = "ok", target: int | None = None,
          over: int = 0) -> Take:  # fmt: skip
    return Take(id=uid, start_ms=0, window_end_ms=1000, dub_text="d", wav_path="x.wav",
                duration_ms=dur, sample_rate=24_000, target_ms=target, attempts=1, cached=False,
                over_window_ms=over, status=status)  # type: ignore[arg-type]  # fmt: skip


def _doc(**kw: Any) -> UtterancesDoc:
    base: dict[str, Any] = {
        "schema_version": 1, "job_id": "job_x", "target_locale": "pt-BR",
        "timeline_offset_ms": 0, "audio_duration_ms": 60_000, "rate_sps": 5.5,
        "rate_calibrated": False, "params": {}, "utterances": [],
        "missing_translation": ["sen_00009"],
    }  # fmt: skip
    base.update(kw)
    return UtterancesDoc(**base)


def test_percentile_is_nearest_rank() -> None:
    assert percentile([0.8, 0.5], 0.1) == 0.5
    assert percentile([0.8, 0.5], 0.5) == 0.5
    assert percentile([0.8, 0.5], 0.9) == 0.8
    assert percentile([], 0.5) is None


def test_report_numbers() -> None:
    units = [_unit("u1", "passthrough", 1000), _unit("u2", "passthrough", 2000),
             _unit("u3", "adapted", 1000, 0.5), _unit("u4", "manual", 1000, 0.8)]  # fmt: skip
    takes = [_take("u1", 1100), _take("u2", 1800), _take("u3", 1000, target=900, over=50),
             _take("u4", 0, status="failed")]  # fmt: skip
    r = build_dub_report(_doc(), units, takes)
    assert r["units"] == 4
    assert r["adaptation"] == {
        "passthrough": {"count": 2, "pct": 50.0}, "adapted": {"count": 1, "pct": 25.0},
        "manual": {"count": 1, "pct": 25.0},
    }  # fmt: skip
    assert r["compression"] == {"n": 2, "p10": 0.5, "p50": 0.5, "p90": 0.8}
    err = r["estimate_error"]  # targeted takes are excluded: their duration was imposed
    assert err["n"] == 2 and abs(err["mean"]) < 1e-9 and err["p90"] == 0.1
    assert (r["over_window"], r["tts_failed"], r["missing_translation"]) == (1, 1, 1)
    assert (r["rate_sps"], r["rate_calibrated"]) == (5.5, False)


def test_report_without_adaptations_or_takes() -> None:
    r = build_dub_report(_doc(missing_translation=[]), [_unit("u1", "disabled", 900)], [])
    assert r["compression"] is None and r["estimate_error"] is None
    assert r["adaptation"] == {"disabled": {"count": 1, "pct": 100.0}}
