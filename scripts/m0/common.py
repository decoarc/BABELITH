"""Shared plumbing for the M0 benchmark scripts.

``run_stage`` wraps one runtime call with the resource sampler, waits for VRAM release and
builds the ``RunRecord``. On success the record is returned *unsaved* so the caller can add
stage metrics and then call ``ctx.append``; on failure it is saved with the error and the
exception is re-raised.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from babelith.bench.corpus import Corpus, CorpusSample, corpus_hash, load_corpus
from babelith.bench.records import RunRecord, append_record, compute_rtf, new_run_id
from babelith.bench.sampler import ResourceSampler, nvidia_smi_memory_used_mb, wait_for_vram_release
from babelith.media.ffprobe import probe
from babelith.runtimes.invoke import run_runtime
from babelith.util.hashing import config_hash, sha256_file
from babelith.util.paths import default_workspace

REPO_ROOT = Path(__file__).resolve().parents[2]
VRAM_NOTE = "peak_vram_mb mede a GPU inteira via nvidia-smi (inclui outros consumidores)"


class VramNotReleased(RuntimeError):
    code = "VRAM_NOT_RELEASED"


@dataclass
class M0Context:
    workspace: Path
    corpus: Corpus
    runs_jsonl: Path = REPO_ROOT / "docs" / "benchmarks" / "m0_runs.jsonl"
    runs_csv: Path = REPO_ROOT / "docs" / "benchmarks" / "m0_runs.csv"
    runtimes_root: Path = REPO_ROOT / "runtimes"
    gpu_query: Callable[[], int | None] = nvidia_smi_memory_used_mb
    launcher: Sequence[str] | None = None
    _corpus_hash: str | None = field(default=None, repr=False)

    @classmethod
    def load(cls, workspace: Path | None = None) -> M0Context:
        ws = workspace or default_workspace()
        return cls(workspace=ws, corpus=load_corpus(ws / "corpus" / "corpus.yaml"))

    def out_dir(self, run_id: str) -> Path:
        return self.workspace / "m0" / "runs" / run_id

    def corpus_hash(self) -> str:
        """Hash of every sample file, cached by (path, size, mtime) in the workspace."""
        if self._corpus_hash is None:
            cache_path = self.workspace / "corpus" / "hashes.json"
            cache: dict[str, Any] = {}
            if cache_path.exists():
                cache = json.loads(cache_path.read_text(encoding="utf-8"))
            hashes: dict[str, str] = {}
            for s in self.corpus.samples:
                st = s.path.stat()
                key = f"{s.path}|{st.st_size}|{st.st_mtime_ns}"
                if cache.get(s.id, {}).get("key") != key:
                    cache[s.id] = {"key": key, "sha256": sha256_file(s.path)}
                hashes[s.id] = cache[s.id]["sha256"]
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), "utf-8")
            self._corpus_hash = corpus_hash(self.corpus, hashes)
        return self._corpus_hash

    def append(self, record: RunRecord) -> None:
        append_record(record, self.runs_jsonl, self.runs_csv)


def _numeric_or_reason(
    values: Mapping[str, float | int | None], reasons: dict[str, str], why: str
) -> None:
    for k, v in values.items():
        if v is None:
            reasons.setdefault(k, why)


StageBody = Callable[[ResourceSampler], tuple[dict[str, Any], float]]


def measure_stage(
    ctx: M0Context,
    stage: str,
    sample: CorpusSample,
    engine_id: str,
    model_revision: str,
    config: Mapping[str, Any],
    body: StageBody,
    *,
    run_id: str,
    duration_s: float | None = None,
    vram_tolerance_mb: int = 300,
    vram_timeout_s: float = 30.0,
) -> tuple[dict[str, Any], RunRecord]:
    """Run ``body`` under the resource sampler, then wait for VRAM release and build the record.

    ``body`` receives the sampler (to ``attach_pid``) and returns ``(output, wall_s)``; it must
    have stopped every GPU process it started before returning. Failures are recorded, then
    re-raised; on success the record is returned unsaved.
    """
    dur_s = duration_s if duration_s is not None else probe(sample.path).duration_ms / 1000
    errors: list[str] = []
    output: dict[str, Any] = {}
    wall_s: float | None = None
    failure: Exception | None = None

    with ResourceSampler(gpu_query=ctx.gpu_query) as sampler:
        try:
            output, wall_s = body(sampler)
        except Exception as e:  # noqa: BLE001 - recorded, then re-raised below
            failure = e
            errors.append(f"{type(e).__name__}: {str(e)[:2000]}")

    res = sampler.result
    if res.baseline_vram_mb is not None and not wait_for_vram_release(
        ctx.gpu_query, res.baseline_vram_mb, vram_tolerance_mb, vram_timeout_s
    ):
        msg = (
            f"VRAM não liberada: baseline {res.baseline_vram_mb} MB, "
            f"atual {ctx.gpu_query()} MB após {vram_timeout_s:g} s"
        )
        errors.append(f"VRAM_NOT_RELEASED: {msg}")
        failure = failure or VramNotReleased(msg)

    load_s = output.get("load_s")
    cold_start_s = float(load_s) if isinstance(load_s, int | float) else None
    rtf = compute_rtf(wall_s, dur_s) if wall_s is not None else None
    reasons: dict[str, str] = {}
    why = "estágio falhou" if failure else "não medido"
    _numeric_or_reason({"cold_start_s": cold_start_s, "wall_s": wall_s, "rtf": rtf}, reasons, why)
    _numeric_or_reason({"peak_vram_mb": res.peak_vram_mb}, reasons, "nvidia-smi indisponível")
    _numeric_or_reason({"peak_ram_mb": res.peak_ram_mb}, reasons, "processo não amostrado")
    reasons["disk_peak_bytes"] = "não medido neste estágio"

    record = RunRecord(
        run_id=run_id,
        corpus_hash=ctx.corpus_hash(),
        sample_id=sample.id,
        duration_s=dur_s,
        locale=sample.locale,
        stage=stage,
        engine_id=engine_id,
        model_revision=model_revision,
        config_hash=config_hash(dict(config)),
        cold_start_s=cold_start_s,
        wall_s=wall_s,
        rtf=rtf,
        peak_vram_mb=res.peak_vram_mb,
        peak_ram_mb=res.peak_ram_mb,
        disk_peak_bytes=None,
        errors=errors,
        notes=VRAM_NOTE,
        na_reasons=reasons,
    )
    if failure is not None:
        ctx.append(record)
        raise failure
    return output, record


def stage_dir(ctx: M0Context, run_id: str, stage: str, engine_id: str) -> Path:
    return ctx.out_dir(run_id) / re.sub(r"[^\w.-]+", "_", f"{stage}_{engine_id}")


def run_stage(
    ctx: M0Context,
    stage: str,
    runtime: str,
    script: str,
    request: Mapping[str, Any],
    sample: CorpusSample,
    engine_id: str,
    model_revision: str,
    config: Mapping[str, Any],
    *,
    run_id: str | None = None,
    duration_s: float | None = None,
    timeout_s: float = 6 * 3600,
    vram_tolerance_mb: int = 300,
    vram_timeout_s: float = 30.0,
) -> tuple[dict[str, Any], RunRecord]:
    rid = run_id or new_run_id()
    work_dir = stage_dir(ctx, rid, stage, engine_id)

    def body(sampler: ResourceSampler) -> tuple[dict[str, Any], float]:
        result = run_runtime(
            runtime,
            script,
            request,
            work_dir,
            ctx.workspace,
            timeout_s,
            ctx.runtimes_root,
            launcher=ctx.launcher,
            on_start=sampler.attach_pid,
        )
        return result.output, result.wall_s

    return measure_stage(
        ctx, stage, sample, engine_id, model_revision, config, body,
        run_id=rid, duration_s=duration_s,
        vram_tolerance_mb=vram_tolerance_mb, vram_timeout_s=vram_timeout_s,
    )  # fmt: skip


def ensure_ffmpeg_on_path() -> None:
    """Shells opened before the winget install miss FFmpeg; add the winget package dir."""
    import shutil

    if shutil.which("ffmpeg"):
        return
    pkgs = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    for bin_dir in pkgs.glob("Gyan.FFmpeg*/*/bin"):
        os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + str(bin_dir)
        return
