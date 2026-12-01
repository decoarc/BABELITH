import pytest

from babelith.asr.chunking import ChunkPlan, language_samples, plan_chunks

H3 = 3 * 3_600_000 + 1234


def _tiles(p: ChunkPlan) -> bool:
    return all(a.core[1] == b.core[0] for a, b in zip(p.chunks, p.chunks[1:], strict=False))


def test_core_covers_duration_without_gaps() -> None:
    p = plan_chunks(H3, silences=[])
    assert p.chunks[0].core[0] == 0 and p.chunks[-1].core[1] == H3
    assert _tiles(p)
    assert [c.ordinal for c in p.chunks] == list(range(len(p.chunks)))
    assert all(c.core[1] - c.core[0] >= 60_000 for c in p.chunks)


def test_boundary_snaps_to_longest_silence_in_window() -> None:
    p = plan_chunks(700_000, silences=[(290_000, 290_500), (305_000, 307_000), (400_000, 401_000)])
    assert p.chunks[0].core[1] == 306_000 and p.chunks[0].boundary == "silence"
    assert p.chunks[0].read == p.chunks[0].core  # no overlap at a silence boundary
    assert p.chunks[1].core[0] == 306_000 and p.chunks[1].read[0] == 306_000


def test_silence_partially_in_window_is_clipped() -> None:
    # 280–286 s only overlaps [285, 315] by 1 s; 310–311.5 s overlaps by 1.5 s and wins
    p = plan_chunks(700_000, silences=[(280_000, 286_000), (310_000, 311_500)])
    assert p.chunks[0].core[1] == 310_750


def test_tie_prefers_center_closest_to_target() -> None:
    p = plan_chunks(700_000, silences=[(288_000, 289_000), (301_000, 302_000)])
    assert p.chunks[0].core[1] == 301_500


def test_forced_boundary_gets_overlap() -> None:
    p = plan_chunks(700_000, silences=[])
    c0, c1 = p.chunks[0], p.chunks[1]
    assert c0.boundary == "forced" and c0.core[1] == 300_000
    assert c0.read == (0, 302_000) and c1.read[0] == 298_000
    assert p.chunks[-1].boundary == "end" and p.chunks[-1].read[1] == 700_000


def test_short_media_single_chunk() -> None:
    p = plan_chunks(45_000, [])
    assert len(p.chunks) == 1 and p.chunks[0].core == (0, 45_000) == p.chunks[0].read


def test_tail_shorter_than_60s_is_absorbed() -> None:
    assert len(plan_chunks(340_000, []).chunks) == 1
    assert len(plan_chunks(361_000, []).chunks) == 2


def test_plan_is_deterministic_and_hash_changes_with_params() -> None:
    sil = [(305_000, 307_000)]
    a, b = plan_chunks(700_000, sil), plan_chunks(700_000, list(sil))
    assert a == b and a.plan_hash == b.plan_hash and len(a.plan_hash) == 64
    assert plan_chunks(700_000, sil, target_ms=240_000).plan_hash != a.plan_hash
    assert plan_chunks(700_001, sil).plan_hash != a.plan_hash


def test_plan_json_roundtrip() -> None:
    p = plan_chunks(H3, [(305_000, 307_000), (1_000_000, 1_010_000)])
    assert ChunkPlan.from_json(p.to_json()) == p


def test_language_samples_avoid_silence_and_spread() -> None:
    sil = [(0, 50_000), (100_000, 400_000), (700_000, 900_000)]
    samples = language_samples(1_000_000, sil, n=5, window_ms=30_000)
    assert samples
    for a, b in samples:
        assert b - a <= 30_000 and b - a >= 5_000
        assert all(b <= s or a >= e for s, e in sil)
    assert samples == tuple(sorted(samples))


def test_language_samples_empty_when_all_silence() -> None:
    assert language_samples(600_000, [(0, 600_000)]) == ()


def test_samples_are_part_of_plan() -> None:
    p = plan_chunks(1_000_000, [(100_000, 400_000)])
    assert p.samples == language_samples(1_000_000, [(100_000, 400_000)])


def test_zero_duration_rejected() -> None:
    with pytest.raises(ValueError):
        plan_chunks(0, [])
