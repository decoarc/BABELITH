"""TTS artifact of one ``tts`` batch (ADR 0006 §5) and the issues it implies."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from babelith.asr.transcript import IssueSpec


class _Doc(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Take(_Doc):
    id: str
    start_ms: int
    window_end_ms: int
    dub_text: str
    wav_path: str  # in the content-addressed cache (absolute); "" when failed
    duration_ms: int
    sample_rate: int
    target_ms: int | None
    attempts: int
    cached: bool
    over_window_ms: int
    status: Literal["ok", "failed"]
    reasons: list[str] = []


class TakesDoc(_Doc):
    schema_version: Literal[1]
    batch_ordinal: int
    engine: dict[str, Any]
    voice_id: str
    synthesized: int
    takes: list[Take]


def issues_from_takes(doc: TakesDoc) -> list[IssueSpec]:
    """``failed`` → TTS_FAILED (blocker); a take longer than its window → DUB_OVER_WINDOW
    (warning; fit is M5). The excerpt is the dub text (local database only)."""
    out: list[IssueSpec] = []
    for k in doc.takes:
        end = k.start_ms + k.duration_ms
        if k.status == "failed":
            msg = f"síntese falhou após {k.attempts} tentativas ({', '.join(k.reasons)})"
            out.append(IssueSpec("TTS_FAILED", "blocker", msg, k.dub_text, k.start_ms,
                                 k.window_end_ms))  # fmt: skip
        elif k.over_window_ms > 0:
            msg = (f"a fala dura {k.duration_ms} ms e passa {k.over_window_ms} ms da janela; "
                   "encurte o texto (dub edit) ou aguarde o ajuste do M5")  # fmt: skip
            out.append(IssueSpec("DUB_OVER_WINDOW", "warning", msg, k.dub_text, k.start_ms, end))
    return out
