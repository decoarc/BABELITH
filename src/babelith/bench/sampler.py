"""Peak VRAM/RAM sampling and VRAM-release waiting.

VRAM comes from nvidia-smi and covers the whole GPU, other consumers included; record that
limitation in the RunRecord ``notes``.
"""

import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from types import TracebackType
from typing import Self

import psutil

Query = Callable[[], int | None]


def nvidia_smi_memory_used_mb() -> int | None:
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    first = proc.stdout.strip().splitlines()[:1]
    if proc.returncode != 0 or not first:
        return None
    try:
        return int(first[0].strip())
    except ValueError:
        return None


def process_tree_rss_mb(pid: int) -> int | None:
    try:
        root = psutil.Process(pid)
        procs = [root, *root.children(recursive=True)]
    except (psutil.Error, OSError):
        return None
    total = 0
    for p in procs:
        try:
            total += p.memory_info().rss
        except (psutil.Error, OSError):
            continue
    return total // (1024 * 1024)


@dataclass(frozen=True)
class SamplerResult:
    peak_vram_mb: int | None
    peak_ram_mb: int | None
    baseline_vram_mb: int | None
    samples: int
    interval_s: float


def _max(a: int | None, b: int | None) -> int | None:
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


class ResourceSampler:
    def __init__(
        self,
        gpu_query: Query = nvidia_smi_memory_used_mb,
        rss_query: Query | None = None,
        interval_s: float = 0.5,
    ) -> None:
        self._gpu_query = gpu_query
        self._rss_query = rss_query
        self._interval_s = interval_s
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._baseline: int | None = None
        self._peak_vram: int | None = None
        self._peak_ram: int | None = None
        self._samples = 0
        self.result = SamplerResult(None, None, None, 0, interval_s)

    def attach_pid(self, pid: int) -> None:
        with self._lock:
            self._rss_query = lambda: process_tree_rss_mb(pid)

    def _sample(self) -> None:
        vram = self._gpu_query()
        with self._lock:
            rss_query = self._rss_query
        ram = rss_query() if rss_query is not None else None
        with self._lock:
            self._peak_vram = _max(self._peak_vram, vram)
            self._peak_ram = _max(self._peak_ram, ram)
            self._samples += 1

    def _loop(self) -> None:
        while not self._stop.wait(self._interval_s):
            self._sample()

    def __enter__(self) -> Self:
        self._baseline = self._gpu_query()
        self._peak_vram = self._baseline
        self._thread = threading.Thread(target=self._loop, name="resource-sampler", daemon=True)
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        self._sample()
        with self._lock:
            self.result = SamplerResult(
                peak_vram_mb=self._peak_vram,
                peak_ram_mb=self._peak_ram,
                baseline_vram_mb=self._baseline,
                samples=self._samples,
                interval_s=self._interval_s,
            )


def wait_for_vram_release(
    gpu_query: Query,
    baseline_mb: int,
    tolerance_mb: int = 300,
    timeout_s: float = 30.0,
    poll_s: float = 0.5,
) -> bool:
    """True once used VRAM is within ``tolerance_mb`` of the baseline (or no GPU is visible)."""
    deadline = time.monotonic() + timeout_s
    while True:
        used = gpu_query()
        if used is None or used <= baseline_mb + tolerance_mb:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(poll_s)
