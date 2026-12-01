"""Translation artifact of one batch (``translation_batch``) and the issues it implies."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from babelith.asr.transcript import IssueSpec

UnitStatus = Literal["ok", "warning", "missing"]


class _Doc(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TranslationUnit(_Doc):
    id: str
    start_ms: int
    end_ms: int
    source_text: str
    translated_text: str | None
    attempts: int
    codes: list[str]
    detail: str = ""
    status: UnitStatus


class TranslationDoc(_Doc):
    schema_version: Literal[1]
    batch_ordinal: int
    source_locale: str
    target_locale: str
    glossary_hash: str | None
    engine: dict[str, Any]
    units: list[TranslationUnit]


def issues_from_translation(doc: TranslationDoc) -> list[IssueSpec]:
    """``missing`` → TRANSLATION_MISSING (blocker); ``warning`` → TRANSLATION_CHECK (warning).

    Messages carry codes, numbers and glossary terms only; the excerpt is the source text
    (local database only, spec §5.3)."""
    out: list[IssueSpec] = []
    for u in doc.units:
        codes = ", ".join(u.codes)
        if u.status == "missing":
            msg = f"sem tradução válida após {u.attempts} tentativas ({codes})"
            out.append(IssueSpec("TRANSLATION_MISSING", "blocker", msg, u.source_text,
                                 u.start_ms, u.end_ms))  # fmt: skip
        elif u.status == "warning":
            msg = f"conferir a tradução: {u.detail or codes}"
            out.append(IssueSpec("TRANSLATION_CHECK", "warning", msg, u.source_text,
                                 u.start_ms, u.end_ms))  # fmt: skip
    return out
