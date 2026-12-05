"""Import roots, folder browser, import operations (ADR 0009 §6, §9).

The browser never reaches a path outside an authorized root: relative paths only, no ``..``,
no drive or UNC, no link or reparse point on the way.
"""

from __future__ import annotations

import os
import threading
from dataclasses import asdict
from pathlib import Path, PurePath
from typing import Any

from fastapi import APIRouter, Request

from babelith.api.deps import api_state
from babelith.api.errors import ApiError
from babelith.api.operations import Operation
from babelith.api.schemas import (
    BrowseMedia,
    BrowseOut,
    ImportIn,
    ImportItemOut,
    ImportResultOut,
    ImportRootIn,
    ImportRootOut,
    OperationOut,
    OperationRef,
    PreviewItem,
    PreviewOut,
)
from babelith.api.state import ApiState
from babelith.application.importing import MEDIA_EXTENSIONS, ImportItem, discover, import_media
from babelith.config.settings import load_settings, save_settings
from babelith.domain.errors import BabelithError
from babelith.infrastructure.workspace import is_reparse_point, safe_join
from babelith.util.natsort import natural_key

router = APIRouter(tags=["import"])

PREVIEW_CAP = 5000
_roots_lock = threading.Lock()


def _bad_root(msg: str) -> ApiError:
    return ApiError(400, "BAD_ROOT", msg)


def _bad_path(msg: str = "caminho fora da pasta autorizada") -> ApiError:
    return ApiError(400, "BAD_PATH", msg)


def _roots(st: ApiState) -> list[str]:
    return list(st.ctx.settings.ui.import_roots)


def _root(st: ApiState, index: int) -> Path:
    roots = _roots(st)
    if not 0 <= index < len(roots):
        raise ApiError(404, "NOT_FOUND", f"raiz não encontrada: {index}")
    return Path(roots[index])


def resolve_rel(root: Path, rel: str) -> Path:
    """``rel`` under ``root`` or BAD_PATH: relative, no ``..``, no drive/UNC, no links."""
    norm = rel.replace("\\", "/").strip()
    if not norm:
        return root
    if norm.startswith("/") or PurePath(norm).drive or ":" in norm:
        raise _bad_path("caminho absoluto não permitido")
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise _bad_path()
    try:
        return safe_join(root, *parts)
    except BabelithError as e:
        raise _bad_path(e.message) from None


def _save_roots(st: ApiState, roots: list[str]) -> None:
    on_disk = load_settings(st.ctx.ws)
    on_disk.ui.import_roots = roots
    save_settings(st.ctx.ws, on_disk)
    st.ctx.settings.ui.import_roots = list(roots)


def _roots_out(st: ApiState) -> list[ImportRootOut]:
    return [ImportRootOut(index=i, path=p, exists=Path(p).is_dir())
            for i, p in enumerate(_roots(st))]  # fmt: skip


@router.get("/import-roots")
def list_roots(request: Request) -> list[ImportRootOut]:
    return _roots_out(api_state(request))


@router.post("/import-roots")
def add_root(request: Request, body: ImportRootIn) -> list[ImportRootOut]:
    st = api_state(request)
    raw = body.path.strip().strip('"').strip()  # Explorer's "Copiar como caminho" adds quotes
    p = Path(raw) if raw else None
    if p is None or not p.is_absolute():
        raise _bad_root("informe o caminho absoluto de uma pasta")
    if not p.is_dir():
        raise _bad_root("a pasta não existe")
    if is_reparse_point(p):
        raise _bad_root("a pasta é um link ou junction; use o caminho real")
    resolved = p.resolve()
    ws = st.ctx.ws.root.resolve()
    if resolved == ws or resolved.is_relative_to(ws):
        raise _bad_root("a pasta não pode ficar dentro do workspace do BABELITH")
    if ws.is_relative_to(resolved):
        raise _bad_root("a pasta contém o workspace do BABELITH; escolha uma subpasta só de aulas")
    with _roots_lock:
        roots = _roots(st)
        if any(str(Path(r).resolve()).casefold() == str(resolved).casefold() for r in roots):
            raise _bad_root("essa pasta já está autorizada")
        _save_roots(st, [*roots, str(p)])
    return _roots_out(st)


@router.delete("/import-roots/{index}")
def remove_root(request: Request, index: int) -> list[ImportRootOut]:
    st = api_state(request)
    with _roots_lock:
        _root(st, index)
        roots = _roots(st)
        del roots[index]
        _save_roots(st, roots)
    return _roots_out(st)


@router.get("/import-roots/{index}/browse")
def browse(request: Request, index: int, rel: str = "") -> BrowseOut:
    root = _root(api_state(request), index)
    target = resolve_rel(root, rel)
    if not target.is_dir():
        raise _bad_path("pasta não encontrada")
    dirs: list[str] = []
    media: list[BrowseMedia] = []
    try:
        entries = list(os.scandir(target))
    except OSError as e:
        raise _bad_path(f"pasta ilegível: {e.strerror or e}") from None
    for entry in entries:
        p = Path(entry.path)
        if is_reparse_point(p):
            continue
        try:
            if entry.is_dir(follow_symlinks=False):
                dirs.append(entry.name)
            elif entry.is_file(follow_symlinks=False) and p.suffix.lower() in MEDIA_EXTENSIONS:
                media.append(BrowseMedia(name=entry.name, size=entry.stat().st_size))
        except OSError:
            continue
    dirs.sort(key=natural_key)
    media.sort(key=lambda m: natural_key(m.name))
    rel_out = target.relative_to(root).as_posix() if target != root else ""
    return BrowseOut(rel=rel_out, dirs=dirs, media=media)


def _rel_to(root: Path, p: Path) -> str:
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        return p.name


@router.post("/imports/preview")
def preview(request: Request, body: ImportIn) -> PreviewOut:
    root = _root(api_state(request), body.root_index)
    target = resolve_rel(root, body.rel)
    found = discover(target, body.recursive)
    items = [PreviewItem(rel_path=_rel_to(root, p), size=p.stat().st_size)
             for p in found[:PREVIEW_CAP]]  # fmt: skip
    return PreviewOut(items=items, total=len(found))


def _item_out(root: Path, i: ImportItem) -> ImportItemOut:
    return ImportItemOut(rel_path=_rel_to(root, i.path), status=i.status, media_id=i.media_id,
                         error_code=str(i.error_code) if i.error_code else None,
                         message=i.message)  # fmt: skip


@router.post("/imports/commit", status_code=202)
def commit(request: Request, body: ImportIn) -> OperationRef:
    st = api_state(request)
    root = _root(st, body.root_index)
    target = resolve_rel(root, body.rel)
    if not target.exists():
        raise _bad_path("pasta não encontrada")
    reg = st.operations

    def run(op: Operation) -> dict[str, Any]:
        reg.update(op, total=len(discover(target, body.recursive)))
        with st.ctx.session() as s:
            report = import_media(s, target, body.recursive, commit=s.commit,
                                  on_item=lambda _i: reg.update(op, done=op.done + 1))  # fmt: skip
        out = ImportResultOut(course_id=report.course_id,
                              items=[_item_out(root, i) for i in report.items])  # fmt: skip
        return out.model_dump()

    return OperationRef(operation_id=reg.submit("import", run).id)


@router.get("/operations/{op_id}")
def get_operation(request: Request, op_id: str) -> OperationOut:
    op = api_state(request).operations.get(op_id)
    if op is None:
        raise ApiError(404, "NOT_FOUND", f"operação não encontrada: {op_id}")
    return operation_out(op)


def operation_out(op: Operation) -> OperationOut:
    data = asdict(op)
    data.pop("seq")
    return OperationOut.model_validate(data)
