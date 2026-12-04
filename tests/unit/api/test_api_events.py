import asyncio
import json

import api_seed as seed
from fastapi.testclient import TestClient

from babelith.api.routes.events import REPLAY_LIMIT, event_frames, event_stream
from babelith.api.state import ApiState


def _seed_events(state: ApiState, n: int, job_count: int = 1) -> list[str]:
    with state.write() as s:
        m = seed.media(s)
        jobs = [seed.job(s, m.id).id for _ in range(job_count)]
        for i in range(n):
            seed.event(s, jobs[i % job_count], payload={"i": i})
        return jobs


def _ids(frames: list[str]) -> list[int]:
    return [int(f.split("\n")[0].removeprefix("id: ")) for f in frames if f.startswith("id: ")]


def test_frames_after_cursor_in_order(api_state: ApiState) -> None:
    _seed_events(api_state, 5)
    frames, cursor = event_frames(api_state, after=2, job_id=None)
    assert _ids(frames) == [3, 4, 5] and cursor == 5
    data = json.loads(frames[0].split("data: ", 1)[1])
    assert data["type"] == "task_succeeded" and data["payload"] == {"i": 2}


def test_frames_filtered_by_job(api_state: ApiState) -> None:
    jobs = _seed_events(api_state, 6, job_count=2)
    frames, cursor = event_frames(api_state, after=0, job_id=jobs[1])
    assert _ids(frames) == [2, 4, 6] and cursor == 6


def test_reset_when_cursor_too_old(api_state: ApiState) -> None:
    _seed_events(api_state, REPLAY_LIMIT + 500)
    frames, cursor = event_frames(api_state, after=1, job_id=None)
    assert frames == ["event: reset\ndata: {}\n\n"]
    assert cursor == REPLAY_LIMIT + 500


def test_event_payload_has_no_lesson_text(api_state: ApiState) -> None:
    with api_state.write() as s:
        j = seed.job(s, seed.media(s).id)
        seed.event(s, j.id, "dub_edited", {"utterance": "u1", "text": "fala secreta da aula"})
    frames, _ = event_frames(api_state, after=0, job_id=None)
    assert "secreta" not in frames[0] and "<redacted:" in frames[0]


def test_stream_requires_cookie(anon_client: TestClient) -> None:
    assert anon_client.get("/api/v1/events").status_code == 401


def test_stream_starts_at_the_tail_and_reports_worker(api_state: ApiState) -> None:
    _seed_events(api_state, 3)
    calls = {"n": 0}

    async def disconnected() -> bool:
        calls["n"] += 1
        if calls["n"] == 2:  # new event after the first poll
            _seed_events(api_state, 1)
        return calls["n"] > 3

    async def collect() -> list[str]:
        return [f async for f in event_stream(api_state, None, None, disconnected, poll_s=0)]

    frames = asyncio.run(collect())
    assert frames[0].startswith("event: worker\n")
    assert _ids(frames) == [4]  # history before the connection is not replayed


def test_stream_resumes_from_last_event_id(api_state: ApiState) -> None:
    _seed_events(api_state, 4)
    calls = {"n": 0}

    async def disconnected() -> bool:
        calls["n"] += 1
        return calls["n"] > 1

    async def collect() -> list[str]:
        return [f async for f in event_stream(api_state, "2", None, disconnected, poll_s=0)]

    assert _ids(asyncio.run(collect())) == [3, 4]


def test_stream_sends_operation_snapshots(api_state: ApiState) -> None:
    import threading

    gate = threading.Event()
    api_state.operations.submit("export", lambda op: (gate.wait(5), {})[1])
    calls = {"n": 0}

    async def disconnected() -> bool:
        calls["n"] += 1
        return calls["n"] > 1

    async def collect() -> list[str]:
        return [f async for f in event_stream(api_state, None, None, disconnected, poll_s=0)]

    frames = asyncio.run(collect())
    gate.set()
    ops = [f for f in frames if f.startswith("event: operation\n")]
    assert ops and json.loads(ops[0].split("data: ", 1)[1])["kind"] == "export"
