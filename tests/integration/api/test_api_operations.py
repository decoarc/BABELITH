"""Import and export as server operations, with real FFmpeg and the fake profile."""

import shutil
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from babelith.api.app import create_app
from babelith.api.state import ApiState, build_state
from babelith.application.context import open_context
from babelith.application.worker import Worker

pytestmark = pytest.mark.ffmpeg
BASE = "http://127.0.0.1:8765"


@pytest.fixture
def state(tmp_path: Path) -> Iterator[ApiState]:
    ctx = open_context(tmp_path / "ws 明")
    ctx.settings.execution.min_free_disk_mb = 0
    st = build_state(ctx, port=8765)
    yield st
    st.close()


@pytest.fixture
def client(state: ApiState) -> Iterator[TestClient]:
    with TestClient(create_app(state), base_url=BASE) as c:
        key = state.security.launch_key
        code = c.post("/auth/code", headers={"X-Babelith-Launch-Key": key}).json()["code"]
        c.get(f"/auth/bootstrap?code={code}", follow_redirects=False)
        c.headers.update({"Origin": BASE, "X-Babelith": "1"})
        yield c


def _wait_op(c: TestClient, op_id: str, timeout_s: float = 120) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while True:
        op = c.get(f"/api/v1/operations/{op_id}").json()
        if op["state"] != "running":
            return op
        assert time.monotonic() < deadline, op
        time.sleep(0.1)


def _import(c: TestClient, idx: int) -> dict[str, Any]:
    r = c.post("/api/v1/imports/commit", json={"root_index": idx, "rel": "curso ação"})
    return _wait_op(c, r.json()["operation_id"])


def _course(tmp_path: Path, video: Path) -> Path:
    root = tmp_path / "aulas 明 🎨"
    (root / "curso ação").mkdir(parents=True)
    shutil.copy(video, root / "curso ação" / "01 aula.mp4")
    shutil.copy(video, root / "curso ação" / "02 aula.mp4")
    return root


def test_import_operation(client: TestClient, tmp_path: Path, video_with_audio: Path) -> None:
    root = _course(tmp_path, video_with_audio)
    idx = client.post("/api/v1/import-roots", json={"path": str(root)}).json()[0]["index"]
    r = client.post("/api/v1/imports/commit", json={"root_index": idx, "rel": "curso ação"})
    assert r.status_code == 202
    op = _wait_op(client, r.json()["operation_id"])
    assert (op["kind"], op["state"], op["done"], op["total"]) == ("import", "succeeded", 2, 2)
    res = op["result"]
    assert [i["rel_path"] for i in res["items"]] == ["curso ação/01 aula.mp4",
                                                     "curso ação/02 aula.mp4"]  # fmt: skip
    assert {i["status"] for i in res["items"]} == {"imported"}
    course = client.get(f"/api/v1/courses/{res['course_id']}").json()
    assert course["title"] == "curso ação" and len(course["rows"]) == 2
    again = _import(client, idx)
    assert {i["status"] for i in again["result"]["items"]} == {"existing"}


def test_single_video_from_desktop_picker_can_become_a_job(
    client: TestClient, tmp_path: Path, video_with_audio: Path
) -> None:
    folder = tmp_path / "vídeos 明"
    folder.mkdir()
    chosen = folder / "aula 明.mkv"
    shutil.copy(video_with_audio, chosen)
    roots = client.post("/api/v1/import-roots", json={"path": str(folder)}).json()
    operation = client.post(
        "/api/v1/imports/commit",
        json={"root_index": roots[0]["index"], "rel": chosen.name, "recursive": False},
    )
    result = _wait_op(client, operation.json()["operation_id"])["result"]
    assert result["course_id"] is None
    assert len(result["items"]) == 1
    media_id = result["items"][0]["media_id"]
    assert media_id and result["items"][0]["rel_path"] == chosen.name
    created = client.post(
        "/api/v1/jobs",
        json={"media_id": media_id, "source_locale": "en", "mode": "subtitles", "profile": "fake"},
    )
    assert created.status_code == 201
    assert created.json()["items"][0]["media_id"] == media_id


def test_export_operation(
    client: TestClient,
    state: ApiState,
    tmp_path: Path,
    video_with_audio: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _course(tmp_path, video_with_audio)
    idx = client.post("/api/v1/import-roots", json={"path": str(root)}).json()[0]["index"]
    op = _import(client, idx)
    body = {"course_id": op["result"]["course_id"], "source_locale": "en", "mode": "subtitles",
            "profile": "fake"}  # fmt: skip
    job_id = client.post("/api/v1/jobs", json=body).json()["items"][0]["job_id"]
    Worker(state.ctx, poll_s=0.05).run(until_idle=True)
    assert client.get(f"/api/v1/jobs/{job_id}").json()["state"] == "completed"
    assert client.get(f"/api/v1/jobs/{job_id}/exports").json()["files"] == []
    r = client.post(f"/api/v1/jobs/{job_id}/exports", json={"format": "all"})
    assert r.status_code == 202
    op = _wait_op(client, r.json()["operation_id"])
    assert op["state"] == "succeeded", op
    files = op["result"]["files"]
    assert files and all(not Path(f).is_absolute() for f in files)
    assert any(f.endswith(".srt") for f in files)
    assert all((state.ctx.ws.exports_dir / f).is_file() for f in files)
    saved = client.get(f"/api/v1/jobs/{job_id}/exports").json()
    assert set(files).issubset(saved["files"])
    assert Path(saved["directory"]).is_dir()
    opened: list[str] = []
    if sys.platform == "win32":
        monkeypatch.setattr("babelith.api.routes.jobs.os.startfile",
                            lambda p: opened.append(str(p)))  # fmt: skip
    else:
        monkeypatch.setattr("babelith.api.routes.jobs.subprocess.Popen",
                            lambda cmd: opened.append(cmd[-1]))  # fmt: skip
    assert client.post(f"/api/v1/jobs/{job_id}/exports/open").status_code == 204
    assert opened == [saved["directory"]]


def test_export_of_unknown_job_is_404(client: TestClient) -> None:
    assert client.post("/api/v1/jobs/job_x/exports", json={"format": "all"}).status_code == 404
    assert client.get("/api/v1/jobs/job_x/exports").status_code == 404
    assert client.post("/api/v1/jobs/job_x/exports/open").status_code == 404


def test_unknown_operation_is_404(client: TestClient) -> None:
    assert client.get("/api/v1/operations/op_x").status_code == 404


def test_second_operation_of_same_kind_is_409(state: ApiState) -> None:
    import threading

    from babelith.api.errors import ApiError

    gate = threading.Event()
    reg = state.operations
    first = reg.submit("import", lambda op: (gate.wait(5), {})[1])
    with pytest.raises(ApiError) as ei:
        reg.submit("import", lambda op: {})
    assert (ei.value.status, ei.value.code) == (409, "OPERATION_BUSY")
    gate.set()
    deadline = time.monotonic() + 5
    while reg.get(first.id) is not None and reg.get(first.id).state == "running":  # type: ignore[union-attr]
        assert time.monotonic() < deadline
        time.sleep(0.01)
