from collections.abc import Iterator

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from babelith.api.app import create_app
from babelith.api.security import SessionSecurity
from babelith.api.state import ApiState

BASE = "http://127.0.0.1:8765"


def probe_router() -> APIRouter:
    r = APIRouter()

    @r.get("/probe")
    def get_probe() -> dict[str, bool]:  # pyright: ignore[reportUnusedFunction]
        return {"ok": True}

    @r.post("/probe")
    def post_probe() -> dict[str, bool]:  # pyright: ignore[reportUnusedFunction]
        return {"ok": True}

    return r


@pytest.fixture
def probe_client(api_state: ApiState) -> Iterator[TestClient]:
    app = create_app(api_state, extra_api_routers=[probe_router()])
    with TestClient(app, base_url=BASE) as c:
        yield c


def _login(c: TestClient, key: str) -> None:
    code = c.post("/auth/code", headers={"X-Babelith-Launch-Key": key}).json()["code"]
    r = c.get(f"/auth/bootstrap?code={code}", follow_redirects=False)
    assert r.status_code == 303


def test_bootstrap_sets_strict_httponly_cookie(
    probe_client: TestClient, api_state: ApiState
) -> None:
    key = api_state.security.launch_key
    code = probe_client.post("/auth/code", headers={"X-Babelith-Launch-Key": key}).json()["code"]
    r = probe_client.get(f"/auth/bootstrap?code={code}", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/"
    c = r.headers["set-cookie"].lower()
    assert "babelith_session=" in c and "httponly" in c and "samesite=strict" in c
    assert "path=/" in c


def test_code_is_single_use(probe_client: TestClient, api_state: ApiState) -> None:
    key = api_state.security.launch_key
    code = probe_client.post("/auth/code", headers={"X-Babelith-Launch-Key": key}).json()["code"]
    first = probe_client.get(f"/auth/bootstrap?code={code}", follow_redirects=False)
    assert first.status_code == 303
    again = probe_client.get(f"/auth/bootstrap?code={code}", follow_redirects=False)
    assert again.status_code == 403
    assert "atalho" in again.text


def test_code_expires_after_60s() -> None:
    now = [1000.0]
    sec = SessionSecurity("k", clock=lambda: now[0])
    code = sec.issue_code()
    now[0] += 61
    assert sec.redeem(code) is False


def test_code_is_valid_within_60s() -> None:
    now = [1000.0]
    sec = SessionSecurity("k", clock=lambda: now[0])
    code = sec.issue_code()
    now[0] += 59
    assert sec.redeem(code) is True


def test_wrong_launch_key_gets_no_code(probe_client: TestClient) -> None:
    r = probe_client.post("/auth/code", headers={"X-Babelith-Launch-Key": "errada"})
    assert r.status_code == 403
    assert probe_client.post("/auth/code").status_code == 403


def test_api_requires_cookie(probe_client: TestClient) -> None:
    r = probe_client.get("/api/v1/probe")
    assert r.status_code == 401
    assert r.json()["code"] == "NO_SESSION"


def test_cookie_grants_access(probe_client: TestClient, api_state: ApiState) -> None:
    _login(probe_client, api_state.security.launch_key)
    assert probe_client.get("/api/v1/probe").json() == {"ok": True}


def test_cookie_from_another_server_run_is_rejected(probe_client: TestClient) -> None:
    other = SessionSecurity("outra")
    probe_client.cookies.set("babelith_session", other.session_token)
    assert probe_client.get("/api/v1/probe").json()["code"] == "NO_SESSION"


def test_mutation_requires_origin_and_header(probe_client: TestClient, api_state: ApiState) -> None:
    _login(probe_client, api_state.security.launch_key)
    good = {"Origin": BASE, "X-Babelith": "1"}
    assert probe_client.post("/api/v1/probe", headers=good).status_code == 200
    r = probe_client.post("/api/v1/probe", headers={**good, "Origin": "http://evil.example"})
    assert (r.status_code, r.json()["code"]) == (403, "BAD_ORIGIN")
    r = probe_client.post("/api/v1/probe", headers={"X-Babelith": "1"})
    assert r.json()["code"] == "BAD_ORIGIN"
    r = probe_client.post("/api/v1/probe", headers={"Origin": BASE})
    assert (r.status_code, r.json()["code"]) == (403, "MISSING_HEADER")


def test_localhost_origin_is_accepted(probe_client: TestClient, api_state: ApiState) -> None:
    _login(probe_client, api_state.security.launch_key)
    h = {"Origin": "http://localhost:8765", "X-Babelith": "1", "Host": "localhost:8765"}
    assert probe_client.post("/api/v1/probe", headers=h).status_code == 200


def test_no_cors_headers_ever(probe_client: TestClient) -> None:
    r = probe_client.options(
        "/api/v1/probe",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}
