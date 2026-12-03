"""The ``mix`` stage (ADR 0007 §4): dub track length, loudness, silence and overlaps."""

import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf  # pyright: ignore[reportMissingTypeStubs]
from sqlalchemy import select
from test_worker_dub import create, make_ctx, output, set_params, tasks, utterances

from babelith.application.context import AppContext
from babelith.application.jobs import get_job
from babelith.application.worker import Worker
from babelith.audio.loudness import integrated_loudness
from babelith.dub.fit_doc import FitDoc
from babelith.infrastructure.db.models import ReviewIssue
from babelith.timeline.placement import ms_to_sample

pytestmark = pytest.mark.ffmpeg


def run(ctx: AppContext) -> None:
    Worker(ctx, poll_s=0.1).run(until_idle=True)


def mix_out(ctx: AppContext, job_id: str) -> tuple[Path, dict]:  # type: ignore[type-arg]
    (t,) = tasks(ctx, job_id, "mix")
    assert t.state == "succeeded", (t.last_error_code, t.last_error)
    return output(ctx, t, "dub_track"), json.loads(output(ctx, t, "dub_report").read_text("utf-8"))


def state(ctx: AppContext, job_id: str) -> str:
    with ctx.session() as s:
        return str(get_job(s, job_id).state)


def accept_all(ctx: AppContext, job_id: str, code: str) -> int:
    # Task 6 replaces this direct DB edit with accept_issue
    with ctx.session() as s:
        rows = s.scalars(select(ReviewIssue).where(ReviewIssue.job_id == job_id,
                                                   ReviewIssue.code == code,
                                                   ReviewIssue.status == "open")).all()  # fmt: skip
        for r in rows:
            r.status, r.resolution = "accepted", "teste"
        from babelith.application.tasks import update_job_completion

        update_job_completion(s, job_id)
        return len(rows)


def test_mix_track_length_and_loudness(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    run(ctx)
    track, report = mix_out(ctx, job_id)
    info = sf.info(str(track))
    expected = ms_to_sample(utterances(ctx, job_id).audio_duration_ms, 48000)
    assert (info.format, info.samplerate, info.channels, info.frames) == (
        "FLAC",
        48000,
        2,
        expected,
    )
    assert abs(integrated_loudness(track) + 16) <= 1.0
    assert report["loudness"]["normalized"] is True
    assert report["loudness"]["output_tp"] <= -1.0 + 0.3
    assert report["fit"]["over_window"] == 0 and report["overlaps"] == 0
    assert state(ctx, job_id) == "completed"


def test_silent_track_skips_loudnorm(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, tts={"empty_on": [f"sen_{i:05d}" for i in range(40)]})
    job_id = create(ctx, audio_1min)
    run(ctx)
    assert state(ctx, job_id) == "needs_review"  # TTS_FAILED blockers
    assert accept_all(ctx, job_id, "TTS_FAILED") > 0
    assert state(ctx, job_id) != "needs_review"
    track, report = mix_out(ctx, job_id)
    x, sr = sf.read(str(track), dtype="int16")
    assert sr == 48000 and x.shape == (ms_to_sample(utterances(ctx, job_id).audio_duration_ms,
                                                    48000), 2)  # fmt: skip
    assert not np.any(x)
    assert report["loudness"]["normalized"] is False and report["loudness"]["output_i"] is None


def test_overlap_summed_and_counted(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, tts={"rate_sps": 1.0, "ignore_target": True})
    set_params(ctx, "fit", max_fit_regenerations=0)
    job_id = create(ctx, audio_1min, adaptation_enabled=False)
    run(ctx)
    assert state(ctx, job_id) == "needs_review"
    accept_all(ctx, job_id, "DUB_OVER_WINDOW")
    track, report = mix_out(ctx, job_id)
    assert report["overlaps"] >= 1 and report["fit"]["over_window"] >= 1
    (fit_task,) = tasks(ctx, job_id, "fit")
    fit = FitDoc.model_validate_json(output(ctx, fit_task, "fit").read_text("utf-8"))
    items = fit.items
    over = next(i for i, it in enumerate(items[:-1]) if it.status == "over_window"
                and it.placed_start_ms + it.final_ms > items[i + 1].placed_start_ms)  # fmt: skip
    a, b = items[over], items[over + 1]
    x, _ = sf.read(str(track), dtype="float32")
    s0, s1 = ms_to_sample(b.placed_start_ms, 48000), ms_to_sample(a.placed_start_ms + a.final_ms,
                                                                  48000)  # fmt: skip
    assert s1 > s0 and float(np.abs(x[s0:s1]).max()) > 0.01  # the overflowing tail is heard


def test_job_completes_end_to_end(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, tts={"rate_sps": 1.0, "ignore_target": True})
    job_id = create(ctx, audio_1min, adaptation_enabled=False)
    run(ctx)
    assert state(ctx, job_id) == "needs_review"  # refit rounds ran out: DUB_OVER_WINDOW blockers
    ctx2 = make_ctx(tmp_path / "b")
    job2 = create(ctx2, audio_1min)
    run(ctx2)
    assert state(ctx2, job2) in ("completed", "completed_with_warnings")
