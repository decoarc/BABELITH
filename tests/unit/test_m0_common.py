import json
import sys
from pathlib import Path

import pytest

from babelith.bench.corpus import Corpus, CorpusSample
from babelith.runtimes.invoke import RuntimeCrashed

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "m0"))

from common import M0Context, VramNotReleased, run_stage  # noqa: E402

FAKES = REPO / "tests" / "fixtures" / "runtimes"


@pytest.fixture
def ctx(tmp_path: Path) -> "M0Context":
    media = tmp_path / "aula 明.bin"
    media.write_bytes(b"conteudo")
    sample = CorpusSample(
        id="en_01", path=media, locale="en", kind="en_10min", split="eval", reference=None
    )
    return M0Context(
        workspace=tmp_path / "ws",
        corpus=Corpus(samples=[sample]),
        runs_jsonl=tmp_path / "runs.jsonl",
        runs_csv=tmp_path / "runs.csv",
        runtimes_root=FAKES,
        gpu_query=lambda: 1000,
        launcher=[sys.executable],
    )


def test_run_stage_returns_output_and_unsaved_record(ctx: "M0Context"):
    sample = ctx.corpus.samples[0]
    out, rec = run_stage(
        ctx, "asr", "fake", "ok.py", {"x": 1}, sample, "fake", "rev", {"a": 1}, duration_s=10.0
    )
    assert out == {"x": 1}
    assert rec.peak_vram_mb == 1000 and rec.rtf is not None and rec.rtf > 0
    assert rec.cold_start_s is None and "cold_start_s" in rec.na_reasons
    assert not ctx.runs_jsonl.exists()


def test_run_stage_failure_is_recorded_then_raised(ctx: "M0Context"):
    sample = ctx.corpus.samples[0]
    with pytest.raises(RuntimeCrashed):
        run_stage(ctx, "asr", "fake", "crash.py", {}, sample, "fake", "rev", {}, duration_s=10.0)
    rec = json.loads(ctx.runs_jsonl.read_text("utf-8").splitlines()[0])
    assert rec["rtf"] is None and "boom" in rec["errors"][0]


def test_run_stage_vram_not_released(ctx: "M0Context"):
    readings = iter([1000] + [6000] * 10_000)
    ctx.gpu_query = lambda: next(readings)
    sample = ctx.corpus.samples[0]
    with pytest.raises(VramNotReleased):
        run_stage(
            ctx, "asr", "fake", "ok.py", {"x": 1}, sample, "fake", "rev", {},
            duration_s=10.0, vram_timeout_s=0.2,
        )  # fmt: skip
    rec = json.loads(ctx.runs_jsonl.read_text("utf-8").splitlines()[0])
    assert any(e.startswith("VRAM_NOT_RELEASED") for e in rec["errors"])


def test_corpus_hash_is_cached(ctx: "M0Context"):
    h = ctx.corpus_hash()
    assert len(h) == 64 and (ctx.workspace / "corpus" / "hashes.json").exists()


def test_run_stage_engine_id_with_colon_is_safe_dir(ctx: "M0Context"):
    sample = ctx.corpus.samples[0]
    _, rec = run_stage(
        ctx, "asr", "fake", "ok.py", {"x": 1}, sample, "faster_whisper:large-v3", "rev", {},
        run_id="r1", duration_s=10.0,
    )  # fmt: skip
    assert rec.engine_id == "faster_whisper:large-v3"
    assert (ctx.out_dir("r1") / "asr_faster_whisper_large-v3" / "out.json").exists()
