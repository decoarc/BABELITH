"""The ``fit`` stage in the worker (ADR 0007 §2–3): placement, level, issues, re-fit rounds."""

import json
from pathlib import Path
from typing import Any

import pytest
import soundfile as sf  # pyright: ignore[reportMissingTypeStubs]
from sqlalchemy import select
from test_worker_dub import all_codes, create, make_ctx, output, set_params, tasks, utterances

from babelith.application.context import AppContext
from babelith.application.worker import Worker
from babelith.dub.fit_doc import FitDoc
from babelith.infrastructure.db.models import FitBudget, JobEvent, Task, TaskAttempt

pytestmark = pytest.mark.ffmpeg
LONG_EDIT = ("Este é um texto editado bem longo que não cabe na janela da fala original "
             "de jeito nenhum.")  # fmt: skip


def fit_doc(ctx: AppContext, job_id: str) -> FitDoc:
    (t,) = tasks(ctx, job_id, "fit")
    return FitDoc.model_validate_json(output(ctx, t, "fit").read_text("utf-8"))


def budgets(ctx: AppContext, job_id: str) -> dict[str, tuple[int, int]]:
    with ctx.session() as s:
        rows = s.scalars(select(FitBudget).where(FitBudget.job_id == job_id)).all()
        return {r.unit_id: (r.round, r.budget_ms) for r in rows}


def events(ctx: AppContext, job_id: str, kind: str) -> list[dict[str, Any]]:
    with ctx.session() as s:
        rows = s.scalars(select(JobEvent).where(JobEvent.job_id == job_id,
                                                JobEvent.event_type == kind)
                         .order_by(JobEvent.id)).all()  # fmt: skip
        return [json.loads(e.payload_json) for e in rows]


def attempts(ctx: AppContext, job_id: str, stage: str) -> list[TaskAttempt]:
    with ctx.session() as s:
        q = (select(TaskAttempt).join(Task, Task.id == TaskAttempt.task_id)
             .where(Task.job_id == job_id, Task.stage == stage)
             .order_by(TaskAttempt.started_at))  # fmt: skip
        return list(s.scalars(q).all())


def run(ctx: AppContext) -> None:
    Worker(ctx, poll_s=0.1).run(until_idle=True)


def test_fit_places_every_ok_take(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    run(ctx)
    (fit,) = tasks(ctx, job_id, "fit")
    assert fit.state == "succeeded"
    doc = fit_doc(ctx, job_id)
    utts = {u.id: u for u in utterances(ctx, job_id).utterances}
    assert [i.id for i in doc.items] == sorted(utts, key=lambda k: (utts[k].start_ms, k))
    for item in doc.items:
        assert item.status == "ok"
        assert item.window_start_ms <= item.placed_start_ms <= item.start_ms
        assert 1.0 <= item.tempo <= doc.max_tempo
        info = sf.info(item.wav_path)
        assert (info.samplerate, info.channels) == (48000, 1)
        assert abs(round(info.frames / 48) - item.final_ms) <= 20


def test_slow_voice_refits_then_fits(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, tts={"rate_sps": 1.5})  # slower than the planner's 5.5
    job_id = create(ctx, audio_1min)
    run(ctx)
    rows = budgets(ctx, job_id)
    assert rows and all(r >= 1 for r, _ in rows.values())
    refits = events(ctx, job_id, "refit")
    assert refits[0]["round"] == 1 and refits[0]["items"] == sum(
        1 for r, _ in rows.values() if r >= 1)  # fmt: skip
    from test_worker_dub import dub_units

    by_id = {u.id: u for u in dub_units(ctx, job_id)}
    plan = {u.id: u for u in utterances(ctx, job_id).utterances}
    for uid, (_, budget) in rows.items():
        assert by_id[uid].budget_ms == budget < plan[uid].budget_ms  # adapt saw the new budget
    untouched = [u for u in plan if u not in rows]
    assert untouched and all(by_id[u].budget_ms == plan[u].budget_ms for u in untouched)
    doc = fit_doc(ctx, job_id)
    stuck = [i for i in doc.items if i.status == "over_window" and i.round < 2]
    assert not stuck


def test_refit_stops_after_max_rounds(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, tts={"rate_sps": 1.0, "ignore_target": True})  # nothing can fit
    job_id = create(ctx, audio_1min, adaptation_enabled=False)  # the text never shrinks
    run(ctx)
    rows = budgets(ctx, job_id)
    assert rows and max(r for r, _ in rows.values()) == 2
    assert [e["round"] for e in events(ctx, job_id, "refit")] == [1, 2]
    assert len([a for a in attempts(ctx, job_id, "fit") if a.status == "succeeded"]) == 3
    assert ("DUB_OVER_WINDOW", "blocker") in all_codes(ctx, job_id)
    (fit,) = tasks(ctx, job_id, "fit")
    assert fit.state == "succeeded"


def test_manual_unit_never_refits(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.application.edits import apply_dub_edit
    from babelith.application.issues import list_issues

    ctx = make_ctx(tmp_path, tts={"rate_sps": 1.0, "ignore_target": True})
    job_id = create(ctx, audio_1min, adaptation_enabled=False)
    run(ctx)
    first = next(i for i in fit_doc(ctx, job_id).items if i.status == "over_window")
    assert budgets(ctx, job_id)[first.id][0] == 2
    with ctx.session() as s:
        apply_dub_edit(s, ctx.ws, job_id, first.id, LONG_EDIT)
    assert first.id not in budgets(ctx, job_id)  # the edit dropped its reduced budget
    run(ctx)
    assert first.id not in budgets(ctx, job_id)  # rounds left, but a manual text is kept
    item = next(i for i in fit_doc(ctx, job_id).items if i.id == first.id)
    assert item.adaptation_status == "manual" and item.status == "over_window"
    with ctx.session() as s:
        keys = {(i.unit_key, i.code, i.severity) for i in list_issues(s, job_id)}
    assert (f"fit:{first.id}", "DUB_OVER_WINDOW", "blocker") in keys


def test_refit_resets_batches_together(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, tts={"rate_sps": 1.5})
    job_id = create(ctx, audio_1min)
    run(ctx)
    assert events(ctx, job_id, "refit")
    fits = [a for a in attempts(ctx, job_id, "fit") if a.status == "succeeded"]
    assert len(fits) >= 2 and fits[0].ended_at is not None
    lo, hi = fits[0].ended_at, fits[1].started_at  # round 1, between the first two fits

    def in_round(stage: str) -> list[TaskAttempt]:
        return [a for a in attempts(ctx, job_id, stage) if lo < a.started_at < hi]

    later_adapt, later_tts = in_round("adapt"), in_round("tts")
    assert later_adapt and later_tts
    assert max(a.ended_at or "" for a in later_adapt) <= min(a.started_at for a in later_tts)


def test_edit_clears_fit_budget(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.application.edits import apply_dub_edit

    ctx = make_ctx(tmp_path, tts={"rate_sps": 1.5})
    job_id = create(ctx, audio_1min)
    run(ctx)
    uid = next(iter(budgets(ctx, job_id)))
    with ctx.session() as s:
        apply_dub_edit(s, ctx.ws, job_id, uid, "Fala curta.")
    assert uid not in budgets(ctx, job_id)
    assert {t.state for t in tasks(ctx, job_id, "fit") + tasks(ctx, job_id, "mix")} == {"pending"}


def test_fit_cache_reused(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    a = create(ctx, audio_1min)
    run(ctx)
    set_params(ctx, "translate", units_per_task=3)  # another job, same utterances
    b = create(ctx, audio_1min)
    run(ctx)
    (att,) = [x for x in attempts(ctx, b, "fit") if x.status == "succeeded"]
    metrics = json.loads(att.metrics_json)
    assert metrics["rendered"] == 0 and metrics["cached"] == len(fit_doc(ctx, b).items)
    assert [i.wav_path for i in fit_doc(ctx, a).items] == [
        i.wav_path for i in fit_doc(ctx, b).items
    ]


def test_fast_speech_warning(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    set_params(ctx, "utterances", safety_margin=0.2)
    job_id = create(ctx, audio_1min, adaptation_enabled=False)
    run(ctx)
    doc = fit_doc(ctx, job_id)
    fast = [i for i in doc.items if i.squeeze is not None and i.squeeze > doc.max_tempo]
    assert fast
    with ctx.session() as s:
        from babelith.application.issues import list_issues

        got = {(i.unit_key, i.code, i.severity) for i in list_issues(s, job_id)}
    assert all((f"fit:{i.id}", "DUB_FAST_SPEECH", "warning") in got for i in fast)
    assert not events(ctx, job_id, "refit")


def test_fitted_takes_never_exceed_their_planned_slot(tmp_path: Path, audio_1min: Path) -> None:
    """Review M5 #1: a 24 kHz take 11 samples (0.46 ms, rounded away) past a whole ms must not
    spill past the slot the plan reserved; a take led or sped up to end exactly at its window
    end would otherwise overlap the next take by a few samples (a phantom overlap in the mix
    that no issue explains)."""
    from babelith.timeline.placement import ms_to_sample

    ctx = make_ctx(tmp_path, tts={"rate_sps": 1.5, "extra_samples": 11})
    job_id = create(ctx, audio_1min)
    run(ctx)
    items = fit_doc(ctx, job_id).items
    ok = [i for i in items if i.status == "ok"]
    assert ok
    for i in ok:  # within the slot the plan reserved up to the window end
        cap = ms_to_sample(i.window_end_ms, 48000) - ms_to_sample(i.placed_start_ms, 48000)
        assert sf.info(i.wav_path).frames <= cap, (i.id, sf.info(i.wav_path).frames, cap)
    for prev, nxt in zip(items, items[1:], strict=False):
        if prev.status != "ok" or not nxt.wav_path:
            continue
        end = ms_to_sample(prev.placed_start_ms, 48000) + sf.info(prev.wav_path).frames
        assert end <= ms_to_sample(nxt.placed_start_ms, 48000), (prev.id, nxt.id)


def test_accepted_fit_exception_follows_the_unit(tmp_path: Path, audio_1min: Path) -> None:
    """Review M5 #3: an accepted DUB_OVER_WINDOW stays accepted while the unit still overflows
    (never re-opened), and is dropped once the unit fits (never a stale manifest entry)."""
    from babelith.application.edits import apply_dub_edit
    from babelith.application.issues import accept_issue, list_issues

    ctx = make_ctx(tmp_path, tts={"rate_sps": 1.0, "ignore_target": True})
    job_id = create(ctx, audio_1min, adaptation_enabled=False)
    run(ctx)
    over = [i for i in fit_doc(ctx, job_id).items if i.status == "over_window"]
    assert len(over) >= 2
    a, b = over[0], over[-1]

    def fit_issues(status: str) -> list[tuple[str, str]]:
        with ctx.session() as s:
            return [(i.unit_key, i.code) for i in list_issues(s, job_id, status)
                    if i.unit_key == f"fit:{a.id}" and i.code == "DUB_OVER_WINDOW"]  # fmt: skip

    with ctx.session() as s:
        (iss,) = [i for i in list_issues(s, job_id) if i.unit_key == f"fit:{a.id}"
                  and i.code == "DUB_OVER_WINDOW"]  # fmt: skip
        accept_issue(s, job_id, iss.id, "sobreposição curta")
        apply_dub_edit(s, ctx.ws, job_id, b.id, "Ok.")
    run(ctx)
    assert fit_issues("open") == []
    assert fit_issues("accepted") == [(f"fit:{a.id}", "DUB_OVER_WINDOW")]
    with ctx.session() as s:
        apply_dub_edit(s, ctx.ws, job_id, a.id, "Ok.")
    run(ctx)
    assert next(i for i in fit_doc(ctx, job_id).items if i.id == a.id).status == "ok"
    assert fit_issues("open") == [] and fit_issues("accepted") == []
