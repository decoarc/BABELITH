from typing import Any

from babelith.asr.chunking import ChunkPlan, plan_chunks
from babelith.asr.merge import merge_chunks
from babelith.asr.schema import ASRResult

BASE: dict[str, Any] = {
    "schema_version": 1, "engine_id": "fake_asr", "engine_version": "1", "model_id": "fake",
    "model_revision": "0", "device": "cpu", "compute_type": None, "params": {},
    "language_detected": "en", "language_probability": 1.0, "audio_duration_ms": 700_000,
    "timing_granularity": "segment", "load_s": 0.0, "infer_s": 0.0,
}  # fmt: skip


def result(window: tuple[int, int], segs: list[tuple[int, int, str]]) -> ASRResult:
    return ASRResult.model_validate({
        **BASE, "window_ms": window, "speech_ms": [window],
        "segments": [{"start_ms": a, "end_ms": b, "text": t} for a, b, t in segs],
    })  # fmt: skip


def empty(plan: ChunkPlan, i: int) -> ASRResult:
    return result(plan.chunks[i].read, [])


PLAN = plan_chunks(700_000, [])  # forced boundaries at 300 000 and 600 000, 2 s overlap


def test_overlap_duplicate_kept_once() -> None:
    a = result((0, 302_000), [(299_000, 301_500, "hello world")])
    b = result((298_000, 602_000), [(299_100, 301_400, "hello world")])
    m = merge_chunks(PLAN, [a, b, empty(PLAN, 2)])
    assert [s.text_raw for s in m.segments] == ["hello world"] and m.conflicts == []
    assert m.segments[0].chunk_ordinal == 1


def test_similar_copies_straddling_the_boundary_keep_one() -> None:
    # centers fall on different sides of 300 000: both survive assignment, dedup keeps one
    a = result((0, 302_000), [(298_500, 301_000, "the shadow line")])
    b = result((298_000, 602_000), [(299_600, 301_900, "the shadow line.")])
    m = merge_chunks(PLAN, [a, b, empty(PLAN, 2)])
    assert len(m.segments) == 1 and m.conflicts == []
    assert "dedup_overlap" in m.segments[0].flags


def test_divergent_overlap_text_is_conflict_not_dropped() -> None:
    a = result((0, 302_000), [(298_500, 301_000, "light falls on the sphere")])
    b = result((298_000, 602_000), [(299_600, 301_900, "completely different words here")])
    m = merge_chunks(PLAN, [a, b, empty(PLAN, 2)])
    assert len(m.segments) == 2
    (c,) = m.conflicts
    assert c.chunk_ordinals == (0, 1) and c.start_ms == 299_600 and c.end_ms == 301_000


def test_segment_assigned_by_center_not_start() -> None:
    # starts in chunk 0's core but its center is in chunk 1's core → chunk 0's copy is dropped
    a = result((0, 302_000), [(299_000, 302_000, "x y z")])
    m = merge_chunks(PLAN, [a, empty(PLAN, 1), empty(PLAN, 2)])
    assert m.segments == []


def test_order_and_non_overlap_after_merge() -> None:
    a = result((0, 302_000), [(1_000, 3_000, "a"), (2_800, 5_000, "b")])
    m = merge_chunks(PLAN, [a, empty(PLAN, 1), empty(PLAN, 2)])
    (s1, s2) = m.segments
    assert s1.end_ms == 2_800 and "timing_adjusted" in s1.flags and s2.start_ms == 2_800
    assert [s.ordinal for s in m.segments] == [0, 1]


def test_no_text_lost_property() -> None:
    segs0 = [(i * 7_000, i * 7_000 + 5_000, f"s0-{i}") for i in range(43)]  # up to ~301 s
    segs1 = [(298_000 + i * 6_000, 298_000 + i * 6_000 + 4_000, f"s1-{i}") for i in range(50)]
    a = result((0, 302_000), [s for s in segs0 if s[1] <= 302_000])
    b = result((298_000, 602_000), [s for s in segs1 if s[1] <= 602_000])
    m = merge_chunks(PLAN, [a, b, empty(PLAN, 2)])
    texts = [s.text_raw for s in m.segments]
    own = [s.text for s in a.segments if (s.start_ms + s.end_ms) // 2 < 300_000] + [
        s.text for s in b.segments if 300_000 <= (s.start_ms + s.end_ms) // 2 < 600_000
    ]
    assert sorted(texts) == sorted(own) and len(set(texts)) == len(texts)


def test_cjk_text_preserved_exactly() -> None:
    raw = " 先看大形，再画细节。 "
    a = result((0, 302_000), [(1_000, 3_000, raw)])
    m = merge_chunks(PLAN, [a, empty(PLAN, 1), empty(PLAN, 2)])
    assert m.segments[0].text_raw == raw


def test_truncated_copy_at_read_edge_never_loses_words() -> None:
    # A is cut at chunk 0's read end (302 000); B heard the rest. Similar text must not make
    # the merge drop the words only B heard.
    a = result((0, 302_000), [(297_000, 302_000, "so the light falls on the sphere and the")])
    b = result(
        (298_000, 602_000),
        [(298_000, 304_000, "light falls on the sphere and the shadow side turns cold")],
    )
    m = merge_chunks(PLAN, [a, b, empty(PLAN, 2)])
    joined = " ".join(s.text_raw for s in m.segments)
    assert "shadow side turns cold" in joined
    assert "so the light" in joined or m.conflicts  # nothing only A heard vanishes silently


def test_dedup_prefers_the_copy_not_cut_by_a_read_edge() -> None:
    a = result((0, 302_000), [(299_000, 302_000, "the shadow side")])  # cut at read end
    b = result((298_000, 602_000), [(299_100, 301_900, "the shadow side")])
    m = merge_chunks(PLAN, [a, b, empty(PLAN, 2)])
    (only,) = m.segments
    assert (only.chunk_ordinal, only.start_ms, only.end_ms) == (1, 299_100, 301_900)
