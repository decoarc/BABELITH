"""Holds the worker lock until killed (used to prove a second worker is refused)."""

import sys
import time
from pathlib import Path

from babelith.infrastructure.lock import WorkerLock

with WorkerLock(Path(sys.argv[1]), "wks_holder"):
    print("locked", flush=True)
    time.sleep(600)
