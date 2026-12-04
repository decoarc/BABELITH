import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import api_seed as seed
from fastapi.testclient import TestClient
from sqlalchemy import event

from babelith.api.state import ApiState
from babelith.infrastructure.db.engine import make_engine


def _media(state: ApiState, n: int = 1) -> tuple[str, list[str]]:
    with state.write() as s:
        c = seed.course(s)
        ids = [seed.media(s, c.id, f"D:/cursos/pintura/{i:02d} aula 明.mp4").id for i in range(n)]
        return c.id, ids


def _body(**kw: object) -> dict[str, object]:
    return {"source_locale": "en", "mode": "subtitles", "profile": "fake", **kw}


def test_create_job_for_media(client: TestClient, api_state: ApiState) -> None:
    _, (mid,) = _media(api_state)
    r = client.post("/api/v1/jobs", json=_body(media_id=mid))
    assert r.status_code == 201
    (item,) = r.json()["items"]
    assert (item["media_id"], item["status"]) == (mid, "created")
    job = client.get(f"/api/v1/jobs/{item['job_id']}").json()
    assert job["state"] == "queued" and job["progress"]["total"]


def test_create_job_for_course_returns_one_item_per_lesson(
    client: TestClient, api_state: ApiState
) -> None:
    cid, mids = _media(api_state, 3)
    items = client.post("/api/v1/jobs", json=_body(course_id=cid)).json()["items"]
    assert [i["media_id"] for i in items] == mids
    assert {i["status"] for i in items} == {"created"}
    again = client.post("/api/v1/jobs", json=_body(course_id=cid)).json()["items"]
    assert {i["status"] for i in again} == {"existing"}


def test_media_and_course_are_exclusive(client: TestClient, api_state: ApiState) -> None:
    cid, (mid,) = _media(api_state)
    assert client.post("/api/v1/jobs", json=_body(media_id=mid, course_id=cid)).status_code == 400
    assert client.post("/api/v1/jobs", json=_body()).status_code == 400


def test_idempotency_key_returns_existing_job(client: TestClient, api_state: ApiState) -> None:
    _, (mid,) = _media(api_state)
    h = {"Idempotency-Key": "k-1"}
    a = client.post("/api/v1/jobs", json=_body(media_id=mid), headers=h).json()["items"][0]
    b = client.post("/api/v1/jobs", json=_body(media_id=mid), headers=h).json()["items"][0]
    assert (a["job_id"], b["status"]) == (b["job_id"], "existing")
    other = client.post("/api/v1/jobs", json=_body(media_id=mid, mode="subtitles",
                        source_locale="zh-CN"), headers=h)  # fmt: skip
    assert other.status_code == 409


def test_idempotency_key_with_course_is_rejected(client: TestClient, api_state: ApiState) -> None:
    cid, _ = _media(api_state)
    r = client.post("/api/v1/jobs", json=_body(course_id=cid), headers={"Idempotency-Key": "x"})
    assert r.status_code == 400


def test_unknown_profile_is_400(client: TestClient, api_state: ApiState) -> None:
    _, (mid,) = _media(api_state)
    r = client.post("/api/v1/jobs", json=_body(media_id=mid, profile="nada"))
    assert (r.status_code, r.json()["code"]) == (400, "INVALID_INPUT")


def _job(state: ApiState, job_state: str = "queued") -> str:
    with state.write() as s:
        m = seed.media(s)
        j = seed.job(s, m.id, job_state)
        seed.task(s, j.id, "extract_audio", "ready")
        return j.id


def test_pause_then_resume(client: TestClient, api_state: ApiState) -> None:
    jid = _job(api_state)
    r = client.post(f"/api/v1/jobs/{jid}/pause")
    assert r.status_code == 200 and r.json()["state"] in ("paused", "pausing")
    assert client.post(f"/api/v1/jobs/{jid}/resume").json()["state"] == "queued"


def test_resume_completed_job_is_409(client: TestClient, api_state: ApiState) -> None:
    jid = _job(api_state, "completed")
    r = client.post(f"/api/v1/jobs/{jid}/resume")
    assert (r.status_code, r.json()["code"]) == (409, "CONFLICT")


def test_cancel_and_retry_rules(client: TestClient, api_state: ApiState) -> None:
    jid = _job(api_state)
    assert client.post(f"/api/v1/jobs/{jid}/cancel").json()["state"] == "cancelled"
    assert client.post(f"/api/v1/jobs/{jid}/retry").status_code == 409


def test_actions_on_unknown_job_are_404(client: TestClient) -> None:
    for action in ("pause", "resume", "cancel", "retry"):
        assert client.post(f"/api/v1/jobs/job_nada/{action}").status_code == 404


def test_priority(client: TestClient, api_state: ApiState) -> None:
    jid = _job(api_state)
    r = client.post(f"/api/v1/jobs/{jid}/priority", json={"priority": 10})
    assert r.json()["priority"] == 10
    assert client.post(f"/api/v1/jobs/{jid}/priority", json={"priority": 101}).status_code == 422


def test_issues_list_and_accept(client: TestClient, api_state: ApiState) -> None:
    jid = _job(api_state, "needs_review")
    with api_state.write() as s:
        iid = seed.issue(s, jid, "blocker").id
        seed.issue(s, jid, "warning", status="accepted")
    page = client.get(f"/api/v1/jobs/{jid}/issues").json()
    assert [i["id"] for i in page["items"]] == [iid]
    assert page["items"][0]["severity"] == "blocker"
    assert len(client.get(f"/api/v1/jobs/{jid}/issues?status=all").json()["items"]) == 2
    blank = client.post(f"/api/v1/jobs/{jid}/issues/{iid}/accept", json={"reason": " "})
    assert blank.status_code == 422
    r = client.post(f"/api/v1/jobs/{jid}/issues/{iid}/accept", json={"reason": "ok, revisado"})
    assert r.status_code == 200 and r.json()["status"] == "accepted"
    assert client.post(f"/api/v1/jobs/{jid}/issues/iss_x/accept",
                       json={"reason": "x"}).status_code == 404  # fmt: skip


def test_issues_paginate(client: TestClient, api_state: ApiState) -> None:
    jid = _job(api_state, "needs_review")
    with api_state.write() as s:
        for _ in range(3):
            seed.issue(s, jid)
    p1 = client.get(f"/api/v1/jobs/{jid}/issues?limit=2").json()
    p2 = client.get(f"/api/v1/jobs/{jid}/issues?limit=2&cursor={p1['next_cursor']}").json()
    assert len(p1["items"]) == 2 and len(p2["items"]) == 1 and p2["next_cursor"] is None


@contextmanager
def _db_write_locked(state: ApiState) -> Iterator[None]:
    """Another connection holds the SQLite write lock; the API engine waits only 50 ms."""
    fast = make_engine(state.ctx.ws.db_path)

    @event.listens_for(fast, "connect")
    def _short_busy(dbapi_conn: Any, _rec: Any) -> None:  # pyright: ignore[reportUnusedFunction]
        dbapi_conn.execute("PRAGMA busy_timeout=50")

    original = state.ctx.db
    state.ctx.db = fast
    state.write_tries, state.write_sleep_s = 2, 0.01
    holder = sqlite3.connect(state.ctx.ws.db_path, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    try:
        yield
    finally:
        holder.execute("ROLLBACK")
        holder.close()
        state.ctx.db = original
        fast.dispose()


def test_mutation_returns_503_when_db_stays_locked(client: TestClient, api_state: ApiState) -> None:
    jid = _job(api_state)
    with _db_write_locked(api_state):
        r = client.post(f"/api/v1/jobs/{jid}/pause")
    assert (r.status_code, r.json()["code"]) == (503, "DB_BUSY")
    assert client.post(f"/api/v1/jobs/{jid}/pause").status_code == 200
