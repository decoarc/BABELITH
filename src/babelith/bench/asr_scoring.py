"""Reference windows for ASR scoring (a few annotated minutes per sample)."""

from collections.abc import Sequence
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from babelith.asr.schema import ASRSegment


class RefWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    start_ms: int
    end_ms: int
    text: str


class _RefFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    windows: list[RefWindow]


def load_reference(path: Path) -> list[RefWindow]:
    with path.open(encoding="utf-8") as f:
        return _RefFile.model_validate(yaml.safe_load(f)).windows


def hyp_text_in_window(segments: Sequence[ASRSegment], start_ms: int, end_ms: int) -> str:
    """Join, in order, the segments whose midpoint falls in ``[start_ms, end_ms)``."""
    parts = [
        s.text.strip()
        for s in segments
        if start_ms <= (s.start_ms + s.end_ms) // 2 < end_ms and s.text.strip()
    ]
    return " ".join(parts)
