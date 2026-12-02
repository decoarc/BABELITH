"""Adaptation artifact of one ``adapt`` batch (ADR 0006 §3) and the issues it implies."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from babelith.asr.transcript import IssueSpec

AdaptationStatus = Literal["passthrough", "adapted", "failed_validation", "manual", "disabled"]


class _Doc(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DubUnit(_Doc):
    id: str
    start_ms: int
    end_ms: int
    window_start_ms: int
    window_end_ms: int
    budget_ms: int
    translated_text: str
    dub_text: str
    estimated_ms: int
    adaptation_status: AdaptationStatus
    attempts: int
    compression: float
    reasons: list[str]
    cached: bool = False


class DubDoc(_Doc):
    schema_version: Literal[1]
    batch_ordinal: int
    target_locale: str
    rate_sps: float
    prompt_hash: str | None
    engine: dict[str, Any]
    llm_calls: int
    units: list[DubUnit]


def issues_from_dub(doc: DubDoc, compression_warning: float = 0.6) -> list[IssueSpec]:
    """``failed_validation`` → ADAPTATION_FAILED; a strong cut → ADAPTATION_CHECK (warnings).

    Messages carry reason codes and numbers only; the excerpt is the translation (DB only).
    """
    out: list[IssueSpec] = []
    for u in doc.units:
        if u.adaptation_status == "failed_validation":
            msg = (f"adaptação falhou ({', '.join(u.reasons) or 'sem resposta'}); a dublagem usa "
                   f"a tradução fiel e pode não caber em {u.budget_ms} ms")  # fmt: skip
            out.append(IssueSpec("ADAPTATION_FAILED", "warning", msg, u.translated_text,
                                 u.start_ms, u.end_ms))  # fmt: skip
        elif u.adaptation_status == "adapted" and u.compression < compression_warning:
            msg = (
                f"adaptação cortou muito (razão de sílabas {u.compression:.2f}); confira o sentido"
            )
            out.append(IssueSpec("ADAPTATION_CHECK", "warning", msg, u.translated_text,
                                 u.start_ms, u.end_ms))  # fmt: skip
    return out
