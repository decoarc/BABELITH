from typing import Any

import api_seed as seed
from fastapi.testclient import TestClient

from babelith.api.state import ApiState
from babelith.application.jobs import StageProgress, stage_progress
from babelith.infrastructure.db.models import Task


def _job_with_tasks(state: ApiState, done: int, total: int) -> str:
    stages = [
        "extract_audio",
        "plan_chunks",
        "asr",
        "asr",
        "asr",
        "merge_transcript",
        "segment_sentences",
        "translate",
    ]
    with state.write() as s:
        c = seed.course(s)
        m = seed.media(s, c.id)
        j = seed.job(s, m.id)
        for i, st in enumerate(stages[:total]):
            seed.task(s, j.id, st, "succeeded" if i < done else "ready", unit=f"u{i}")
        return j.id


# ---------------------------------------------------------------- stage_progress
def test_stage_progress_groups_in_plan_order() -> None:
    def t(stage: str, state: str) -> Task:
        return Task(stage=stage, state=state)

    got = stage_progress([t("extract_audio", "succeeded"), t("asr", "succeeded"),
                          t("asr", "running"), t("asr", "failed"), t("fit", "ready")])  # fmt: skip
    assert got == [
        StageProgress("extract_audio", done=1, total=1, running=0, failed=0),
        StageProgress("asr", done=1, total=3, running=1, failed=1),
        StageProgress("fit", done=0, total=1, running=0, failed=0),
    ]


# ---------------------------------------------------------------- jobs
def test_job_progress_is_tasks_done_over_total(client: TestClient, api_state: ApiState) -> None:
    jid = _job_with_tasks(api_state, done=3, total=8)
    j = client.get(f"/api/v1/jobs/{jid}").json()
    assert j["progress"] == {"done": 3, "total": 8}
    assert [s["stage"] for s in j["stages"]][:2] == ["extract_audio", "plan_chunks"]
    assert j["media_name"] == "01 aula.mp4"
    assert "outputs" not in j


def test_job_without_tasks_has_indeterminate_progress(
    client: TestClient, api_state: ApiState
) -> None:
    jid = _job_with_tasks(api_state, done=0, total=0)
    assert client.get(f"/api/v1/jobs/{jid}").json()["progress"] == {"done": 0, "total": None}


def test_unknown_job_is_404(client: TestClient) -> None:
    r = client.get("/api/v1/jobs/job_nada")
    assert (r.status_code, r.json()["code"]) == (404, "NOT_FOUND")


def test_jobs_list_paginates_in_seq_order(client: TestClient, api_state: ApiState) -> None:
    ids = [_job_with_tasks(api_state, 1, 2) for _ in range(3)]
    p1 = client.get("/api/v1/jobs?limit=2").json()
    assert [j["id"] for j in p1["items"]] == ids[:2]
    assert p1["items"][0]["progress"] == {"done": 1, "total": 2}
    p2 = client.get(f"/api/v1/jobs?limit=2&cursor={p1['next_cursor']}").json()
    assert [j["id"] for j in p2["items"]] == ids[2:]
    assert p2["next_cursor"] is None


def test_jobs_list_can_show_newest_first(client: TestClient, api_state: ApiState) -> None:
    ids = [_job_with_tasks(api_state, 0, 0) for _ in range(3)]
    p1 = client.get("/api/v1/jobs?order=newest&limit=2").json()
    assert [j["id"] for j in p1["items"]] == ids[:0:-1]
    p2 = client.get(f"/api/v1/jobs?order=newest&limit=2&cursor={p1['next_cursor']}").json()
    assert [j["id"] for j in p2["items"]] == ids[:1]
    assert p2["next_cursor"] is None


def test_jobs_list_filters_by_state_and_course(client: TestClient, api_state: ApiState) -> None:
    with api_state.write() as s:
        c1, c2 = seed.course(s, root="D:/a"), seed.course(s, root="D:/b")
        m1, m2 = seed.media(s, c1.id, "D:/a/1.mp4"), seed.media(s, c2.id, "D:/b/1.mp4")
        j1 = seed.job(s, m1.id, "paused").id
        seed.job(s, m2.id, "queued")
        c1_id = c1.id
    assert [j["id"] for j in client.get("/api/v1/jobs?state=paused").json()["items"]] == [j1]
    assert [j["id"] for j in client.get(f"/api/v1/jobs?course={c1_id}").json()["items"]] == [j1]


def test_bad_cursor_is_400(client: TestClient) -> None:
    r = client.get("/api/v1/jobs?cursor=lixo!!")
    assert (r.status_code, r.json()["code"]) == (400, "BAD_CURSOR")


def test_limit_above_max_is_422(client: TestClient) -> None:
    assert client.get("/api/v1/jobs?limit=500").status_code == 422


# ---------------------------------------------------------------- courses and media
def test_courses_list_and_detail(client: TestClient, api_state: ApiState) -> None:
    with api_state.write() as s:
        c = seed.course(s)
        m = seed.media(s, c.id, "D:/cursos/pintura/sub 明/02 luz.mp4", duration_ms=1000)
        seed.job(s, m.id, "completed")
    lst = client.get("/api/v1/courses").json()
    assert lst["items"] == [{"id": c.id, "title": "curso pintura 明 🎨", "media": 1, "jobs": 1,
                             "duration_ms": 1000}]  # fmt: skip
    d = client.get(f"/api/v1/courses/{c.id}").json()
    assert d["title"] == "curso pintura 明 🎨"
    assert d["rows"][0]["path"] == "sub 明/02 luz.mp4"
    assert set(d["counts"]) >= {"ready", "review", "failed", "active"}
    assert client.get("/api/v1/courses/crs_nada").status_code == 404


def test_media_never_exposes_absolute_path(client: TestClient, api_state: ApiState) -> None:
    with api_state.write() as s:
        c = seed.course(s)
        m = seed.media(s, c.id, "D:/cursos/pintura/sub/03 cor.mp4")
    for body in (client.get(f"/api/v1/media/{m.id}").json(),
                 client.get(f"/api/v1/media?course={c.id}").json()["items"][0]):  # fmt: skip
        assert "D:/" not in str(body) and "canonical_path" not in body
        assert (body["name"], body["rel_path"]) == ("03 cor.mp4", "sub/03 cor.mp4")
    streams = client.get(f"/api/v1/media/{m.id}").json()["streams"]
    assert streams[1] == {"index": 1, "codec_type": "audio", "codec_name": "aac", "channels": 2,
                          "language": "eng"}  # fmt: skip


# ---------------------------------------------------------------- system and catalogs
def test_summary_counts(client: TestClient, api_state: ApiState) -> None:
    with api_state.write() as s:
        m = seed.media(s, duration_ms=7_200_000)
        j = seed.job(s, m.id, "needs_review")
        seed.job(s, m.id, "queued")
        seed.issue(s, j.id, "blocker")
        seed.issue(s, j.id, "warning")
        seed.issue(s, j.id, "warning", status="accepted")
    body: dict[str, Any] = client.get("/api/v1/system/summary").json()
    assert body["jobs_by_state"] == {"needs_review": 1, "queued": 1}
    assert (body["media_count"], body["media_hours"]) == (1, 2.0)
    assert body["open_issues"] == {"blocker": 1, "warning": 1}
    assert body["quota_bytes"] is None and body["workspace_bytes"] >= 0


def test_doctor_is_cached(client: TestClient) -> None:
    a = client.get("/api/v1/system/doctor").json()
    b = client.get("/api/v1/system/doctor").json()
    assert a["created_at"] == b["created_at"] and a["overall"] in ("PASS", "WARN", "FAIL")
    c = client.get("/api/v1/system/doctor?refresh=1").json()
    assert c["created_at"] != a["created_at"]


def test_profiles_list_marks_missing_engines(client: TestClient) -> None:
    profiles = {p["name"]: p for p in client.get("/api/v1/profiles").json()}
    assert profiles["fake"]["missing"] == []
    assert profiles["fake"]["modes"] == ["subtitles", "audio", "full"]
    balanced = profiles["balanced"]  # no weights in a fresh workspace
    assert balanced["missing"] and "subtitles" not in balanced["modes"]
    assert {"stage", "engine_id", "message"} <= set(balanced["missing"][0])


def test_voices_and_glossaries(client: TestClient) -> None:
    assert client.get("/api/v1/voices").json() == []
    assert "digital-painting-en-zh-ptbr" in client.get("/api/v1/glossaries").json()


def test_courses_and_media_paginate(client: TestClient, api_state: ApiState) -> None:
    with api_state.write() as s:
        c = seed.course(s)
        cid = c.id
        for i in range(3):
            seed.course(s, root=f"D:/x{i}")
            seed.media(s, c.id, f"D:/cursos/pintura/{i}.mp4")
    p1 = client.get("/api/v1/courses?limit=2").json()
    p2 = client.get(f"/api/v1/courses?limit=2&cursor={p1['next_cursor']}").json()
    assert len(p1["items"]) + len(p2["items"]) == 4 and p2["next_cursor"] is None
    m1 = client.get(f"/api/v1/media?course={cid}&limit=2").json()
    m2 = client.get(f"/api/v1/media?course={cid}&limit=2&cursor={m1['next_cursor']}").json()
    names = [m["name"] for m in m1["items"] + m2["items"]]
    assert sorted(names) == ["0.mp4", "1.mp4", "2.mp4"]
