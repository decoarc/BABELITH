"""WebVTT rendering (UTF-8 without BOM, LF line endings)."""

from collections.abc import Sequence
from pathlib import Path

from babelith.subtitles.srt import Cue, clean_cue_text


def format_vtt_timestamp(ms: int) -> str:
    if ms < 0:
        raise ValueError(f"timestamp negativo: {ms}")
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{milli:03d}"


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_vtt(cues: Sequence[Cue]) -> str:
    parts = ["WEBVTT\n\n"]
    prev_start = -1
    for n, c in enumerate(cues, start=1):
        if c.end_ms <= c.start_ms:
            raise ValueError(f"cue {n}: end_ms <= start_ms")
        if c.start_ms < prev_start:
            raise ValueError(f"cue {n} fora de ordem")
        prev_start = c.start_ms
        start, end = format_vtt_timestamp(c.start_ms), format_vtt_timestamp(c.end_ms)
        parts.append(f"{start} --> {end}\n{_escape(clean_cue_text(c.text))}\n\n")
    return "".join(parts)


def write_vtt(cues: Sequence[Cue], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(render_vtt(cues))
