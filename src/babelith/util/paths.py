"""Workspace location."""

import os
from collections.abc import Mapping
from pathlib import Path


def default_workspace(env: Mapping[str, str] | None = None) -> Path:
    """`BABELITH_WORKSPACE` if set, else `%LOCALAPPDATA%/BABELITH`."""
    e = os.environ if env is None else env
    override = e.get("BABELITH_WORKSPACE")
    if override:
        return Path(override)
    local = e.get("LOCALAPPDATA")
    if local:
        return Path(local) / "BABELITH"
    return Path.home() / "AppData" / "Local" / "BABELITH"
