"""Speech-rate calibration of a reference voice per TTS engine (ADR 0006 §4).

Synthesizes ``config/voices/calibration_ptbr.txt`` with the voice through the engine runtime
and stores mean/stdev syllables per second (the planner's own syllable count, over the whole
take: that is the time a dub take occupies). GPU engines: run in the user's terminal.
"""

from __future__ import annotations

import shutil
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from babelith.adaptation.speech import count_syllables_pt
from babelith.application.context import AppContext
from babelith.audio.qa import analyze_wav
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import new_id
from babelith.engines.contracts import TTSBatchRequest, TTSBatchResult, TTSItemIn, TTSVoice
from babelith.engines.registry import load_registry
from babelith.engines.supervisor import EngineRuntime
from babelith.voices.profile import load_voice, save_rate

CALIBRATION_FILE = ("config", "voices", "calibration_ptbr.txt")
MIN_TAKES = 10


@dataclass(frozen=True)
class CalibrationResult:
    voice_id: str
    engine_id: str
    mean_sps: float
    stdev_sps: float
    n: int


def calibration_sentences(ctx: AppContext) -> list[str]:
    path = ctx.repo_root.joinpath(*CALIBRATION_FILE)
    lines = path.read_text("utf-8").splitlines()
    return [s.strip() for s in lines if s.strip() and not s.lstrip().startswith("#")]


def calibrate_voice(
    ctx: AppContext, voice_id: str, engine_id: str, model: str | None = None, seed: int = 1234
) -> CalibrationResult:
    voice = load_voice(ctx.ws.voices_dir, voice_id)
    desc = load_registry(ctx.engines_path).get(engine_id)
    if desc is None or desc.stage != "tts":
        raise BabelithError(ErrorCode.INVALID_INPUT, f"engine de TTS desconhecida: {engine_id}")
    if model is not None and model not in desc.models:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"modelo desconhecido: {model}")
    spec = desc.models[model] if model else next(iter(desc.models.values()))
    sentences = calibration_sentences(ctx)
    work = ctx.ws.tmp_dir / f"calibrate-{new_id('cal')}"
    work.mkdir(parents=True)
    payload: dict[str, Any] = {
        "model_path": str(ctx.ws.models_dir / spec.dir), "model_id": spec.model_id,
        "model_revision": spec.model_revision, "behavior": {},
    }  # fmt: skip
    try:
        rt = EngineRuntime.start(desc, ctx.ws, ctx.settings.execution, new_id("wks"), payload,
                                 repo_root=ctx.repo_root)  # fmt: skip
        try:
            out = work / "result.json"
            req = TTSBatchRequest(
                schema_version=1, kind="tts", locale="pt-BR", seed=seed, attempt=0, params={},
                items=[TTSItemIn(id=f"cal_{i:02d}", text=s) for i, s in enumerate(sentences)],
                voice=TTSVoice(id=voice.id, reference_wav=voice.reference_wav,
                               reference_text=voice.reference_text,
                               reference_sha256=voice.reference_sha256),
                out_dir=str(work / "takes"), output_path=str(out),
            )  # fmt: skip
            rt.request(req.model_dump(mode="json"))
            result = TTSBatchResult.model_validate_json(out.read_text("utf-8"))
        finally:
            rt.shutdown()
        texts = {f"cal_{i:02d}": s for i, s in enumerate(sentences)}
        rates: list[float] = []
        for item in result.items:
            dur = analyze_wav(Path(item.wav_path)).duration_ms
            if dur > 0 and item.id in texts:
                rates.append(count_syllables_pt(texts[item.id]) / (dur / 1000))
        if len(rates) < MIN_TAKES:
            msg = f"calibração com poucos takes válidos ({len(rates)}/{len(sentences)})"
            raise BabelithError(ErrorCode.INVALID_OUTPUT, msg)
        mean, stdev = statistics.fmean(rates), statistics.pstdev(rates)
        save_rate(ctx.ws.voices_dir, voice.id, engine_id, round(mean, 3), round(stdev, 3),
                  len(rates))  # fmt: skip
        return CalibrationResult(voice.id, engine_id, round(mean, 3), round(stdev, 3), len(rates))
    finally:
        shutil.rmtree(work, ignore_errors=True)
