"""Bootstrap of the browser session (ADR 0009 §6)."""

from __future__ import annotations

from fastapi import APIRouter, Header, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from babelith.api.errors import ApiError
from babelith.api.security import COOKIE, LAUNCH_KEY_HEADER, SessionSecurity

router = APIRouter(prefix="/auth", include_in_schema=False)

_EXPIRED_PAGE = """<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<title>BABELITH</title><body style="font-family:system-ui;margin:3rem">
<h1>Link expirado</h1><p>Abra o BABELITH pelo atalho (ou rode <code>babelith ui</code>).</p>
</body></html>"""


def _sec(request: Request) -> SessionSecurity:
    return request.app.state.api.security


@router.post("/code")
def issue_code(
    request: Request, launch_key: str | None = Header(None, alias=LAUNCH_KEY_HEADER)
) -> dict[str, str]:
    sec = _sec(request)
    if not sec.check_launch_key(launch_key):
        raise ApiError(403, "BAD_LAUNCH_KEY", "chave de lançamento inválida")
    return {"code": sec.issue_code()}


@router.get("/bootstrap")
def bootstrap(request: Request, code: str = "") -> Response:
    sec = _sec(request)
    if not code or not sec.redeem(code):
        return HTMLResponse(_EXPIRED_PAGE, status_code=403)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(COOKIE, sec.session_token, httponly=True, samesite="strict", path="/")
    return resp
