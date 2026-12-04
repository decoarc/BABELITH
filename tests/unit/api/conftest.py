"""API test harness: an ApiState over a temporary workspace and a TestClient on 127.0.0.1."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from babelith.api.app import create_app
from babelith.api.state import ApiState, build_state
from babelith.application.context import open_context

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"


@pytest.fixture
def api_state(tmp_path: Path) -> Iterator[ApiState]:
    ctx = open_context(tmp_path / "ws 明 ação")
    state = build_state(ctx, port=PORT)
    yield state
    state.close()


@pytest.fixture
def anon_client(api_state: ApiState) -> Iterator[TestClient]:
    with TestClient(create_app(api_state), base_url=BASE) as c:
        yield c


@pytest.fixture
def client(anon_client: TestClient) -> TestClient:
    return anon_client
