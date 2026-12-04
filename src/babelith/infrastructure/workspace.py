"""Workspace layout (spec §9) and path safety helpers (spec §5.1, §15)."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path, PurePath

from babelith.domain.errors import BabelithError, ErrorCode
from babelith.util.paths import default_workspace

_LINK_TAGS = frozenset({0xA000000C, 0xA0000003})  # IO_REPARSE_TAG_SYMLINK, _MOUNT_POINT


def is_reparse_point(p: Path) -> bool:
    """True for symlinks, junctions and mount points — links that can escape a tree.

    Other reparse points (e.g. OneDrive Files-On-Demand placeholders, dedup) are ordinary files.
    """
    try:
        st = p.lstat()
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    if not attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        return False
    return getattr(st, "st_reparse_tag", 0xA000000C) in _LINK_TAGS


def safe_join(base: Path, *parts: str) -> Path:
    """Join ``parts`` under ``base``, refusing absolute parts, escapes and link components."""
    for part in parts:
        pp = PurePath(part)
        if pp.is_absolute() or pp.drive or pp.anchor:
            msg = f"caminho absoluto não permitido: {part!r}"
            raise BabelithError(ErrorCode.INVALID_INPUT, msg)
    candidate = base.joinpath(*parts)
    base_res = base.resolve()
    try:
        candidate.resolve().relative_to(base_res)
    except ValueError:
        raise BabelithError(
            ErrorCode.INVALID_INPUT, f"caminho fora do diretório permitido: {candidate}"
        ) from None
    cur = base
    for part in Path(*parts).parts:
        cur = cur / part
        if is_reparse_point(cur):
            raise BabelithError(ErrorCode.INVALID_INPUT, f"link/reparse point no caminho: {cur}")
    return candidate


def assert_output_outside(output: Path, source: Path) -> None:
    """Refuse an output that is the source itself or lies inside a source directory."""
    out = output.resolve()
    src = source.resolve()
    if out == src or out.is_relative_to(src):
        raise BabelithError(
            ErrorCode.INVALID_INPUT, f"a saída não pode ser a origem nem ficar dentro dela: {out}"
        )


@dataclass(frozen=True)
class Workspace:
    root: Path

    @property
    def db_path(self) -> Path:
        return self.root / "db" / "babelith.sqlite3"

    @property
    def artifacts_dir(self) -> Path:
        return self.root / "artifacts"

    @property
    def jobs_dir(self) -> Path:
        return self.root / "jobs"

    @property
    def tmp_dir(self) -> Path:
        return self.root / "tmp"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def exports_dir(self) -> Path:
        return self.root / "exports"

    @property
    def cache_dir(self) -> Path:
        return self.root / "cache"

    @property
    def voices_dir(self) -> Path:
        return self.root / "voices"

    @property
    def models_dir(self) -> Path:
        return self.root / "models"

    @property
    def lock_path(self) -> Path:
        return self.root / "worker.lock"

    @property
    def runtimes_registry(self) -> Path:
        return self.root / "runtimes.json"

    @property
    def stop_path(self) -> Path:
        """Graceful stop request for the worker (ADR 0009 §5)."""
        return self.root / "worker.stop"

    @property
    def worker_state_path(self) -> Path:
        """Written by the running worker: pid, session and suspension reason."""
        return self.root / "worker_state.json"

    @property
    def ui_dir(self) -> Path:
        return self.root / "ui"

    @classmethod
    def open(cls, root: Path | None = None) -> Workspace:
        ws = cls(Path(root) if root is not None else default_workspace(os.environ))
        for d in (ws.db_path.parent, ws.artifacts_dir, ws.jobs_dir, ws.tmp_dir, ws.logs_dir,
                  ws.exports_dir, ws.voices_dir, ws.models_dir, ws.cache_dir):  # fmt: skip
            d.mkdir(parents=True, exist_ok=True)
        return ws


QUOTA_DIRS = ("artifacts", "cache", "tmp", "jobs")  # ADR 0008 §4: what the quota counts


def _tree_bytes(root: Path) -> int:
    total = 0
    stack = [root]
    while stack:
        try:
            it = os.scandir(stack.pop())
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    if e.is_symlink() or is_reparse_point(Path(e.path)):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append(Path(e.path))
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
    return total


def workspace_usage_bytes(ws: Workspace) -> int:
    """Bytes the quota counts: never exports, voices, models, db or logs."""
    return sum(_tree_bytes(ws.root / d) for d in QUOTA_DIRS)
