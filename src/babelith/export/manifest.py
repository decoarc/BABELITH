"""``<mídia>.<alvo>.manifest.json`` of an export (ADR 0007 §6): what was written and checked.

Holds hashes, ids, codes and the reasons of accepted exceptions (written by the user); no
lesson text.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from babelith.util.hashing import sha256_file

MANIFEST_VERSION = 1


def file_entries(paths: Sequence[Path]) -> list[dict[str, Any]]:
    return [{"name": p.name, "sha256": sha256_file(p), "bytes": p.stat().st_size} for p in paths]


def build_manifest(
    *, job_id: str, revision: int, mode: str, profile: str, engines: dict[str, str],
    source_name: str, source_sha256: str, files: Sequence[Path], streams: list[dict[str, Any]],
    dropped: list[str], accepted_issues: list[dict[str, Any]], checks: dict[str, Any],
) -> dict[str, Any]:  # fmt: skip
    return {
        "schema_version": MANIFEST_VERSION, "job_id": job_id, "revision": revision,
        "mode": mode, "profile": profile, "engines": engines,
        "source": {"path_name": source_name, "sha256": source_sha256},
        "files": file_entries(files), "streams": streams, "dropped": dropped,
        "accepted_issues": accepted_issues, "checks": checks,
    }  # fmt: skip
