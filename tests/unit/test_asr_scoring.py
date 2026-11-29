from pathlib import Path

from babelith.asr.schema import ASRSegment
from babelith.bench.asr_scoring import RefWindow, hyp_text_in_window, load_reference


def seg(start: int, end: int, text: str) -> ASRSegment:
    return ASRSegment(start_ms=start, end_ms=end, text=text)


def test_hyp_text_in_window_uses_midpoint():
    segs = [seg(0, 1000, "a"), seg(900, 2100, "b"), seg(2500, 4000, "c")]
    assert hyp_text_in_window(segs, 1000, 3000) == "b"


def test_hyp_text_in_window_joins_in_order():
    segs = [seg(0, 1000, " a "), seg(1000, 2000, "b")]
    assert hyp_text_in_window(segs, 0, 2000) == "a b"
    assert hyp_text_in_window(segs, 5000, 6000) == ""


def test_load_reference(tmp_path: Path):
    p = tmp_path / "ref.yaml"
    p.write_text("windows:\n  - {start_ms: 0, end_ms: 60000, text: 先看大形}\n", encoding="utf-8")
    assert load_reference(p) == [RefWindow(start_ms=0, end_ms=60000, text="先看大形")]
