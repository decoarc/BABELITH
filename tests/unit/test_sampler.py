import os
import time

from babelith.bench.sampler import ResourceSampler, process_tree_rss_mb, wait_for_vram_release


def test_sampler_records_peaks():
    vals = iter([1174, 3000, 5200, 4000] + [4000] * 1000)
    with ResourceSampler(gpu_query=lambda: next(vals), rss_query=lambda: 900, interval_s=0.01) as s:
        time.sleep(0.1)
    assert s.result.peak_vram_mb == 5200 and s.result.baseline_vram_mb == 1174
    assert s.result.peak_ram_mb == 900
    assert s.result.samples >= 3 and s.result.interval_s == 0.01


def test_sampler_without_gpu_reports_none():
    with ResourceSampler(gpu_query=lambda: None, interval_s=0.01) as s:
        time.sleep(0.03)
    assert s.result.peak_vram_mb is None and s.result.baseline_vram_mb is None
    assert s.result.peak_ram_mb is None


def test_attach_pid_samples_process_rss():
    with ResourceSampler(gpu_query=lambda: None, interval_s=0.01) as s:
        s.attach_pid(os.getpid())
        time.sleep(0.05)
    assert s.result.peak_ram_mb is not None and s.result.peak_ram_mb > 0


def test_process_tree_rss_of_dead_pid_is_none():
    assert process_tree_rss_mb(2**22 + 7) is None


def test_vram_release_relative_to_baseline():
    seq = iter([5000, 3000, 1400])
    assert wait_for_vram_release(
        lambda: next(seq), baseline_mb=1174, tolerance_mb=300, timeout_s=5, poll_s=0.01
    )


def test_vram_never_released_returns_false():
    assert not wait_for_vram_release(lambda: 5000, 1174, timeout_s=0.05, poll_s=0.01)


def test_vram_release_without_gpu_is_true():
    assert wait_for_vram_release(lambda: None, 1174, timeout_s=0.05, poll_s=0.01)
