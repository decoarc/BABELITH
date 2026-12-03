"""Test-only crash points (ADR 0008 §8). Inert unless ``BABELITH_FAULT_CRASH_AT`` is set.

The value is a comma list of ``name`` or ``name@stage``. A matching point writes
``fault <name>`` to stderr and kills the process at once (no cleanup, no commit), which is what
a power loss or a kill at that instant would leave behind.
"""

from __future__ import annotations

import os
import sys

FAULT_ENV = "BABELITH_FAULT_CRASH_AT"
FAULT_EXIT = 86


def fault_matches(name: str, stage: str | None = None) -> bool:
    raw = os.environ.get(FAULT_ENV, "")
    for entry in (e.strip() for e in raw.split(",")):
        point, _, only = entry.partition("@")
        if point == name and (not only or only == stage):
            return True
    return False


def crash_point(name: str, stage: str | None = None) -> None:
    if not fault_matches(name, stage):
        return
    sys.stderr.write(f"fault {name}\n")
    sys.stderr.flush()
    os._exit(FAULT_EXIT)
