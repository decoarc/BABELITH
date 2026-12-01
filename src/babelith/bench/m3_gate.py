"""M3 gate evaluation (spec §13): subtitles of real EN/ZH lessons, translated to PT-BR.

``collect_snapshot`` reads one job (plus, optionally, a second job of the same media with
another target, and the exported sidecars); ``evaluate_m3_gate`` is pure. Lesson text is used
in memory to re-run the checks but never written to the report. Human review of fidelity,
numbers and terms happens in the review sheet (``scripts/m3/review_sheet.py``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.exports import task_output
from babelith.application.issues import list_issues
from babelith.application.jobs import get_job, job_tasks
from babelith.asr.transcript import TranscriptDoc
from babelith.glossary import Glossary as GlossaryModel
from babelith.glossary import GlossaryEntry
from babelith.infrastructure.db.models import TaskAttempt
from babelith.infrastructure.workspace import Workspace
from babelith.quality.checks import check_translation
from babelith.text.sentences import is_cjk_locale
from babelith.translate.doc import TranslationDoc
from babelith.translate.units import SentencesDoc

EXTEND_MS = 1_000  # CueLimits.extend_ms: the last cue of a unit may reach into the gap
_TS = re.compile(r"(\d\d):(\d\d):(\d\d)[,.](\d{3}) --> (\d\d):(\d\d):(\d\d)[,.](\d{3})")


def _issue_starts(snap: Mapping[str, Any], code: str) -> set[int]:
    return {int(i["start_ms"]) for i in snap["issues"]
            if i["code"] == code and i.get("start_ms") is not None}  # fmt: skip


def _coverage_ids(snap: Mapping[str, Any]) -> bool:
    ids = [s["id"] for s in snap["sentences"]]
    tr = {t["id"]: t for t in snap["translations"]}
    if sorted(tr) != sorted(ids) or len(tr) != len(snap["translations"]):
        return False
    missing_issues = _issue_starts(snap, "TRANSLATION_MISSING")
    return all(t["translated_text"] or int(t["start_ms"]) in missing_issues for t in tr.values())


def _glossary(snap: Mapping[str, Any]) -> GlossaryModel | None:
    entries = snap.get("glossary")
    if not entries:
        return None
    return GlossaryModel(id="gate", version=1, locale=str(snap["target_locale"]),
                         entries=[GlossaryEntry(**e) for e in entries])  # fmt: skip


def _no_unflagged_violation(snap: Mapping[str, Any]) -> bool:
    glossary = _glossary(snap)
    flagged = _issue_starts(snap, "TRANSLATION_CHECK")
    for t in snap["translations"]:
        if not t["translated_text"]:
            continue
        violations = check_translation(t["source_text"], t["translated_text"], glossary)
        if violations and int(t["start_ms"]) not in flagged:
            return False
    return True


def _no_loss(snap: Mapping[str, Any]) -> bool:
    joiner = "" if is_cjk_locale(str(snap["locale"])) else " "
    kept = [s["text_normalized"].strip() for s in snap["segments"]
            if not s["excluded"] and s["text_normalized"].strip()]  # fmt: skip
    return joiner.join(kept) == joiner.join(s["text"] for s in snap["sentences"])


def _cues_within_units(snap: Mapping[str, Any]) -> bool:
    off = int(snap["offset_ms"])
    units = sorted(snap["sentences"], key=lambda u: u["start_ms"])
    for a, b in snap["target_cues"]:
        inside = [k for k, u in enumerate(units) if u["start_ms"] + off <= a]
        if not inside:
            return False
        k = inside[-1]
        u = units[k]
        limit = units[k + 1]["start_ms"] + off if k + 1 < len(units) else u["end_ms"] + off
        limit = min(limit, u["end_ms"] + off + EXTEND_MS)
        if not (a < b <= limit and a < u["end_ms"] + off):
            return False
    return bool(snap["target_cues"]) or not any(t["translated_text"] for t in snap["translations"])


def _target_reused_asr(snap: Mapping[str, Any]) -> bool:
    reuse = snap.get("reuse")
    return reuse is not None and int(reuse["asr_attempts_run"]) == 0


def _sidecars(snap: Mapping[str, Any]) -> bool:
    ex: Sequence[Mapping[str, Any]] = snap.get("exports") or []
    return len(ex) == 4 and len({e["path"] for e in ex}) == 4 and all(e["size"] > 0 for e in ex)


def evaluate_m3_gate(snap: Mapping[str, Any]) -> dict[str, bool]:
    return {
        "coverage_ids": _coverage_ids(snap),
        "no_unflagged_number_or_glossary_violation": _no_unflagged_violation(snap),
        "no_loss_in_sentences": _no_loss(snap),
        "cues_within_units": _cues_within_units(snap),
        "target_reused_asr": _target_reused_asr(snap),
        "sidecars_exported": _sidecars(snap),
    }


def gate_metrics(snap: Mapping[str, Any]) -> dict[str, Any]:
    tr = snap["translations"]
    codes: dict[str, int] = {}
    for t in tr:
        for c in t["codes"]:
            codes[c] = codes.get(c, 0) + 1
    return {
        "units": len(tr), "missing": sum(1 for t in tr if not t["translated_text"]),
        "warnings": sum(1 for t in tr if t["status"] == "warning"),
        "retried": sum(1 for t in tr if t.get("attempts", 1) > 1), "codes": codes,
        "target_cues": len(snap["target_cues"]),
        "issues_by_code": {c: sum(1 for i in snap["issues"] if i["code"] == c)
                           for c in sorted({i["code"] for i in snap["issues"]})},
    }  # fmt: skip


def render_markdown(
    snap: Mapping[str, Any], checks: Mapping[str, bool], metrics: Mapping[str, Any]
) -> str:
    lines = [f"# Gate M3 — job `{snap['job_id']}` ({snap['locale']} → {snap['target_locale']})",
             "", "| Check | Estado |", "|---|---|"]  # fmt: skip
    lines += [f"| {k} | {'PASS' if v else 'FAIL'} |" for k, v in checks.items()]
    lines += ["", "## Métricas", "", "```json", json.dumps(metrics, indent=1), "```", ""]
    return "\n".join(lines)


def _ts(m: re.Match[str], i: int) -> int:
    h, mi, s, ms = (int(m.group(i + k)) for k in range(4))
    return ((h * 60 + mi) * 60 + s) * 1000 + ms


def _cue_times(text: str) -> list[list[int]]:
    return [[_ts(m, 1), _ts(m, 5)] for m in _TS.finditer(text)]


def _asr_attempts_run(session: Session, job_id: str) -> int:
    n = 0
    for t in job_tasks(session, job_id):
        if t.stage != "asr":
            continue
        for a in session.scalars(select(TaskAttempt).where(TaskAttempt.task_id == t.id)):
            if not json.loads(a.metrics_json or "{}").get("cache_hit"):
                n += 1
    return n


def collect_snapshot(
    session: Session,
    ws: Workspace,
    job_id: str,
    second_job_id: str | None = None,
    export_paths: Sequence[Path] = (),
) -> dict[str, Any]:
    job = get_job(session, job_id)
    tasks = job_tasks(session, job.id)
    stage = {t.stage: t for t in tasks if t.unit_key == "full"}

    def read(stage_name: str, role: str) -> str:
        task = stage.get(stage_name)
        path = task_output(session, ws, task, role) if task is not None else None
        return path.read_text("utf-8") if path is not None else ""

    transcript = TranscriptDoc.model_validate_json(read("merge_transcript", "transcript"))
    sentences = SentencesDoc.model_validate_json(read("segment_sentences", "sentences"))
    translations: list[dict[str, Any]] = []
    for t in sorted((t for t in tasks if t.stage == "translate"), key=lambda t: t.unit_key):
        path = task_output(session, ws, t, "translation_batch")
        if path is None:
            continue
        doc = TranslationDoc.model_validate_json(path.read_text("utf-8"))
        translations += [u.model_dump() for u in doc.units]
    snap_json: dict[str, Any] = json.loads(job.profile_snapshot_json)
    glossary = snap_json.get("glossary")
    return {
        "job_id": job.id, "locale": sentences.locale, "target_locale": job.target_locale,
        "offset_ms": transcript.timeline_offset_ms,
        "segments": [{"text_normalized": s.text_normalized, "excluded": s.excluded}
                     for s in transcript.segments],
        "sentences": [{"id": u.id, "text": u.text, "start_ms": u.start_ms, "end_ms": u.end_ms}
                      for u in sentences.units],
        "translations": translations,
        "glossary": glossary["entries"] if glossary else None,
        "issues": [{"code": i.code, "start_ms": i.start_ms, "severity": i.severity}
                   for i in list_issues(session, job.id)],
        "target_cues": _cue_times(read("build_subtitles", "subs_target_srt")),
        "reuse": None if second_job_id is None
        else {"asr_attempts_run": _asr_attempts_run(session, second_job_id)},
        "exports": [{"path": str(p), "size": p.stat().st_size if p.is_file() else 0}
                    for p in export_paths],
    }  # fmt: skip
