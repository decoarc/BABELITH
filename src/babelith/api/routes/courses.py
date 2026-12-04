"""Library: courses and media (ADR 0009 §7). Absolute paths never leave the server."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import PurePath
from typing import Any, cast

from fastapi import APIRouter, Request
from sqlalchemy import func, select, tuple_

from babelith.api.deps import api_state, require
from babelith.api.pagination import LimitQuery, Page, decode_cursor, encode_cursor
from babelith.api.schemas import CourseItem, CourseOut, MediaOut, StreamOut
from babelith.application.courses import course_status, relative_path
from babelith.infrastructure.db.models import Course, Job, MediaAsset

router = APIRouter(tags=["library"])


def _next(rows: list[Course] | list[MediaAsset], limit: int) -> str | None:
    """Cursor after the last row of a page keyed by ``(created_at, id)``."""
    if len(rows) <= limit:
        return None
    last = rows[limit - 1]
    return encode_cursor((last.created_at, last.id))


@router.get("/courses")
def list_courses(request: Request, limit: int = LimitQuery,
                 cursor: str | None = None) -> Page[CourseItem]:  # fmt: skip
    st = api_state(request)
    with st.read() as s:
        q = select(Course).order_by(Course.created_at, Course.id)
        if cursor is not None:
            created, cid = decode_cursor(cursor)
            q = q.where(tuple_(Course.created_at, Course.id) > (created, cid))
        rows = list(s.scalars(q.limit(limit + 1)))
        items: list[CourseItem] = []
        for c in rows[:limit]:
            n_media, dur = s.execute(
                select(func.count(), func.coalesce(func.sum(MediaAsset.duration_ms), 0))
                .where(MediaAsset.course_id == c.id)).one()  # fmt: skip
            n_jobs = s.scalar(select(func.count()).select_from(Job).join(
                MediaAsset, MediaAsset.id == Job.media_id).where(
                MediaAsset.course_id == c.id)) or 0  # fmt: skip
            items.append(CourseItem(id=c.id, title=c.title, media=int(n_media), jobs=int(n_jobs),
                                    duration_ms=int(dur)))  # fmt: skip
        nxt = _next(rows, limit)
    return Page[CourseItem](items=items, next_cursor=nxt)


@router.get("/courses/{course_id}")
def get_course(request: Request, course_id: str) -> CourseOut:
    st = api_state(request)
    with st.read() as s:
        require(s, Course, course_id, "curso")
        report = course_status(s, st.ctx.ws, course_id)
    return CourseOut.model_validate(asdict(report))


def _streams(probe_json: str) -> list[StreamOut]:
    try:
        data: Any = json.loads(probe_json)
    except ValueError:
        return []
    doc = cast(dict[str, Any], data) if isinstance(data, dict) else {}
    streams: Any = doc.get("streams")
    raw = cast(list[Any], streams) if isinstance(streams, list) else []
    out: list[StreamOut] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        st = cast(dict[str, Any], item)
        tags = cast(dict[str, Any], st.get("tags") if isinstance(st.get("tags"), dict) else {})
        out.append(StreamOut(index=int(st.get("index", 0)), codec_type=st.get("codec_type"),
                             codec_name=st.get("codec_name"), channels=st.get("channels"),
                             language=tags.get("language")))  # fmt: skip
    return out


def media_out(m: MediaAsset, course: Course | None) -> MediaOut:
    name = PurePath(m.canonical_path).name
    rel = relative_path(course, m) if course is not None else name
    return MediaOut(id=m.id, course_id=m.course_id, name=name, rel_path=rel,
                    duration_ms=m.duration_ms, size=m.size, created_at=m.created_at,
                    streams=_streams(m.probe_json))  # fmt: skip


@router.get("/media")
def list_media(request: Request, course: str | None = None, limit: int = LimitQuery,
               cursor: str | None = None) -> Page[MediaOut]:  # fmt: skip
    st = api_state(request)
    with st.read() as s:
        q = select(MediaAsset).order_by(MediaAsset.created_at, MediaAsset.id)
        if course is not None:
            q = q.where(MediaAsset.course_id == course)
        if cursor is not None:
            created, mid = decode_cursor(cursor)
            q = q.where(tuple_(MediaAsset.created_at, MediaAsset.id) > (created, mid))
        rows = list(s.scalars(q.limit(limit + 1)))
        courses = {c.id: c for c in s.scalars(select(Course).where(
            Course.id.in_({m.course_id for m in rows if m.course_id})))}  # fmt: skip
        items = [media_out(m, courses.get(m.course_id or "")) for m in rows[:limit]]
        nxt = _next(rows, limit)
    return Page[MediaOut](items=items, next_cursor=nxt)


@router.get("/media/{media_id}")
def get_media(request: Request, media_id: str) -> MediaOut:
    st = api_state(request)
    with st.read() as s:
        m = require(s, MediaAsset, media_id, "mídia")
        course = s.get(Course, m.course_id) if m.course_id else None
        return media_out(m, course)
