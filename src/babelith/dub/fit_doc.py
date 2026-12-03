"""Artifact of the ``fit`` stage (ADR 0007 §2) and the issues it implies (§3)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from babelith.asr.transcript import IssueSpec


class _Doc(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FitItem(_Doc):
    id: str
    status: Literal["ok", "over_window", "failed", "missing"]
    start_ms: int
    placed_start_ms: int
    window_start_ms: int
    window_end_ms: int
    natural_ms: int  # the TTS take before atempo
    final_ms: int  # the fitted take, measured
    tempo: float
    shift_ms: int
    overflow_ms: int
    gain_db: float
    squeeze: float | None
    wav_path: str  # fitted take in the fit cache (absolute); "" unless ok/over_window
    budget_ms: int  # the budget the adaptation and the TTS used
    estimated_ms: int = 0  # the dub text's duration estimate (0: unknown, older docs)
    adaptation_status: str
    round: int  # re-fit rounds this utterance went through


class FitDoc(_Doc):
    schema_version: Literal[1]
    max_tempo: float
    items: list[FitItem]  # in time order
    missing_translation: list[str]


def refit_candidates(doc: FitDoc, max_rounds: int) -> list[FitItem]:
    """``over_window`` items that get another adaptation round (never a manual text)."""
    return [i for i in doc.items
            if i.status == "over_window" and i.adaptation_status != "manual"
            and i.round < max_rounds]  # fmt: skip


def issues_from_fit(doc: FitDoc, skip: frozenset[str] = frozenset()) -> list[tuple[str, IssueSpec]]:
    """(utterance id, issue): ``over_window`` → DUB_OVER_WINDOW blocker (unless in ``skip``, the
    items going to a re-fit round); squeeze above ``max_tempo`` → DUB_FAST_SPEECH warning.
    Messages carry ids and milliseconds only."""
    out: list[tuple[str, IssueSpec]] = []
    for i in doc.items:
        end = i.placed_start_ms + i.final_ms
        if i.status == "over_window" and i.id not in skip:
            msg = (f"a fala passa {i.overflow_ms} ms do fim da janela mesmo antecipada e a "
                   f"{i.tempo:g}x (rodadas de reencaixe: {i.round}); encurte o texto "
                   "(dub edit) ou aceite a exceção (jobs accept)")  # fmt: skip
            out.append((i.id, IssueSpec("DUB_OVER_WINDOW", "blocker", msg, None,
                                        i.placed_start_ms, end)))  # fmt: skip
        if i.squeeze is not None and i.squeeze > doc.max_tempo:
            msg = (f"o TTS comprimiu a fala {i.squeeze:g}x para caber no orçamento "
                   f"(limite {doc.max_tempo:g}x): pode soar acelerada")  # fmt: skip
            out.append((i.id, IssueSpec("DUB_FAST_SPEECH", "warning", msg, None,
                                        i.placed_start_ms, end)))  # fmt: skip
    return out
