"""Dubbing stage executors (ADR 0006). Registered into ``stages.STAGE_EXECUTORS``."""

from __future__ import annotations

import json
from typing import Any

from babelith.application import stages as st
from babelith.audio.vad import speech_onsets
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.dub.utterances import UnitSpan, UtterancesDoc, plan_utterances
from babelith.translate.units import SentencesDoc

# Bump when the stage's algorithm changes (fingerprint input).
UTTER_ALGO_VERSION = 1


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


DUB_EXECUTORS: dict[str, st.StageExecutor] = {"plan_utterances": run_plan_utterances}
DUB_OUTPUT_ROLES: dict[str, frozenset[str]] = {"plan_utterances": frozenset({"utterances"})}
DUB_ALGO_VERSIONS: dict[str, int] = {"plan_utterances": UTTER_ALGO_VERSION}
