"""FastAPI application factory (ADR 0009): Host allowlist, request ids, error envelope, routes."""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from fastapi.responses import FileResponse, Response
from fastapi.telemetry import TelemetryConfig
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from babelith import __version__
from babelith.api.errors import install_error_handlers
from babelith.api.routes import auth
from babelith.api.security import require_mutation, require_session
from babelith.api.state import ApiState


class HostAndRequestId:
    """Pure ASGI middleware: refuse unknown ``Host`` (DNS rebinding) and tag every response."""

    def __init__(self, app: ASGIApp, port: int) -> None:
        self.app = app
        self.allowed = {f"127.0.0.1:{port}".encode(), f"localhost:{port}".encode()}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        rid = secrets.token_hex(8)
        scope.setdefault("state", {})["request_id"] = rid
        headers: list[tuple[bytes, bytes]] = scope.get("headers", [])
        host = next((v for k, v in headers if k == b"host"), b"").lower()
        if host not in self.allowed:
            body = (b'{"code":"BAD_HOST","message":"host n\\u00e3o permitido","details":{},'
                    b'"request_id":"' + rid.encode() + b'"}')  # fmt: skip
            await send({"type": "http.response.start", "status": 400,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"x-request-id", rid.encode())]})  # fmt: skip
            await send({"type": "http.response.body", "body": body})
            return

        async def send_with_id(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                hs = [h for h in message.get("headers", []) if h[0].lower() != b"x-request-id"]
                message["headers"] = [*hs, (b"x-request-id", rid.encode())]
            await send(message)

        await self.app(scope, receive, send_with_id)  # pyright: ignore[reportArgumentType]


# offline by design (spec §15): no spans, metrics, logs or OTLP exporters from FastAPI
_NO_TELEMETRY: TelemetryConfig = {"tracing": False, "metrics": False, "logs": False,
                                  "operation_spans": False, "auto_configure": False}  # fmt: skip


def api_routers() -> list[APIRouter]:
    """Routers mounted under ``/api/v1`` (session + mutation guard apply to all of them)."""
    from babelith.api.routes import catalog, courses, events, imports, jobs, system, worker

    return [system.router, worker.router, catalog.router, courses.router, jobs.router,
            imports.router, events.router]  # fmt: skip


def create_app(
    state: ApiState,
    *,
    extra_routers: Sequence[APIRouter] = (),
    extra_api_routers: Sequence[APIRouter] = (),
) -> FastAPI:
    app = FastAPI(title="BABELITH", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url=None, telemetry=_NO_TELEMETRY)  # fmt: skip
    app.state.api = state
    install_error_handlers(app)

    @app.get("/health")
    def health() -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return {"ok": True, "version": __version__}

    app.include_router(auth.router)
    api = APIRouter(prefix="/api/v1",
                    dependencies=[Depends(require_session), Depends(require_mutation)])  # fmt: skip
    for r in [*api_routers(), *extra_api_routers]:
        api.include_router(r)
    app.include_router(api)
    for r in extra_routers:
        app.include_router(r)

    dist = state.web_dist
    if dist is not None and (dist / "index.html").is_file():
        index = dist / "index.html"

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> Response:  # pyright: ignore[reportUnusedFunction]
            # only files directly under dist/ or dist/assets/; everything else is the SPA shell
            if path.startswith(("api/", "auth/")):
                raise StarletteHTTPException(404)
            parts = path.split("/")
            if path and ".." not in parts and len(parts) <= 2:
                candidate = dist.joinpath(*parts)
                if candidate.is_file() and candidate.resolve().is_relative_to(dist.resolve()):
                    return FileResponse(candidate)
            return FileResponse(index)

    app.add_middleware(HostAndRequestId, port=state.port)
    return app
