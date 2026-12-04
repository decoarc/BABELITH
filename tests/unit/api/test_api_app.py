from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from babelith.api.app import create_app
from babelith.api.errors import ApiError
from babelith.api.readdb import make_read_engine, write_retry
from babelith.api.state import ApiState
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.infrastructure.db.engine import upgrade

BASE = "http://127.0.0.1:8765"


def test_health_is_public_and_has_request_id(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.headers["X-Request-ID"]


def test_unknown_host_is_rejected(client: TestClient) -> None:
    r = client.get("/health", headers={"Host": "evil.example:8765"})
    assert r.status_code == 400
    assert r.json()["code"] == "BAD_HOST"


def test_localhost_host_is_accepted(client: TestClient) -> None:
    assert client.get("/health", headers={"Host": "localhost:8765"}).status_code == 200


def test_host_with_other_port_is_rejected(client: TestClient) -> None:
    assert client.get("/health", headers={"Host": "127.0.0.1:9999"}).status_code == 400


def test_docs_and_openapi_are_off(client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


@pytest.fixture
def boom_client(api_state: ApiState) -> Iterator[TestClient]:
    extra = APIRouter()

    @extra.get("/api/v1/_boom")
    def boom() -> None:  # pyright: ignore[reportUnusedFunction]
        raise BabelithError(ErrorCode.INVALID_INPUT, "entrada ruim")

    @extra.get("/api/v1/_dep")
    def dep() -> None:  # pyright: ignore[reportUnusedFunction]
        raise BabelithError(ErrorCode.MODEL_NOT_INSTALLED, "sem pesos")

    @extra.get("/api/v1/_crash")
    def crash() -> None:  # pyright: ignore[reportUnusedFunction]
        raise RuntimeError("segredo interno")

    with TestClient(create_app(api_state, extra_routers=[extra]), base_url=BASE,
                    raise_server_exceptions=False) as c:  # fmt: skip
        yield c


def test_babelith_error_maps_to_envelope(boom_client: TestClient) -> None:
    r = boom_client.get("/api/v1/_boom")
    assert r.status_code == 400
    body = r.json()
    assert set(body) == {"code", "message", "details", "request_id"}
    assert body["code"] == "INVALID_INPUT"
    assert body["request_id"] == r.headers["X-Request-ID"]


def test_missing_model_maps_to_503(boom_client: TestClient) -> None:
    assert boom_client.get("/api/v1/_dep").status_code == 503


def test_unexpected_error_is_500_without_internals(boom_client: TestClient) -> None:
    r = boom_client.get("/api/v1/_crash")
    assert r.status_code == 500
    assert r.json()["code"] == "INTERNAL"
    assert "segredo" not in r.text


def test_read_engine_refuses_writes(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite3"
    upgrade(db)
    eng = make_read_engine(db)
    with eng.connect() as conn, pytest.raises(OperationalError, match="readonly"):
        conn.execute(text("CREATE TABLE x (a INTEGER)"))
    eng.dispose()


def test_write_retry_gives_up_with_db_busy() -> None:
    calls = 0

    def locked() -> None:
        nonlocal calls
        calls += 1
        raise OperationalError("stmt", {}, Exception("database is locked"))

    with pytest.raises(ApiError) as ei:
        write_retry(locked, tries=3, sleep_s=0)
    assert (ei.value.status, ei.value.code, calls) == (503, "DB_BUSY", 3)


def test_write_retry_reraises_other_errors() -> None:
    def broken() -> None:
        raise OperationalError("stmt", {}, Exception("no such table"))

    with pytest.raises(OperationalError):
        write_retry(broken, tries=3, sleep_s=0)


def test_fastapi_telemetry_is_off(api_state: ApiState) -> None:
    app = create_app(api_state)
    assert app._native_telemetry.enabled() is False  # pyright: ignore[reportPrivateUsage]
