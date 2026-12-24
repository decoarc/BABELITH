"""Dubbing stages in the worker (ADR 0006): utterances, adaptation, TTS, preview, edits."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select

from babelith.application.context import AppContext
from babelith.application.importing import import_media
from babelith.application.jobs import JobRequest, create_job, job_tasks
from babelith.application.worker import Worker
from babelith.cli.common import open_context
from babelith.domain.states import JobMode
from babelith.dub.utterances import UtterancesDoc
from babelith.engines.registry import load_registry
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import Artifact, Task, TaskDependency, TaskOutput

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.ffmpeg


def make_ctx(
    tmp: Path, adapt: dict[str, Any] | None = None, tts: dict[str, Any] | None = None,
    upt: int = 2, mt: dict[str, Any] | None = None,
) -> AppContext:  # fmt: skip
    d = tmp / "profiles"
    d.mkdir(parents=True, exist_ok=True)
    prof = yaml.safe_load((REPO / "config" / "profiles" / "fake.yaml").read_text("utf-8"))
    prof["params"]["utterances"]["units_per_task"] = upt
    prof["params"]["adapt"]["behavior"] = adapt or {}
    prof["params"]["tts"]["behavior"] = tts or {}
    prof["params"]["translate"]["behavior"] = mt or {}
    (d / "fake.yaml").write_text(yaml.safe_dump(prof, allow_unicode=True), "utf-8")
    ctx = open_context(tmp / "ws 明 ação", profiles_dir=d)
    ex = ctx.settings.execution
    ex.engine_heartbeat_seconds, ex.engine_stall_timeout_seconds, ex.min_free_disk_mb = 0.5, 30, 0
    return ctx


def create(ctx: AppContext, media: Path, mode: JobMode = JobMode.audio, **kw: Any) -> str:
    reg = load_registry(ctx.engines_path)
    with ctx.session() as s:
        mid = import_media(s, media, recursive=False).items[0].media_id
        assert mid is not None
        req = JobRequest(mid, "en", "pt-BR", mode, "fake", None, **kw)
        return create_job(s, req, ctx.profiles_dir, reg, ctx.settings,
                          voices_dir=ctx.ws.voices_dir)[0].id  # fmt: skip


def tasks(ctx: AppContext, job_id: str, stage: str) -> list[Task]:
    with ctx.session() as s:
        return sorted((t for t in job_tasks(s, job_id) if t.stage == stage),
                      key=lambda t: t.unit_key)  # fmt: skip


def output(ctx: AppContext, task: Task, role: str) -> Path:
    with ctx.session() as s:
        o = s.scalars(
            select(TaskOutput).where(TaskOutput.task_id == task.id, TaskOutput.role == role)
        ).one()
        art = s.get(Artifact, o.artifact_id)
        assert art is not None
        return artifact_path(ctx.ws, art)


def utterances(ctx: AppContext, job_id: str) -> UtterancesDoc:
    (t,) = tasks(ctx, job_id, "plan_utterances")
    return UtterancesDoc.model_validate_json(output(ctx, t, "utterances").read_text("utf-8"))


def deps_of(ctx: AppContext, task: Task) -> set[str]:
    with ctx.session() as s:
        return set(s.scalars(select(TaskDependency.depends_on_task_id)
                             .where(TaskDependency.task_id == task.id)).all())  # fmt: skip


def test_plan_expands_adapt_and_tts(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    doc = utterances(ctx, job_id)
    n = len(doc.utterances)
    assert n >= 3 and doc.rate_sps == 5.5 and not doc.rate_calibrated
    assert all(u.budget_ms >= 0 and u.window_end_ms >= u.window_start_ms for u in doc.utterances)
    assert [u.id for u in doc.utterances] == sorted(u.id for u in doc.utterances)
    adapt, tts = tasks(ctx, job_id, "adapt"), tasks(ctx, job_id, "tts")
    expected = [f"batch:{i:04d}" for i in range(-(-n // 2))]
    assert [t.unit_key for t in adapt] == expected == [t.unit_key for t in tts]
    adapt_ids = {t.id for t in adapt}
    assert all(adapt_ids <= deps_of(ctx, t) for t in tts)  # every tts waits for every adapt
    (fit,) = tasks(ctx, job_id, "fit")
    assert {t.id for t in tts} <= deps_of(ctx, fit)
    (mix,) = tasks(ctx, job_id, "mix")
    assert fit.id in deps_of(ctx, mix)
    (plan,) = tasks(ctx, job_id, "plan_utterances")
    assert {t.id for t in tasks(ctx, job_id, "translate")} <= deps_of(ctx, plan)
    assert plan.state == "succeeded" and plan.fingerprint


def set_params(ctx: AppContext, section: str, **values: Any) -> None:
    path = ctx.profiles_dir / "fake.yaml"
    prof = yaml.safe_load(path.read_text("utf-8"))
    prof["params"][section].update(values)
    path.write_text(yaml.safe_dump(prof, allow_unicode=True), "utf-8")


def dub_units(ctx: AppContext, job_id: str) -> list[Any]:
    from babelith.dub.doc import DubDoc

    out: list[Any] = []
    for t in tasks(ctx, job_id, "adapt"):
        out += DubDoc.model_validate_json(output(ctx, t, "dub").read_text("utf-8")).units
    return out


def llm_calls(ctx: AppContext, job_id: str) -> int:
    from babelith.dub.doc import DubDoc

    return sum(DubDoc.model_validate_json(output(ctx, t, "dub").read_text("utf-8")).llm_calls
               for t in tasks(ctx, job_id, "adapt"))  # fmt: skip


def issue_codes(ctx: AppContext, job_id: str) -> list[tuple[str, str]]:
    from babelith.application.issues import list_issues

    with ctx.session() as s:
        return sorted((i.code, i.severity) for i in list_issues(s, job_id)
                      if i.code.startswith(("ADAPTATION", "VOICE")))  # fmt: skip


def test_all_passthrough_never_calls_the_llm(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    units = dub_units(ctx, job_id)
    assert units and {u.adaptation_status for u in units} == {"passthrough"}
    assert all(u.dub_text == u.translated_text for u in units)
    assert llm_calls(ctx, job_id) == 0
    assert {t.state for t in tasks(ctx, job_id, "adapt")} == {"succeeded"}
    assert issue_codes(ctx, job_id) == [("VOICE_NOT_CALIBRATED", "info")]


def test_over_budget_units_are_adapted(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    set_params(ctx, "utterances", safety_margin=0.001)  # every budget a few ms
    set_params(ctx, "adapt", tolerance=1e9)  # ... but any shortened text is accepted
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    units = dub_units(ctx, job_id)
    assert {u.adaptation_status for u in units} == {"adapted"}
    assert all(u.attempts == 1 and u.dub_text != u.translated_text for u in units)
    assert llm_calls(ctx, job_id) == len(tasks(ctx, job_id, "adapt"))  # one request per batch


def test_retry_then_ok_and_persistent_failure(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, adapt={"empty_on": ["sen_00001"], "fail_attempts": 1})
    set_params(ctx, "utterances", safety_margin=0.001)
    set_params(ctx, "adapt", tolerance=1e9)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    u1 = next(u for u in dub_units(ctx, job_id) if u.id == "sen_00001")
    assert u1.adaptation_status == "adapted" and u1.attempts == 2
    assert all(c[0] != "ADAPTATION_FAILED" for c in issue_codes(ctx, job_id))

    ctx2 = make_ctx(tmp_path / "b", adapt={"empty_on": ["sen_00001"]})
    set_params(ctx2, "utterances", safety_margin=0.001)
    set_params(ctx2, "adapt", tolerance=1e9)
    job2 = create(ctx2, audio_1min)
    Worker(ctx2, poll_s=0.1).run(until_idle=True)
    u1 = next(u for u in dub_units(ctx2, job2) if u.id == "sen_00001")
    assert u1.adaptation_status == "failed_validation" and u1.attempts == 3
    assert u1.dub_text == u1.translated_text and "EMPTY" in u1.reasons
    assert ("ADAPTATION_FAILED", "warning") in issue_codes(ctx2, job2)


def test_truncated_answer_is_reported_as_truncated(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, adapt={"truncated_on": ["sen_00001"]})
    set_params(ctx, "utterances", safety_margin=0.001)
    set_params(ctx, "adapt", tolerance=1e9)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    u1 = next(u for u in dub_units(ctx, job_id) if u.id == "sen_00001")
    assert u1.adaptation_status == "failed_validation" and u1.reasons == ["TRUNCATED"]
    from babelith.application.issues import list_issues

    with ctx.session() as s:
        msgs = [i.message for i in list_issues(s, job_id) if i.code == "ADAPTATION_FAILED"]
    assert any("TRUNCATED" in m for m in msgs) and not any("STRUCTURE" in m for m in msgs)


def test_no_adaptation_is_disabled_without_llm(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    set_params(ctx, "utterances", safety_margin=0.001)
    job_id = create(ctx, audio_1min, adaptation_enabled=False)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    units = dub_units(ctx, job_id)
    assert {u.adaptation_status for u in units} == {"disabled"} and llm_calls(ctx, job_id) == 0


def test_manual_edit_is_kept(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.domain.ids import utcnow_iso
    from babelith.infrastructure.db.models import UnitEdit

    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    with ctx.session() as s:
        s.add(UnitEdit(job_id=job_id, unit_id="sen_00002", field="dub_text",
                       text="Fala editada à mão.", created_at=utcnow_iso()))  # fmt: skip
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    u = next(u for u in dub_units(ctx, job_id) if u.id == "sen_00002")
    assert (u.adaptation_status, u.dub_text) == ("manual", "Fala editada à mão.")


def test_rate_change_changes_adapt_fingerprint(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.voices.profile import add_voice, save_rate

    ctx = make_ctx(tmp_path)
    wav = tmp_path / "ref.wav"
    wav.write_bytes(b"RIFF fake")
    add_voice(ctx.ws.voices_dir, "eu", wav, "texto", "minha voz")
    save_rate(ctx.ws.voices_dir, "eu", "fake_tts", 7.0, 0.1, 20)
    a = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    b = create(ctx, audio_1min, voice_id="eu")
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    fa, fb = (tasks(ctx, j, "adapt")[0].fingerprint for j in (a, b))
    assert fa and fb and fa != fb
    assert utterances(ctx, b).rate_sps == 7.0 and utterances(ctx, b).rate_calibrated


def test_no_lesson_text_in_events(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.infrastructure.db.models import JobEvent

    ctx = make_ctx(tmp_path)
    set_params(ctx, "utterances", safety_margin=0.001)
    set_params(ctx, "adapt", tolerance=1e9)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    texts = [u.dub_text for u in dub_units(ctx, job_id)] + [
        u.translated_text for u in dub_units(ctx, job_id)
    ]
    with ctx.session() as s:
        payloads = [e.payload_json for e in s.scalars(select(JobEvent))]
    assert texts and not any(t in p for t in texts for p in payloads)


# --- TTS (ADR 0006 §5) ---------------------------------------------------------------------


def takes(ctx: AppContext, job_id: str) -> list[Any]:
    from babelith.dub.takes import TakesDoc

    out: list[Any] = []
    for t in tasks(ctx, job_id, "tts"):
        if t.state == "succeeded":
            out += TakesDoc.model_validate_json(output(ctx, t, "takes").read_text("utf-8")).takes
    return out


def all_codes(ctx: AppContext, job_id: str) -> list[tuple[str, str]]:
    from babelith.application.issues import list_issues

    with ctx.session() as s:
        return sorted((i.code, i.severity) for i in list_issues(s, job_id))


def test_tts_takes_for_every_utterance(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.audio.qa import analyze_wav

    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    assert {t.state for t in tasks(ctx, job_id, "tts")} == {"succeeded"}
    got = takes(ctx, job_id)
    assert [k.id for k in got] == [u.id for u in utterances(ctx, job_id).utterances]
    for k in got:
        assert k.status == "ok" and k.attempts == 1 and not k.cached and k.target_ms is None
        s = analyze_wav(Path(k.wav_path))
        assert s.duration_ms == k.duration_ms > 0 and k.sample_rate == 24_000
        assert Path(k.wav_path).is_relative_to(ctx.ws.cache_dir / "tts")
    assert not any(c[0].startswith(("TTS", "DUB")) for c in all_codes(ctx, job_id))


def test_tts_retry_then_ok(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, tts={"empty_on": ["sen_00001"], "fail_attempts": 1})
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    k = next(k for k in takes(ctx, job_id) if k.id == "sen_00001")
    assert (k.status, k.attempts) == ("ok", 2) and k.duration_ms > 0
    assert not any(c[0] == "TTS_FAILED" for c in all_codes(ctx, job_id))


def test_tts_persistent_failure_is_a_blocker(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, tts={"silent_on": ["sen_00001"]})
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    k = next(k for k in takes(ctx, job_id) if k.id == "sen_00001")
    assert (k.status, k.attempts) == ("failed", 3) and "SILENCE" in k.reasons
    assert ("TTS_FAILED", "blocker") in all_codes(ctx, job_id)
    assert {t.state for t in tasks(ctx, job_id, "tts")} == {"succeeded"}


def test_tts_over_window_is_flagged(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, tts={"rate_sps": 0.5})  # the voice is far slower than planned
    set_params(ctx, "fit", max_fit_regenerations=0)  # keep the first-round takes
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    got = takes(ctx, job_id)
    assert got and all(k.target_ms is None for k in got)  # estimates fit: no target sent
    assert all(k.over_window_ms == k.start_ms + k.duration_ms - k.window_end_ms > 0 for k in got)
    from babelith.application.issues import list_issues

    with ctx.session() as s:  # the window is judged by fit now (ADR 0007 §3), not by tts
        keys = {(i.unit_key.split(":")[0], i.code) for i in list_issues(s, job_id)}
    assert ("tts", "DUB_OVER_WINDOW") not in keys and ("fit", "DUB_OVER_WINDOW") in keys


def test_target_ms_sent_when_estimate_exceeds_budget(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    set_params(ctx, "utterances", safety_margin=0.5)
    job_id = create(ctx, audio_1min, adaptation_enabled=False)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    by_id = {u.id: u for u in utterances(ctx, job_id).utterances}
    got = takes(ctx, job_id)
    over = [k for k in got if by_id[k.id].estimated_ms > by_id[k.id].budget_ms]
    assert over and all(k.target_ms == by_id[k.id].budget_ms for k in over)
    assert all(abs(k.duration_ms - k.target_ms) <= 5 for k in over)  # the fake obeys
    assert all(k.target_ms is None for k in got if k not in over)


def test_tts_cache_reused_by_a_second_job(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    a = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    set_params(ctx, "translate", units_per_task=3)  # another job, same utterances
    b = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    ka, kb = takes(ctx, a), takes(ctx, b)
    assert kb and all(k.cached for k in kb)
    assert [k.wav_path for k in ka] == [k.wav_path for k in kb]


def test_missing_translation_skipped(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, mt={"cjk_on": ["sen_00002"]})
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    ids = [k.id for k in takes(ctx, job_id)]
    assert ids and "sen_00002" not in ids


@pytest.mark.slow
def test_tts_oom_fails_the_task_cleanly(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.infrastructure.db.models import TaskAttempt

    ctx = make_ctx(tmp_path, tts={"fail_code_on": {"OOM": 1}}, upt=40)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)  # returns: the worker survives the OOM
    (tts,) = tasks(ctx, job_id, "tts")
    with ctx.session() as s:
        codes = [a.error_code for a in s.scalars(
            select(TaskAttempt).where(TaskAttempt.task_id == tts.id))]  # fmt: skip
    assert codes and set(codes) == {"OOM"} and tts.state == "failed"
    assert {t.state for t in tasks(ctx, job_id, "adapt")} == {"succeeded"}
    assert dub_units(ctx, job_id)  # earlier artifacts intact


# --- preview, report and edits (ADR 0006 §6, §7) --------------------------------------------


def preview(ctx: AppContext, job_id: str) -> tuple[Path, dict[str, Any]]:
    import json

    (t,) = tasks(ctx, job_id, "mix")
    return output(ctx, t, "dub_track"), json.loads(output(ctx, t, "dub_report").read_text("utf-8"))


def test_dub_track_and_report(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.audio.qa import analyze_wav

    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    track, report = preview(ctx, job_id)
    s = analyze_wav(track)
    assert s.sample_rate == 48_000 and s.channels == 2
    assert abs(s.duration_ms - utterances(ctx, job_id).audio_duration_ms) <= 1
    assert s.silence_ratio < 0.95  # takes were placed
    n = len(utterances(ctx, job_id).utterances)
    assert report["units"] == n and report["adaptation"]["passthrough"]["count"] == n
    assert report["tts_failed"] == 0 and report["missing_translation"] == 0
    with ctx.session() as s2:
        from babelith.application.jobs import get_job

        assert get_job(s2, job_id).state == "completed"  # only an info issue (voice)


def test_tts_failure_puts_the_job_in_review(tmp_path: Path, audio_1min: Path) -> None:
    ctx = make_ctx(tmp_path, tts={"silent_on": ["sen_00001"]})
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    _, report = preview(ctx, job_id)
    assert report["tts_failed"] == 1
    with ctx.session() as s:
        from babelith.application.jobs import get_job

        assert get_job(s, job_id).state == "needs_review"


def synthesized(ctx: AppContext, task: Task) -> int:
    from babelith.dub.takes import TakesDoc

    return TakesDoc.model_validate_json(output(ctx, task, "takes").read_text("utf-8")).synthesized


def test_edit_one_utterance_synthesizes_one(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.application.edits import apply_dub_edit

    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    target = utterances(ctx, job_id).utterances[2].id
    with ctx.session() as s:
        reset = apply_dub_edit(s, ctx.ws, job_id, target, "Fala nova e curta.")
    edited = next(t for t in tasks(ctx, job_id, "tts") if t.id in reset)
    assert len(reset) == 4 and edited.state == "pending"  # adapt, tts, fit, mix
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    edited = next(t for t in tasks(ctx, job_id, "tts") if t.id == edited.id)
    assert edited.state == "succeeded" and synthesized(ctx, edited) == 1
    u = next(u for u in dub_units(ctx, job_id) if u.id == target)
    assert (u.adaptation_status, u.dub_text) == ("manual", "Fala nova e curta.")
    assert llm_calls(ctx, job_id) == 0
    k = next(k for k in takes(ctx, job_id) if k.id == target)
    assert k.dub_text == "Fala nova e curta." and not k.cached

    with ctx.session() as s:  # --reset: back to the automatic text; its take is still cached
        apply_dub_edit(s, ctx.ws, job_id, target, None)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    edited = next(t for t in tasks(ctx, job_id, "tts") if t.id == edited.id)
    assert synthesized(ctx, edited) == 0
    u = next(u for u in dub_units(ctx, job_id) if u.id == target)
    assert u.adaptation_status == "passthrough"


def test_edit_rejects_unknown_unit_and_running_job(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.application.edits import apply_dub_edit
    from babelith.domain.errors import BabelithError

    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    with ctx.session() as s, pytest.raises(BabelithError) as e:  # plan not done yet
        apply_dub_edit(s, ctx.ws, job_id, "sen_00001", "x")
    assert e.value.details.get("exit") == 5
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    with ctx.session() as s, pytest.raises(BabelithError) as e:
        apply_dub_edit(s, ctx.ws, job_id, "sen_99999", "x")
    assert e.value.details.get("exit") is None  # exit 2
    with ctx.session() as s, pytest.raises(BabelithError):
        apply_dub_edit(s, ctx.ws, job_id, "sen_00001", "   ")
    with ctx.session() as s:
        (t,) = [t for t in job_tasks(s, job_id) if t.stage == "mix"]
        t.state = "running"
    with ctx.session() as s, pytest.raises(BabelithError) as e:
        apply_dub_edit(s, ctx.ws, job_id, "sen_00001", "x")
    assert e.value.details.get("exit") == 5


# --- final review fixes ---------------------------------------------------------------------


def test_crash_mid_batch_reuses_finished_takes(tmp_path: Path, audio_1min: Path) -> None:
    from babelith.infrastructure.db.models import TaskAttempt

    ctx = make_ctx(tmp_path, tts={"crash_once_after": 2}, upt=40)  # one batch, dies after 2 takes
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    (tts,) = tasks(ctx, job_id, "tts")
    with ctx.session() as s:
        statuses = [a.status for a in s.scalars(
            select(TaskAttempt).where(TaskAttempt.task_id == tts.id))]  # fmt: skip
    assert tts.state == "succeeded" and len(statuses) == 2, statuses
    n = len(utterances(ctx, job_id).utterances)
    assert synthesized(ctx, tts) == n - 2  # the 2 takes written before the crash were kept
    assert sum(k.cached for k in takes(ctx, job_id)) == 2
    assert not list((ctx.ws.cache_dir / "tts" / "staging").glob("*.partial*"))


def test_deleted_cache_recovers_with_jobs_retry(tmp_path: Path, audio_1min: Path) -> None:
    import shutil

    from babelith.application.edits import apply_dub_edit
    from babelith.application.jobs import get_job, retry_job

    ctx = make_ctx(tmp_path)
    job_id = create(ctx, audio_1min)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    shutil.rmtree(ctx.ws.cache_dir / "tts")  # the user frees disk
    target = utterances(ctx, job_id).utterances[0].id
    with ctx.session() as s:
        apply_dub_edit(s, ctx.ws, job_id, target, "Fala nova.")
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    with ctx.session() as s:
        job = get_job(s, job_id)
        if job.state == "failed":  # fit found takes missing: `jobs retry` must recover
            assert "jobs retry" in (job.last_error or "")
            retry_job(s, job_id, ctx.ws)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    with ctx.session() as s:
        assert get_job(s, job_id).state == "completed"
    assert all(Path(k.wav_path).is_file() for k in takes(ctx, job_id))
