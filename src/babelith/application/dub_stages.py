"""Dubbing stage executors (ADR 0006). Registered into ``stages.STAGE_EXECUTORS``."""

from __future__ import annotations

import json
from typing import Any

from babelith.adaptation.budget import estimate_ms, target_syllables
from babelith.adaptation.prompt import ADAPT_PROMPT_V2, prompt_hash
from babelith.application import stages as st
from babelith.audio.vad import speech_onsets
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.dub.adapt_validate import AdaptVerdict, validate_adaptation, validate_ids
from babelith.dub.cache import JsonCache, cache_key
from babelith.dub.doc import DubDoc, DubUnit
from babelith.dub.utterances import (
    UnitSpan,
    Utterance,
    UtterancesDoc,
    dub_batch,
    neighbours,
    plan_utterances,
)
from babelith.engines.contracts import AdaptBatchRequest, AdaptBatchResult, AdaptItemIn
from babelith.infrastructure.db.models import Job
from babelith.translate.units import SentencesDoc, batch_ordinal

# Bump when the stage's algorithm changes (fingerprint input).
UTTER_ALGO_VERSION = 1
ADAPT_ALGO_VERSION = 1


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
    translated, _missing = st.translations_from_inputs(ctx.inputs, doc)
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
MAX_ADAPT_RETRIES = 2


def utterances_per_task(job: Job) -> int:
    snap: dict[str, Any] = json.loads(job.profile_snapshot_json)
    return int(snap.get("profile", {}).get("params", {}).get("utterances", {})
               .get("units_per_task", 40))  # fmt: skip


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
    engine_params = {k: v for k, v in p.items() if k not in ("behavior", EDITS_PARAM)}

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
        for u in pending:
            attempts[u.id] += 1
            text = got.get(u.id)
            v = AdaptVerdict(False, ["STRUCTURE"]) if text is None else verdict(u, text)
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


DUB_EXECUTORS: dict[str, st.StageExecutor] = {
    "plan_utterances": run_plan_utterances,
    "adapt": run_adapt,
}
DUB_OUTPUT_ROLES: dict[str, frozenset[str]] = {
    "plan_utterances": frozenset({"utterances"}),
    "adapt": frozenset({"dub"}),
}
DUB_ALGO_VERSIONS: dict[str, int] = {
    "plan_utterances": UTTER_ALGO_VERSION,
    "adapt": ADAPT_ALGO_VERSION,
}
