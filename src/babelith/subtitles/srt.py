"""SRT rendering (UTF-8 without BOM, LF line endings)."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from babelith.asr.schema import ASRSegment


@dataclass(frozen=True)
class Cue:
    start_ms: int
    end_ms: int
    text: str


def format_srt_timestamp(ms: int) -> str:
    if ms < 0:
        raise ValueError(f"timestamp negativo: {ms}")
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def clean_cue_text(text: str) -> str:
    """LF line endings and no blank lines inside a cue (a blank line ends an SRT/VTT cue)."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(line for line in lines if line.strip())


def render_srt(cues: Sequence[Cue]) -> str:
    parts: list[str] = []
    prev_start = -1
    for n, c in enumerate(cues, start=1):
        if c.end_ms <= c.start_ms:
            raise ValueError(f"cue {n}: end_ms <= start_ms")
        if c.start_ms < prev_start:
            raise ValueError(f"cue {n} fora de ordem")
        prev_start = c.start_ms
        text = clean_cue_text(c.text)
        start, end = format_srt_timestamp(c.start_ms), format_srt_timestamp(c.end_ms)
        parts.append(f"{n}\n{start} --> {end}\n{text}\n\n")
    return "".join(parts)


def write_srt(cues: Sequence[Cue], path: Path) -> None:
    content = render_srt(cues)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def cues_from_segments(segments: Sequence[ASRSegment], offset_ms: int = 0) -> list[Cue]:
    """One cue per non-empty ASR segment; zero-length segments get 1 ms (SRT needs end > start)."""
    cues: list[Cue] = []
    for s in segments:
        text = s.text.strip()
        if not text:
            continue
        start = s.start_ms + offset_ms
        cues.append(Cue(start, max(s.end_ms + offset_ms, start + 1), text))
    return cues
