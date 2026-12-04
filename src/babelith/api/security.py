"""Local session (ADR 0009 §6): one-time bootstrap code → HttpOnly SameSite=Strict cookie;
mutations also need a same-origin ``Origin`` and the ``X-Babelith: 1`` header."""

from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections.abc import Callable

from fastapi import Request

from babelith.api.errors import ApiError

COOKIE = "babelith_session"
CODE_TTL_S = 60.0
LAUNCH_KEY_HEADER = "X-Babelith-Launch-Key"
_MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class SessionSecurity:
    def __init__(self, launch_key: str, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.launch_key = launch_key
        self.session_token = secrets.token_urlsafe(32)
        self._clock = clock
        self._codes: dict[str, float] = {}
        self._lock = threading.Lock()

    def check_launch_key(self, value: str | None) -> bool:
        return value is not None and hmac.compare_digest(value, self.launch_key)

    def issue_code(self) -> str:
        code = secrets.token_urlsafe(24)
        with self._lock:
            now = self._clock()
            self._codes = {c: t for c, t in self._codes.items() if now - t <= CODE_TTL_S}
            self._codes[code] = now
        return code

    def redeem(self, code: str) -> bool:
        with self._lock:
            issued = self._codes.pop(code, None)
        return issued is not None and self._clock() - issued <= CODE_TTL_S

    def check_cookie(self, value: str | None) -> bool:
        return value is not None and hmac.compare_digest(value, self.session_token)


def allowed_origins(port: int) -> frozenset[str]:
    return frozenset({f"http://127.0.0.1:{port}", f"http://localhost:{port}"})


def _security(request: Request) -> SessionSecurity:
    return request.app.state.api.security


def require_session(request: Request) -> None:
    if not _security(request).check_cookie(request.cookies.get(COOKIE)):
        raise ApiError(401, "NO_SESSION", "sessão ausente ou expirada; abra o BABELITH pelo atalho")


def require_mutation(request: Request) -> None:
    if request.method not in _MUTATING:
        return
    if request.headers.get("origin") not in allowed_origins(request.app.state.api.port):
        raise ApiError(403, "BAD_ORIGIN", "origem não permitida")
    if request.headers.get("x-babelith") != "1":
        raise ApiError(403, "MISSING_HEADER", "header X-Babelith ausente")
