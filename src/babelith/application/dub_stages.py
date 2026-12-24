"""Dubbing stage executors (ADR 0006). Registered into ``stages.STAGE_EXECUTORS``."""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

import soundfile as sf  # pyright: ignore[reportMissingTypeStubs]

from babelith.adaptation.budget import estimate_ms, target_syllables
from babelith.adaptation.prompt import ADAPT_PROMPT_V2, prompt_hash
from babelith.application import stages as st
from babelith.application.expansion import units_per_task
from babelith.audio.fitops import apply_gain, level_gain_db, render_take
from babelith.audio.loudness import build_loudnorm_args, measure_loudness
from babelith.audio.qa import analyze_wav
from babelith.audio.vad import speech_onsets
from babelith.config.dub_params import fit_params, mix_params
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.dub.adapt_validate import AdaptVerdict, validate_adaptation, validate_ids
from babelith.dub.cache import JsonCache, cache_key
from babelith.dub.doc import DubDoc, DubUnit
from babelith.dub.fit import FitInput, plan_fit
from babelith.dub.fit_doc import FitDoc, FitItem
from babelith.dub.report import build_dub_report, fit_block
from babelith.dub.takes import Take, TakesDoc
from babelith.dub.tts_cache import TTSCache, tts_cache_key
from babelith.dub.utterances import (
    UnitSpan,
    Utterance,
    UtterancesDoc,
    dub_batch,
    neighbours,
    plan_utterances,
)
from babelith.engines.contracts import (
    AdaptBatchRequest,
    AdaptBatchResult,
    AdaptItemIn,
    TTSBatchRequest,
    TTSBatchResult,
    TTSItemIn,
    TTSVoice,
)
from babelith.infrastructure.db.models import Job
from babelith.media.extract import extract_audio
from babelith.media.ffprobe import FFmpegError
from babelith.timeline.placement import PlacedClip, ms_to_sample, render_timeline
from babelith.translate.units import SentencesDoc, batch_ordinal
from babelith.voices.profile import NO_VOICE, load_voice

# Bump when the stage's algorithm changes (fingerprint input).
UTTER_ALGO_VERSION = 2  # 2: records missing_translation
ADAPT_ALGO_VERSION = 2  # 2: disable thinking in the LLM runtime
TTS_ALGO_VERSION = 1
PREVIEW_ALGO_VERSION = 1
FIT_ALGO_VERSION = 2  # 2: ok takes cut to their planned slot
MIX_ALGO_VERSION = 1
PREVIEW_SR = 48_000


def job_voice(ctx: st.StageContext) -> dict[str, Any]:
    snap: dict[str, Any] = json.loads(ctx.job.profile_snapshot_json)
    voice = snap.get("voice")
    if not isinstance(voice, dict):
        raise BabelithError(ErrorCode.INVALID_INPUT, "job sem voz de dublagem no snapshot")
    return voice  # pyright: ignore[reportUnknownVariableType]


def run_plan_utterances(ctx: st.StageContext) -> st.StageOutcome:
    wav, meta_path, s_path = (ctx.inputs.get(k) for k in ("audio_16k", "audio_meta", "sentences"))
    if wav is None or meta_path is None or s_path is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, "áudio ou sentenças ausentes")
    doc = st._read_model(SentencesDoc, s_path, "sentenças")  # pyright: ignore[reportPrivateUsage]
    translated, missing = st.translations_from_inputs(ctx.inputs, doc)
    meta: dict[str, Any] = json.loads(meta_path.read_text("utf-8"))
    voice = job_voice(ctx)
    rate = float(voice["rate_sps"])
    p = ctx.params
    spans = [UnitSpan(u.id, u.start_ms, u.end_ms, u.text) for u in doc.units]
    utts = plan_utterances(
        spans, {u.id: translated.get(u.id) for u in doc.units}, speech_onsets(wav),
        int(meta["duration_ms"]), rate, search_ms=int(p.get("vad_search_ms", 300)),
        lead_ms=int(p.get("lead_ms", 300)), margin=float(p.get("safety_margin", 0.95)),
    )  # fmt: skip
    out_doc = UtterancesDoc(
        schema_version=1, job_id=ctx.job.id, target_locale=ctx.job.target_locale,
        timeline_offset_ms=int(meta.get("timeline_offset_ms", 0)),
        audio_duration_ms=int(meta["duration_ms"]), rate_sps=rate,
        rate_calibrated=bool(voice.get("calibrated")), params=dict(p), utterances=utts,
        missing_translation=sorted(missing),
    )  # fmt: skip
    path = ctx.work_dir / "utterances.json"
    path.write_text(out_doc.model_dump_json(), encoding="utf-8")
    return st.StageOutcome(
        [("utterances", path, "utterances", "json")],
        {"utterances": len(utts), "units": len(doc.units),
         "vad_anchored": sum(u.start_source == "vad" for u in utts),
         "over_budget": sum(u.estimated_ms > u.budget_ms for u in utts)},
    )  # fmt: skip


EDITS_PARAM = "_edits"  # injected by the worker: {unit_id: text} of this batch (never logged)
# injected by the worker: {unit_id: {"budget_ms", "round"}} from automatic re-fit (ADR 0007 §3)
FIT_PARAM = "_fit"
INJECTED_PARAMS = ("behavior", EDITS_PARAM, FIT_PARAM)
MAX_ADAPT_RETRIES = 2


def utterances_per_task(job: Job) -> int:
    return units_per_task(job, "utterances")


def batch_utterances(ctx: st.StageContext) -> tuple[UtterancesDoc, list[Utterance], int]:
    path = ctx.inputs.get("utterances")
    if path is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, "utterances ausentes")
    doc = st._read_model(UtterancesDoc, path, "utterances")  # pyright: ignore[reportPrivateUsage]
    ordinal = batch_ordinal(ctx.task.unit_key)
    batch = dub_batch(doc, ordinal, utterances_per_task(ctx.job))
    if not batch:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"lote inexistente: {ctx.task.unit_key}")
    return doc, batch, ordinal


def _snap_model(job: Job, stage: str) -> dict[str, Any]:
    snap: dict[str, Any] = json.loads(job.profile_snapshot_json)
    return dict(snap.get("models", {}).get(stage) or {})


def _adaptation_enabled(job: Job) -> bool:
    snap: dict[str, Any] = json.loads(job.profile_snapshot_json)
    adaptation: dict[str, Any] = snap.get("adaptation") or {}
    return bool(adaptation.get("enabled", True))


def _dub_unit(u: Utterance, **kw: Any) -> DubUnit:
    return DubUnit(
        id=u.id, start_ms=u.start_ms, end_ms=u.end_ms, window_start_ms=u.window_start_ms,
        window_end_ms=u.window_end_ms, budget_ms=u.budget_ms, translated_text=u.translated_text,
        **kw,
    )  # fmt: skip


def run_adapt(ctx: st.StageContext) -> st.StageOutcome:
    """Speech adaptation of one batch (spec §5.5.1, ADR 0006 §3).

    manual edit > disabled > passthrough (estimate fits) > per-unit cache > LLM. The LLM sees
    only the items that need it; failing ids are retried (at most ``max_retries``) with their
    reasons; persistent failure keeps the faithful translation (``failed_validation``).
    """
    doc, batch, ordinal = batch_utterances(ctx)
    p = ctx.params
    overrides: dict[str, Any] = dict(p.get(FIT_PARAM) or {})
    batch = [u.model_copy(update={"budget_ms": min(u.budget_ms, int(overrides[u.id]["budget_ms"]))})
             if u.id in overrides else u for u in batch]  # fmt: skip
    rate = float(job_voice(ctx)["rate_sps"])
    edits: dict[str, str] = dict(p.get(EDITS_PARAM) or {})
    tolerance = float(p.get("tolerance", 1.05))
    max_retries = int(p.get("max_retries", MAX_ADAPT_RETRIES))
    glossary = st.job_glossary(ctx.job)
    known = [e.preferred for e in glossary.entries] if glossary else []
    version = str(p.get("prompt", ADAPT_PROMPT_V2))
    phash = prompt_hash(version)
    model = _snap_model(ctx.job, "adapt")
    gl_hash = st._glossary_hash(ctx.job)  # pyright: ignore[reportPrivateUsage]
    cache = JsonCache(ctx.ws.cache_dir, "adapt")
    engine_params = {k: v for k, v in p.items() if k not in INJECTED_PARAMS}

    def key_of(u: Utterance) -> str:
        before, after = neighbours(doc, u.id)
        return cache_key({
            "algo": ADAPT_ALGO_VERSION, "translated": u.translated_text, "budget": u.budget_ms,
            "rate": rate, "engine": ctx.task.engine_id, "model": model, "prompt": phash,
            "glossary": gl_hash, "context": [before, after], "params": engine_params,
        })  # fmt: skip

    def terms_of(u: Utterance) -> list[str]:
        low = u.translated_text.lower()
        return [t for t in known if t.lower() in low]

    def verdict(u: Utterance, text: str) -> AdaptVerdict:
        return validate_adaptation(u.translated_text, text, terms_of(u), u.budget_ms, rate,
                                   tolerance, known)  # fmt: skip

    units: dict[str, DubUnit] = {}
    pending: list[Utterance] = []
    for u in batch:
        if u.id in edits:
            text = edits[u.id]
            ratio = verdict(u, text).compression
            units[u.id] = _dub_unit(u, dub_text=text, estimated_ms=estimate_ms(text, rate),
                                    adaptation_status="manual", attempts=0, compression=ratio,
                                    reasons=[])  # fmt: skip
        elif not _adaptation_enabled(ctx.job):
            units[u.id] = _dub_unit(u, dub_text=u.translated_text, estimated_ms=u.estimated_ms,
                                    adaptation_status="disabled", attempts=0, compression=1.0,
                                    reasons=[])  # fmt: skip
        elif u.estimated_ms <= u.budget_ms:
            units[u.id] = _dub_unit(u, dub_text=u.translated_text, estimated_ms=u.estimated_ms,
                                    adaptation_status="passthrough", attempts=0, compression=1.0,
                                    reasons=[])  # fmt: skip
        elif (hit := cache.get(key_of(u))) is not None:
            units[u.id] = _dub_unit(u, **{**hit, "cached": True})
        else:
            pending.append(u)

    attempts: dict[str, int] = {u.id: 0 for u in pending}
    reasons: dict[str, list[str]] = {u.id: [] for u in pending}
    calls = 0
    engine: dict[str, Any] = {}
    for attempt in range(max_retries + 1):
        if not pending:
            break
        items: list[AdaptItemIn] = []
        for u in pending:
            before, after = neighbours(doc, u.id)
            items.append(AdaptItemIn(
                id=u.id, source_text=u.source_text, translated_text=u.translated_text,
                target_syllables=target_syllables(u.budget_ms, rate), glossary_terms=terms_of(u),
                context_before=before, context_after=after, reasons=reasons[u.id],
            ))  # fmt: skip
        out = ctx.work_dir / f"adapt_attempt{attempt}.json"
        req = AdaptBatchRequest(
            schema_version=1, kind="adapt", target_locale=ctx.job.target_locale, units=items,
            params=engine_params, attempt=attempt, output_path=str(out),
        )  # fmt: skip
        runtime = st._runtime(ctx)  # pyright: ignore[reportPrivateUsage]
        runtime.request(req.model_dump(mode="json"))
        calls += 1
        result = st._read_model(  # pyright: ignore[reportPrivateUsage]
            AdaptBatchResult, out, "saída da adaptação"
        )
        engine = {"engine_id": result.engine_id, "model_id": result.model_id,
                  "model_revision": result.model_revision}  # fmt: skip
        got, _missing = validate_ids([u.id for u in pending],
                                     [(a.id, a.dub_text) for a in result.units])  # fmt: skip
        retry: list[Utterance] = []
        missing = "TRUNCATED" if result.structure_error == "TRUNCATED" else "STRUCTURE"
        for u in pending:
            attempts[u.id] += 1
            text = got.get(u.id)
            v = AdaptVerdict(False, [missing]) if text is None else verdict(u, text)
            if v.ok and text is not None:
                units[u.id] = _dub_unit(u, dub_text=text, estimated_ms=estimate_ms(text, rate),
                                        adaptation_status="adapted", attempts=attempts[u.id],
                                        compression=v.compression, reasons=[])  # fmt: skip
            else:
                reasons[u.id] = v.reasons
                retry.append(u)
        pending = retry
    for u in pending:
        units[u.id] = _dub_unit(u, dub_text=u.translated_text, estimated_ms=u.estimated_ms,
                                adaptation_status="failed_validation", attempts=attempts[u.id],
                                compression=1.0, reasons=reasons[u.id])  # fmt: skip
    for u in batch:
        d = units[u.id]
        if d.adaptation_status in ("adapted", "failed_validation") and not d.cached:
            cache.put(key_of(u), d.model_dump(include={
                "dub_text", "estimated_ms", "adaptation_status", "attempts", "compression",
                "reasons",
            }))  # fmt: skip
    out_doc = DubDoc(
        schema_version=1, batch_ordinal=ordinal, target_locale=ctx.job.target_locale,
        rate_sps=rate, prompt_hash=phash, engine=engine, llm_calls=calls,
        units=[units[u.id] for u in batch],
    )  # fmt: skip
    path = ctx.work_dir / "dub_batch.json"
    path.write_text(out_doc.model_dump_json(), encoding="utf-8")
    counts: dict[str, int] = {}
    for d in out_doc.units:
        counts[d.adaptation_status] = counts.get(d.adaptation_status, 0) + 1
    return st.StageOutcome(
        [("dub", path, "dub_batch", "json")],
        {"units": len(batch), "llm_calls": calls, "status": counts,
         "cached": sum(d.cached for d in out_doc.units)},
    )  # fmt: skip


def _tts_voice(ctx: st.StageContext) -> TTSVoice:
    snap = job_voice(ctx)
    vid = str(snap.get("id") or NO_VOICE)
    if vid == NO_VOICE:
        return TTSVoice(id=NO_VOICE, reference_wav=None, reference_text=None,
                        reference_sha256=None)  # fmt: skip
    v = load_voice(ctx.ws.voices_dir, vid)
    if v.reference_sha256 != snap.get("reference_sha256"):
        msg = f"a referência da voz {vid!r} mudou desde a criação do job"
        raise BabelithError(ErrorCode.INVALID_INPUT, msg)
    return TTSVoice(id=vid, reference_wav=v.reference_wav, reference_text=v.reference_text,
                    reference_sha256=v.reference_sha256)  # fmt: skip


def take_defects(path: Path, max_silence_ratio: float) -> list[str]:
    """Reasons to re-synthesize a take, measured in the core (ADR 0006 §5)."""
    try:
        s = analyze_wav(path)
    except (OSError, RuntimeError, ValueError):
        return ["UNREADABLE"]
    if s.duration_ms <= 0:
        return ["EMPTY"]
    out: list[str] = []
    if s.clipped_ratio > 0:
        out.append("CLIPPING")
    if s.silence_ratio > max_silence_ratio:
        out.append("SILENCE")
    return out


def run_tts(ctx: st.StageContext) -> st.StageOutcome:
    """Synthesize one batch (ADR 0006 §5).

    Cache hits are reused; the rest go to the engine in one request per attempt. Each take is
    measured here; empty, clipped or mostly silent takes are retried with ``seed + attempt``
    (at most ``max_retries``). Persistent failure gives a ``failed`` take (TTS_FAILED).
    """
    _doc, batch, ordinal = batch_utterances(ctx)
    dub_path = ctx.inputs.get(f"dub@{ctx.task.unit_key}")
    if dub_path is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"adaptação ausente: {ctx.task.unit_key}")
    dub_doc = st._read_model(DubDoc, dub_path, "adaptação")  # pyright: ignore[reportPrivateUsage]
    dub = {d.id: d for d in dub_doc.units}
    p = ctx.params
    snap: dict[str, Any] = json.loads(ctx.job.profile_snapshot_json)
    desc: dict[str, Any] = snap["engines"]["tts"]
    model = _snap_model(ctx.job, "tts")
    revision = str(model.get("model_revision") or desc.get("model_revision") or "")
    can_target = "duration_control" in (desc.get("capabilities") or [])
    engine_params = {k: v for k, v in p.items() if k != "behavior"}
    seed = int(p.get("seed", 0))
    max_retries = int(p.get("max_retries", 2))
    max_silence = float(p.get("max_silence_ratio", 0.5))
    voice = _tts_voice(ctx)
    cache = TTSCache(ctx.ws.cache_dir)

    plan: dict[str, tuple[str, int | None, str]] = {}  # id -> (text, target_ms, cache key)
    for u in batch:
        d = dub.get(u.id)
        if d is None:
            raise BabelithError(ErrorCode.INVALID_INPUT, f"unidade sem adaptação: {u.id}")
        target = d.budget_ms if can_target and d.estimated_ms > d.budget_ms else None
        key = tts_cache_key(dub_text=d.dub_text, target_ms=target,
                            voice_sha=voice.reference_sha256, engine_id=ctx.task.engine_id,
                            model_revision=revision, params=engine_params, seed=seed)  # fmt: skip
        plan[u.id] = (d.dub_text, target, key)

    def make_take(u: Utterance, **kw: Any) -> Take:
        text, target, _ = plan[u.id]
        dur = int(kw.get("duration_ms", 0))
        over = max(0, u.start_ms + dur - u.window_end_ms) if kw.get("status") == "ok" else 0
        return Take(id=u.id, start_ms=u.start_ms, window_end_ms=u.window_end_ms, dub_text=text,
                    target_ms=target, over_window_ms=over, **kw)  # fmt: skip

    staging = cache.staging_dir
    staging.mkdir(parents=True, exist_ok=True)

    def harvest(u: Utterance, wav: Path) -> list[str]:
        """Move one finished take into the cache; returns its defects (then it is dropped)."""
        bad = take_defects(wav, max_silence)
        if not bad:
            s = analyze_wav(wav)
            cache.put(plan[u.id][2], wav, duration_ms=s.duration_ms, sample_rate=s.sample_rate)
        wav.unlink(missing_ok=True)
        return bad

    for u in batch:  # takes finished by an interrupted earlier attempt (kill, crash, OOM)
        staged = staging / f"{plan[u.id][2]}.wav"
        if staged.is_file() and cache.get(plan[u.id][2]) is None:
            harvest(u, staged)

    done: dict[str, Take] = {}
    pending: list[Utterance] = []
    for u in batch:
        hit = cache.get(plan[u.id][2])
        if hit is not None:
            done[u.id] = make_take(u, wav_path=str(hit.path), duration_ms=hit.duration_ms,
                                   sample_rate=hit.sample_rate, attempts=0, cached=True,
                                   status="ok")  # fmt: skip
        else:
            pending.append(u)

    attempts = {u.id: 0 for u in pending}
    reasons: dict[str, list[str]] = {u.id: [] for u in pending}
    synthesized = 0
    engine: dict[str, Any] = {}
    for attempt in range(max_retries + 1):
        if not pending:
            break
        out = ctx.work_dir / f"tts_attempt{attempt}.json"
        req = TTSBatchRequest(
            schema_version=1, kind="tts", locale=ctx.job.target_locale, voice=voice,
            items=[TTSItemIn(id=u.id, text=plan[u.id][0], target_ms=plan[u.id][1],
                             file=plan[u.id][2]) for u in pending],
            seed=seed + attempt, attempt=attempt, params=engine_params,
            out_dir=str(staging), output_path=str(out),
        )  # fmt: skip
        runtime = st._runtime(ctx)  # pyright: ignore[reportPrivateUsage]
        runtime.request(req.model_dump(mode="json"))
        result = st._read_model(  # pyright: ignore[reportPrivateUsage]
            TTSBatchResult, out, "saída do TTS"
        )
        engine = {"engine_id": result.engine_id, "model_id": result.model_id,
                  "model_revision": result.model_revision}  # fmt: skip
        synthesized += result.synthesized
        got = {k.id: k for k in result.items}
        retry: list[Utterance] = []
        for u in pending:
            attempts[u.id] += 1
            k = got.get(u.id)
            wav = staging / f"{plan[u.id][2]}.wav"
            if k is None or Path(k.wav_path).resolve() != wav.resolve() or not wav.is_file():
                bad = ["MISSING"]
            else:
                bad = harvest(u, wav)
            c = cache.get(plan[u.id][2]) if not bad else None
            if c is not None:
                done[u.id] = make_take(u, wav_path=str(c.path), duration_ms=c.duration_ms,
                                       sample_rate=c.sample_rate, attempts=attempts[u.id],
                                       cached=False, status="ok")  # fmt: skip
            else:
                reasons[u.id] = bad
                retry.append(u)
        pending = retry
    for u in pending:
        done[u.id] = make_take(u, wav_path="", duration_ms=0, sample_rate=0,
                               attempts=attempts[u.id], cached=False, status="failed",
                               reasons=reasons[u.id])  # fmt: skip
    doc = TakesDoc(schema_version=1, batch_ordinal=ordinal, engine=engine, voice_id=voice.id,
                   synthesized=synthesized, takes=[done[u.id] for u in batch])  # fmt: skip
    path = ctx.work_dir / "takes.json"
    path.write_text(doc.model_dump_json(), encoding="utf-8")
    return st.StageOutcome(
        [("takes", path, "dub_takes", "json")],
        {"units": len(batch), "synthesized": synthesized,
         "cached": sum(k.cached for k in doc.takes),
         "failed": sum(k.status == "failed" for k in doc.takes),
         "over_window": sum(k.over_window_ms > 0 for k in doc.takes)},
    )  # fmt: skip


FIT_SR = 48_000
PEAK_CAP_DBFS = -1.0


def _fit_inputs(
    ctx: st.StageContext,
) -> tuple[UtterancesDoc, dict[str, DubUnit], dict[str, Take]]:
    path = ctx.inputs.get("utterances")
    if path is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, "utterances ausentes")
    doc = st._read_model(UtterancesDoc, path, "utterances")  # pyright: ignore[reportPrivateUsage]
    units = {u.id: u for d in _batch_docs(ctx, "dub", DubDoc, "adaptação") for u in d.units}
    takes = {k.id: k for d in _batch_docs(ctx, "takes", TakesDoc, "takes") for k in d.takes}
    expected = {u.id for u in doc.utterances}
    if set(takes) != expected or set(units) != expected:
        raise BabelithError(ErrorCode.INVALID_INPUT, "lotes de dublagem incompletos")
    return doc, units, takes


def _missing_take(ctx: st.StageContext, uid: str) -> BabelithError:
    msg = f"take ausente no cache ({uid}): rode `babelith jobs retry {ctx.job.id}`"
    return BabelithError(ErrorCode.INVALID_INPUT, msg)


def run_fit(ctx: st.StageContext) -> st.StageOutcome:
    """Fit every ok take into its window (spec §5.5, ADR 0007 §2): lead, bounded ``atempo``,
    per-take level; fitted takes go to the content-addressed ``fit`` cache."""
    doc, units, takes = _fit_inputs(ctx)
    fp = fit_params(ctx.params)
    rounds: dict[str, dict[str, int]] = dict(ctx.params.get(FIT_PARAM) or {})
    inputs: list[FitInput] = []
    for u in doc.utterances:
        k = takes[u.id]
        ok = k.status == "ok"
        if ok and not Path(k.wav_path).is_file():
            raise _missing_take(ctx, u.id)
        inputs.append(FitInput(
            id=u.id, start_ms=u.start_ms, window_start_ms=u.window_start_ms,
            window_end_ms=u.window_end_ms, duration_ms=k.duration_ms if ok else 0, ok=ok,
            estimated_ms=units[u.id].estimated_ms, target_ms=k.target_ms,
        ))  # fmt: skip
    by_id = {u.id: u for u in doc.utterances}
    cache = TTSCache(ctx.ws.cache_dir, "fit")
    work = ctx.work_dir / "fit"
    work.mkdir(parents=True, exist_ok=True)
    items: list[FitItem] = []
    rendered = cached = 0
    for p in plan_fit(inputs, fp.max_tempo):
        u, k, d = by_id[p.id], takes[p.id], units[p.id]
        wav, final, gain = "", 0, 0.0
        if p.status != "failed":
            # an ``ok`` take is cut to its planned slot: a few samples past a whole ms (24 kHz
            # takes, atempo output) would otherwise spill into the next take (review M5 #1)
            slot = None
            if p.status == "ok":
                slot = (ms_to_sample(p.placed_start_ms + p.final_ms, FIT_SR)
                        - ms_to_sample(p.placed_start_ms, FIT_SR))  # fmt: skip
            key = cache_key({"take": Path(k.wav_path).stem, "tempo": p.tempo,
                             "rms": fp.rms_target_dbfs, "peak": PEAK_CAP_DBFS, "sr": FIT_SR,
                             "frames": slot, "algo": FIT_ALGO_VERSION})  # fmt: skip
            hit = cache.get(key)
            if hit is None:
                sped, leveled = work / f"{p.id}.tempo.wav", work / f"{p.id}.wav"
                try:
                    final = render_take(Path(k.wav_path), sped, p.tempo, FIT_SR)
                except FFmpegError as e:
                    raise BabelithError(
                        ErrorCode.INVALID_OUTPUT, f"FFmpeg falhou no take {p.id}: {e}"
                    ) from e
                gain = level_gain_db(sped, fp.rms_target_dbfs, PEAK_CAP_DBFS)
                apply_gain(sped, leveled, gain, slot)
                if slot is not None:
                    final = min(final, p.final_ms)
                hit = cache.put(key, leveled, duration_ms=final, sample_rate=FIT_SR,
                                meta={"gain_db": gain})  # fmt: skip
                sped.unlink(missing_ok=True)
                leveled.unlink(missing_ok=True)
                rendered += 1
            else:
                cached += 1
            wav, final, gain = str(hit.path), hit.duration_ms, float(hit.meta.get("gain_db", 0.0))
        overflow = (
            max(0, p.placed_start_ms + final - u.window_end_ms) if p.status == "over_window" else 0
        )
        items.append(FitItem(
            id=p.id, status=p.status, start_ms=u.start_ms, placed_start_ms=p.placed_start_ms,
            window_start_ms=u.window_start_ms, window_end_ms=u.window_end_ms,
            natural_ms=k.duration_ms if k.status == "ok" else 0, final_ms=final, tempo=p.tempo,
            shift_ms=p.shift_ms, overflow_ms=overflow if p.status == "over_window" else 0,
            gain_db=gain, squeeze=p.squeeze, wav_path=wav, budget_ms=d.budget_ms,
            estimated_ms=d.estimated_ms,
            adaptation_status=d.adaptation_status,
            round=int(rounds.get(p.id, {}).get("round", 0)),
        ))  # fmt: skip
    out_doc = FitDoc(schema_version=1, max_tempo=fp.max_tempo, items=items,
                     missing_translation=list(doc.missing_translation))  # fmt: skip
    path = ctx.work_dir / "fit.json"
    path.write_text(out_doc.model_dump_json(), encoding="utf-8")
    return st.StageOutcome(
        [("fit", path, "dub_fit", "json")],
        {"items": len(items), "rendered": rendered, "cached": cached,
         "over_window": sum(i.status == "over_window" for i in items),
         "fast_speech": sum(i.squeeze is not None and i.squeeze > fp.max_tempo for i in items),
         "tempo_applied": sum(i.tempo > 1.0 for i in items),
         "shifted": sum(i.shift_ms > 0 for i in items)},
    )  # fmt: skip


def _ffmpeg(args: list[str], what: str) -> None:
    proc = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace")[-400:]
        raise BabelithError(ErrorCode.INVALID_OUTPUT, f"FFmpeg falhou ({what}): {err}")


def _frames(path: Path) -> int:
    return int(sf.info(str(path)).frames)


def run_mix(ctx: st.StageContext) -> st.StageOutcome:
    """The dub track (ADR 0007 §4): every fitted take at its placed start on a 48 kHz timeline
    as long as the source audio, then two-pass ``loudnorm`` to a stereo FLAC. A track with no
    audible take is written as silence (no loudnorm on ``-inf``)."""
    path, fit_path = ctx.inputs.get("utterances"), ctx.inputs.get("fit")
    if path is None or fit_path is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, "utterances ou encaixe ausentes")
    doc = st._read_model(UtterancesDoc, path, "utterances")  # pyright: ignore[reportPrivateUsage]
    fit = st._read_model(FitDoc, fit_path, "encaixe")  # pyright: ignore[reportPrivateUsage]
    mp = mix_params(ctx.params)
    sr = mp.sample_rate
    clips: list[PlacedClip] = []
    for i in fit.items:
        if not i.wav_path:
            continue
        if not Path(i.wav_path).is_file():
            raise _missing_take(ctx, i.id)
        clips.append(PlacedClip(i.id, i.placed_start_ms, Path(i.wav_path)))
    mono = ctx.work_dir / "dub_mono.wav"
    timeline = render_timeline(clips, doc.audio_duration_ms, mono, sample_rate=sr)
    try:
        stats = measure_loudness(mono, mp.loudness_lufs, mp.true_peak_dbtp, mp.lra)
    except FFmpegError as e:
        raise BabelithError(ErrorCode.INVALID_OUTPUT, f"FFmpeg falhou (loudness): {e}") from e
    track = ctx.work_dir / "dub_track.flac"
    normalized = math.isfinite(stats.input_i)
    if normalized:
        args = build_loudnorm_args(mono, track, stats, i=mp.loudness_lufs, tp=mp.true_peak_dbtp,
                                   lra=mp.lra, sample_rate=sr, channels=mp.channels,
                                   codec="flac")  # fmt: skip
    else:
        args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n", "-i",
                str(mono), "-ac", str(mp.channels), "-ar", str(sr), "-c:a", "flac",
                "-sample_fmt", "s16", str(track)]  # fmt: skip
    _ffmpeg(args, "loudnorm" if normalized else "faixa silenciosa")
    if _frames(track) != timeline.total_samples:
        msg = f"a faixa dublada tem {_frames(track)} amostras; esperado {timeline.total_samples}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg)
    out_i = out_tp = None
    if normalized:
        final = measure_loudness(track, mp.loudness_lufs, mp.true_peak_dbtp, mp.lra)
        out_i, out_tp = final.input_i, final.input_tp
    units = [u for d in _batch_docs(ctx, "dub", DubDoc, "adaptação") for u in d.units]
    takes = [k for d in _batch_docs(ctx, "takes", TakesDoc, "takes") for k in d.takes]
    report = build_dub_report(doc, units, takes)
    block = fit_block(fit)
    report.update({
        "over_window": block["over_window"], "fit": block,
        "loudness": {"input_i": stats.input_i if normalized else None, "output_i": out_i,
                     "output_tp": out_tp, "target_i": mp.loudness_lufs,
                     "target_tp": mp.true_peak_dbtp, "normalized": normalized},
        "overlaps": len(timeline.overlaps), "truncated": len(timeline.truncated),
        "sample_rate": sr, "channels": mp.channels, "duration_ms": doc.audio_duration_ms,
    })  # fmt: skip
    mono.unlink(missing_ok=True)
    report_path = ctx.work_dir / "dub_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return st.StageOutcome(
        [("dub_track", track, "dub_track", "flac"),
         ("dub_report", report_path, "dub_report", "json")],
        {"takes": len(clips), "overlaps": len(timeline.overlaps), "normalized": normalized,
         "over_window": block["over_window"]},
    )  # fmt: skip


def _batch_docs(ctx: st.StageContext, role: str, model: Any, what: str) -> list[Any]:
    keys = sorted(k for k in ctx.inputs if k.startswith(f"{role}@"))
    return [st._read_model(model, ctx.inputs[k], what) for k in keys]  # pyright: ignore[reportPrivateUsage]


def run_build_dub_preview(ctx: st.StageContext) -> st.StageOutcome:
    """Place every ok take at its utterance start on a 48 kHz mono track as long as the source
    audio (no fit: M5) and write ``dub_report.json`` (ADR 0006 §7)."""
    path = ctx.inputs.get("utterances")
    if path is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, "utterances ausentes")
    doc = st._read_model(UtterancesDoc, path, "utterances")  # pyright: ignore[reportPrivateUsage]
    units = [u for d in _batch_docs(ctx, "dub", DubDoc, "adaptação") for u in d.units]
    takes = [k for d in _batch_docs(ctx, "takes", TakesDoc, "takes") for k in d.takes]
    expected = {u.id for u in doc.utterances}
    if {k.id for k in takes} != expected or {u.id for u in units} != expected:
        raise BabelithError(ErrorCode.INVALID_INPUT, "lotes de dublagem incompletos")
    r48 = ctx.work_dir / "r48"
    r48.mkdir(parents=True, exist_ok=True)
    clips: list[PlacedClip] = []
    for k in takes:
        if k.status != "ok":
            continue
        src = Path(k.wav_path)
        if not src.is_file():
            msg = f"take ausente no cache ({k.id}): rode `babelith jobs retry {ctx.job.id}`"
            raise BabelithError(ErrorCode.INVALID_INPUT, msg)
        dst = r48 / f"{k.id}.wav"
        try:
            extract_audio(src, dst, 0, PREVIEW_SR, 1)
        except FFmpegError as e:
            raise BabelithError(
                ErrorCode.INVALID_OUTPUT, f"FFmpeg falhou no take {k.id}: {e}"
            ) from e
        clips.append(PlacedClip(k.id, k.start_ms, dst))
    wav = ctx.work_dir / "dub_preview.wav"
    timeline = render_timeline(clips, doc.audio_duration_ms, wav, sample_rate=PREVIEW_SR)
    report = build_dub_report(doc, units, takes)
    report.update({"sample_rate": PREVIEW_SR, "overlaps": len(timeline.overlaps),
                   "truncated": len(timeline.truncated)})  # fmt: skip
    report_path = ctx.work_dir / "dub_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return st.StageOutcome(
        [("dub_preview", wav, "dub_preview", "wav"),
         ("dub_report", report_path, "dub_report", "json")],
        {"takes": len(clips), "overlaps": len(timeline.overlaps),
         "tts_failed": report["tts_failed"], "over_window": report["over_window"]},
    )  # fmt: skip


DUB_EXECUTORS: dict[str, st.StageExecutor] = {
    "plan_utterances": run_plan_utterances,
    "adapt": run_adapt,
    "tts": run_tts,
    "build_dub_preview": run_build_dub_preview,
    "fit": run_fit,
    "mix": run_mix,
}
DUB_OUTPUT_ROLES: dict[str, frozenset[str]] = {
    "plan_utterances": frozenset({"utterances"}),
    "adapt": frozenset({"dub"}),
    "tts": frozenset({"takes"}),
    "build_dub_preview": frozenset({"dub_preview", "dub_report"}),
    "fit": frozenset({"fit"}),
    "mix": frozenset({"dub_track", "dub_report"}),
}
DUB_ALGO_VERSIONS: dict[str, int] = {
    "plan_utterances": UTTER_ALGO_VERSION,
    "adapt": ADAPT_ALGO_VERSION,
    "tts": TTS_ALGO_VERSION,
    "build_dub_preview": PREVIEW_ALGO_VERSION,
    "fit": FIT_ALGO_VERSION,
    "mix": MIX_ALGO_VERSION,
}
