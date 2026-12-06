"""Readable exports (ADR 0004 §10, ADR 0005 §6): copies of artifacts into
``<workspace>/exports``.

Never next to the original media, never over an existing file.
"""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.issues import list_issues
from babelith.application.jobs import JobConflict, get_job, job_tasks
from babelith.application.planning import is_dub_mode
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import (
    Artifact,
    Course,
    Job,
    MediaAsset,
    Task,
    TaskOutput,
)
from babelith.infrastructure.workspace import Workspace, safe_join
from babelith.util.hashing import sha256_file

SUPPORTED_FORMATS = ("srt", "vtt", "all")
_NON_SLUG = re.compile(r"[^a-z0-9]+")
_ROLES = {
    "srt": (("subs_source_srt", "source", "srt"), ("subs_target_srt", "target", "srt")),
    "vtt": (("subs_source_vtt", "source", "vtt"), ("subs_target_vtt", "target", "vtt")),
}


def slugify(text: str, fallback: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = _NON_SLUG.sub("-", ascii_text.lower()).strip("-")[:60].strip("-")
    return slug or fallback


def task_output(session: Session, ws: Workspace, task: Task, role: str) -> Path | None:
    out = session.scalar(
        select(TaskOutput).where(TaskOutput.task_id == task.id, TaskOutput.role == role)
    )
    art = session.get(Artifact, out.artifact_id) if out is not None else None
    return artifact_path(ws, art) if art is not None else None


# Writes the file at the given path (never over an existing one); receives the group's files
# written so far (a manifest hashes them).
Producer = Callable[[Path, list[Path]], None]


def write_group(
    directory: Path, stem: str, items: list[tuple[str, bytes | Path | Producer]]
) -> list[Path]:
    """Create every ``<stem>[-N]<suffix>`` with the same, smallest free N; never overwrites
    (exclusive create). A ``Path`` item is streamed (large files never sit in memory); a
    producer writes its own file (the MKV mux, the manifest). Any failure removes the files of
    the group written so far: a group is complete or absent."""
    directory.mkdir(parents=True, exist_ok=True)
    for n in range(1, 1000):
        base = stem if n == 1 else f"{stem}-{n}"
        paths = [directory / f"{base}{suffix}" for suffix, _ in items]
        if any(p.exists() for p in paths):
            continue
        written: list[Path] = []
        try:
            for path, (_, data) in zip(paths, items, strict=True):
                if callable(data):
                    data(path, list(written))
                    written.append(path)
                    continue
                with path.open("xb") as f:
                    written.append(path)
                    if isinstance(data, Path):
                        with data.open("rb") as src:
                            shutil.copyfileobj(src, f, 1024 * 1024)
                    else:
                        f.write(data)
        except FileExistsError:  # created meanwhile by someone else: try the next N
            for w in written:
                w.unlink(missing_ok=True)
            continue
        except BaseException:
            for w in written:
                w.unlink(missing_ok=True)
            raise
        return written
    raise BabelithError(ErrorCode.INVALID_INPUT, f"exports demais com o nome {stem} em {directory}")


@dataclass
class ExportResult:
    paths: list[Path]
    manifest: Path | None = None
    dropped: list[str] = field(default_factory=list[str])
    warnings: list[str] = field(default_factory=list[str])


def export_job(session: Session, ws: Workspace, job_id: str, fmt: str = "all") -> list[Path]:
    return export_job_result(session, ws, job_id, fmt).paths


def _subtitle_items(
    session: Session, ws: Workspace, job: Job, fmt: str
) -> tuple[list[tuple[str, bytes | Path | Producer]], dict[str, str], Task]:
    subs = next((t for t in job_tasks(session, job.id) if t.stage == "build_subtitles"), None)
    if subs is None or subs.state != "succeeded":
        raise JobConflict("legendas ainda não concluídas: rode o worker e tente de novo")
    report_path = task_output(session, ws, subs, "subtitles_report")
    roles = [r for f in (("srt", "vtt") if fmt == "all" else (fmt,)) for r in _ROLES[f]]
    try:
        if report_path is None:
            raise OSError("relatório ausente")
        report = json.loads(report_path.read_text("utf-8"))
        locales = {"source": str(report["source_locale"]), "target": str(report["target_locale"])}
        items: list[tuple[str, bytes | Path | Producer]] = []
        for role, side, ext in roles:
            path = task_output(session, ws, subs, role)
            if path is None:
                raise OSError(f"saída {role} ausente")
            items.append((f".{_tag(locales, side)}.{ext}", path.read_bytes()))
    except (OSError, ValueError, KeyError) as e:
        msg = f"legendas ilegíveis: {type(e).__name__}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    return items, locales, subs


def _tag(locales: dict[str, str], side: str) -> str:
    tag = locales[side]
    if side == "source" and locales["source"] == locales["target"]:
        tag = f"{tag}.source"
    return tag


def _export_dir(session: Session, ws: Workspace, job: Job, target: str) -> tuple[Path, str]:
    media = session.get(MediaAsset, job.media_id)
    assert media is not None
    course = session.get(Course, media.course_id) if media.course_id else None
    stem = slugify(Path(media.canonical_path).stem, media.id)
    directory = safe_join(
        ws.exports_dir,
        slugify(course.title, course.id) if course is not None else "sem-curso",
        stem, slugify(target, "und"), f"r{job.revision}",
    )  # fmt: skip
    return directory, stem


def existing_export_files(session: Session, ws: Workspace, job_id: str) -> tuple[Path, list[Path]]:
    """Return files already exported for this job, including exports from earlier sessions."""
    job = get_job(session, job_id)
    directory, _ = _export_dir(session, ws, job, job.target_locale)
    if not directory.is_dir():
        return directory, []
    return directory, sorted(p for p in directory.iterdir() if p.is_file() and not p.is_symlink())


def export_job_result(
    session: Session, ws: Workspace, job_id: str, fmt: str = "all"
) -> ExportResult:
    """Copy the job's outputs into ``exports/<curso>/<mídia>/<locale de destino>/r<rev>/``:
    subtitle sidecars and, for an M5 dubbing job, the verified MKV (mode ``full``) or the dub
    FLAC (mode ``audio``) plus a manifest (ADR 0007 §6)."""
    if fmt not in SUPPORTED_FORMATS:
        raise BabelithError(
            ErrorCode.INVALID_INPUT, f"formato não suportado: {fmt} (use srt, vtt ou all)"
        )
    job = get_job(session, job_id)
    items, locales, subs = _subtitle_items(session, ws, job, fmt)
    mix = next((t for t in job_tasks(session, job.id) if t.stage == "mix"), None)
    if is_dub_mode(job.mode) and mix is not None:
        return _export_dub(session, ws, job, mix, subs, items, locales)
    warnings: list[str] = []
    preview = dub_preview_path(session, ws, job)
    if preview is not None:
        items.append((f".{locales['target']}.dub-preview.wav", preview))
    elif is_dub_mode(job.mode):
        warnings.append("a prévia da dublagem ainda não foi gerada; exportei só as legendas")
    directory, stem = _export_dir(session, ws, job, locales["target"])
    return ExportResult(write_group(directory, stem, items), warnings=warnings)


def _source_unchanged(media: MediaAsset) -> bool:
    src = Path(media.canonical_path)
    try:
        return src.is_file() and sha256_file(src) == media.sha256
    except OSError:
        return False


def _source_changed() -> BabelithError:
    return BabelithError(ErrorCode.INVALID_INPUT,
                         "a mídia de origem mudou desde a importação: reimporte-a")  # fmt: skip


def _export_dub(
    session: Session, ws: Workspace, job: Job, mix: Task, subs: Task,
    items: list[tuple[str, bytes | Path | Producer]], locales: dict[str, str],
) -> ExportResult:  # fmt: skip
    from babelith.config.dub_params import export_params
    from babelith.domain.iso639 import iso639_2
    from babelith.dub.utterances import UtterancesDoc
    from babelith.export.manifest import build_manifest
    from babelith.export.mux import (
        MuxResult,
        MuxVerificationError,
        SubtitleTrack,
        mux,
        plan_mux,
    )
    from babelith.export.verify import raw_streams, stream_duration_ms
    from babelith.media.ffprobe import FFmpegError, probe

    if mix.state != "succeeded":
        raise JobConflict("a faixa dublada ainda não foi gerada: rode o worker e tente de novo")
    blockers = [i for i in list_issues(session, job.id) if i.severity == "blocker"]
    if blockers:
        codes = ", ".join(sorted({i.code for i in blockers}))
        msg = (f"o job tem bloqueios abertos: {len(blockers)} ({codes}); revise com "
               f"`babelith jobs issues {job.id}` e aceite as exceções com `babelith jobs "
               "accept`")  # fmt: skip
        raise BabelithError(ErrorCode.INVALID_INPUT, msg, {"exit": 4})
    media = session.get(MediaAsset, job.media_id)
    assert media is not None
    if not _source_unchanged(media):
        raise _source_changed()
    track = task_output(session, ws, mix, "dub_track")
    plan_task = next(t for t in job_tasks(session, job.id) if t.stage == "plan_utterances")
    utt_path = task_output(session, ws, plan_task, "utterances")
    if track is None or not track.is_file() or utt_path is None:
        raise BabelithError(ErrorCode.INVALID_OUTPUT, "faixa dublada ausente: rode `jobs retry`")
    offset = UtterancesDoc.model_validate_json(utt_path.read_text("utf-8")).timeline_offset_ms
    snap: dict[str, Any] = json.loads(job.profile_snapshot_json)
    codec = export_params(snap.get("profile", {}).get("params", {})).audio_codec
    src = Path(media.canonical_path)
    try:
        p = probe(src)
    except FFmpegError as e:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"ffprobe falhou na origem: {e}") from e
    target = locales["target"]
    warnings: list[str] = []
    checks: dict[str, Any] = {"video_copy": None, "duration_ms_delta": None,
                              "source_unchanged": None}  # fmt: skip
    streams: list[dict[str, Any]] = []
    dropped: list[str] = []
    head: list[tuple[str, bytes | Path | Producer]] = []
    if job.mode == "full":
        srt = {side: task_output(session, ws, subs, f"subs_{side}_srt")
               for side in ("source", "target")}  # fmt: skip
        tracks = [SubtitleTrack(path, iso639_2(locales[side]), title)
                  for side, title in (("source", "Original"), ("target", "PT-BR"))
                  if (path := srt[side]) is not None]  # fmt: skip
        plan = plan_mux(p, src, media.audio_stream_index, track, tracks, codec, offset,
                        locales["source"])  # fmt: skip
        dropped = plan.dropped
        if dropped:
            warnings.append(f"streams descartados do MKV: {', '.join(dropped)}")
        if not plan.video:
            warnings.append("a mídia não tem vídeo: o MKV tem só áudio e legendas")
        done: list[MuxResult] = []

        def produce_mkv(path: Path, _written: list[Path]) -> None:
            try:
                done.append(mux(plan, path))
            except (FFmpegError, MuxVerificationError) as e:
                raise BabelithError(ErrorCode.INVALID_OUTPUT, f"o MKV falhou: {e}") from e

        head.append((f".{target}.mkv", produce_mkv))
    else:
        head.append((f".{target}.dub.flac", track))
        done = []

    def produce_manifest(path: Path, written: list[Path]) -> None:
        if not _source_unchanged(media):
            raise _source_changed()
        if done:
            res = done[0]
            streams.extend(res.streams)
            checks["video_copy"] = (res.video_hash is not None) or None
            checks["duration_ms_delta"] = res.dub_duration_ms - res.original_duration_ms
        else:
            import soundfile as sf  # pyright: ignore[reportMissingTypeStubs]

            info = sf.info(str(track))
            idx = media.audio_stream_index
            raw = next((s for s in raw_streams(p.raw) if s.get("index") == idx), None) or {}
            orig = stream_duration_ms(raw) or p.duration_ms
            dub_ms = round(int(info.frames) * 1000 / int(info.samplerate))
            checks["duration_ms_delta"] = dub_ms - orig
        checks["source_unchanged"] = True
        accepted = [{"id": i.id, "code": i.code, "unit_key": i.unit_key, "reason": i.resolution}
                    for i in list_issues(session, job.id, "accepted")]  # fmt: skip
        snap_engines = cast(dict[str, dict[str, Any]], snap.get("engines") or {})
        engines = {k: str(v.get("engine_id")) for k, v in snap_engines.items()}
        data = build_manifest(
            job_id=job.id, revision=job.revision, mode=job.mode, profile=job.profile_name,
            engines=engines, source_name=src.name, source_sha256=media.sha256, files=written,
            streams=streams, dropped=dropped, accepted_issues=accepted, checks=checks,
        )  # fmt: skip
        with path.open("x", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    directory, stem = _export_dir(session, ws, job, target)
    manifest_item: tuple[str, Producer] = (f".{target}.manifest.json", produce_manifest)
    paths = write_group(directory, stem, [*head, *items, manifest_item])
    return ExportResult(paths, manifest=paths[-1], dropped=dropped, warnings=warnings)


def dub_preview_path(session: Session, ws: Workspace, job: Job) -> Path | None:
    """The dub preview WAV of a dubbing job once ``build_dub_preview`` succeeded (else None)."""
    if not is_dub_mode(job.mode):
        return None
    prev = next((t for t in job_tasks(session, job.id) if t.stage == "build_dub_preview"), None)
    if prev is None or prev.state != "succeeded":
        return None
    path = task_output(session, ws, prev, "dub_preview")
    return path if path is not None and path.is_file() else None


def dub_track_path(session: Session, ws: Workspace, job: Job) -> Path | None:
    """The dub track (FLAC) of a dubbing job once ``mix`` succeeded (else None)."""
    if not is_dub_mode(job.mode):
        return None
    mix = next((t for t in job_tasks(session, job.id) if t.stage == "mix"), None)
    if mix is None or mix.state != "succeeded":
        return None
    path = task_output(session, ws, mix, "dub_track")
    return path if path is not None and path.is_file() else None


def missing_units(session: Session, job_id: str) -> int:
    """Open TRANSLATION_MISSING issues of the job (units left out of the target subtitles)."""
    return sum(1 for i in list_issues(session, job_id) if i.code == "TRANSLATION_MISSING")
