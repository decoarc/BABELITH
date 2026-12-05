"""API error envelope ``{code, message, details, request_id}`` (spec §10.2)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from babelith.domain.errors import BabelithError, ErrorCode

log = logging.getLogger(__name__)

EXIT_CONFLICT = 5

_STATUS_BY_CODE: dict[ErrorCode, int] = {
    ErrorCode.INVALID_INPUT: 400,
    ErrorCode.UNSUPPORTED_LANGUAGE: 400,
    ErrorCode.NO_AUDIO_STREAM: 400,
    ErrorCode.MODEL_NOT_INSTALLED: 503,
    ErrorCode.ENGINE_INCOMPATIBLE: 503,
}


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.details: dict[str, Any] = dict(details or {})


def request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", ""))


def envelope(
    request: Request, status: int, code: str, message: str, details: dict[str, Any] | None = None
) -> JSONResponse:
    rid = request_id(request)
    body = {"code": code, "message": message, "details": details or {}, "request_id": rid}
    return JSONResponse(body, status_code=status, headers={"X-Request-ID": rid})


def status_for(err: BabelithError) -> int:
    if err.details.get("exit") == EXIT_CONFLICT:
        return 409
    return _STATUS_BY_CODE.get(err.code, 500)


def _public_details(err: BabelithError) -> dict[str, Any]:
    return {k: v for k, v in err.details.items() if k != "exit"}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        return envelope(request, exc.status, exc.code, exc.message, exc.details)

    @app.exception_handler(BabelithError)
    async def _core_error(request: Request, exc: BabelithError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        status = status_for(exc)
        code = "CONFLICT" if status == 409 else str(exc.code)
        return envelope(request, status, code, exc.message, _public_details(exc))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        errors = [
            {"loc": [str(p) for p in e.get("loc", ())], "msg": str(e.get("msg", ""))}
            for e in exc.errors()
        ]
        return envelope(request, 422, "VALIDATION", "pedido inválido", {"errors": errors})

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        code = "NOT_FOUND" if exc.status_code == 404 else f"HTTP_{exc.status_code}"
        message = "não encontrado" if exc.status_code == 404 else str(exc.detail)
        return envelope(request, exc.status_code, code, message)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        log.error("erro inesperado na API", extra={"request_id": request_id(request),
                                                   "err": type(exc).__name__})  # fmt: skip
        return envelope(request, 500, "INTERNAL", "erro interno; veja os logs")
