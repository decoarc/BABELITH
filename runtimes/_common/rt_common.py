"""Shared helpers for engine runtime scripts. Stdlib only: runtimes never import babelith.

Contract: ``python <script> --request <req.json> --out <out.json>``. Scripts insert
``runtimes/_common`` into ``sys.path`` and call :func:`protect_stdout` before importing any
AI library, so stray prints from those libraries can never corrupt the protocol.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from types import TracebackType
from typing import Any


def protect_stdout() -> None:
    """Route Python-level and fd-level stdout to stderr."""
    sys.stdout.flush()
    os.dup2(2, 1)
    sys.stdout = sys.stderr


def parse_args(argv: list[str] | None = None) -> tuple[Path, Path]:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    ns = parser.parse_args(argv)
    return ns.request, ns.out


def read_request(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("request must be a JSON object")
    return data


def write_result(path: Path, obj: dict[str, Any]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


class Stopwatch:
    def __init__(self) -> None:
        self._start = 0.0
        self.elapsed_s = 0.0

    def __enter__(self) -> Stopwatch:
        self._start = time.perf_counter()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.elapsed_s = time.perf_counter() - self._start
