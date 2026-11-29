"""Puts runtimes/_common on sys.path for the fake runtime scripts."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "runtimes" / "_common"))
