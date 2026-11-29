"""M0 ASR run: extract 16 kHz mono, transcribe via an isolated runtime, flag, write SRT + record.

uv run python scripts/m0/asr_run.py --sample en_01 --engine faster_whisper --model large-v3 \
    [--start-ms 0 --duration-ms 120000] [--language en] [--params '{"vad_filter": true}']
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from common import M0Context, ensure_ffmpeg_on_path, run_stage

from babelith.asr.hallucination import flag_segments, load_phantom_phrases
from babelith.asr.schema import ASRResult
from babelith.bench.records import new_run_id
from babelith.media.extract import extract_audio
from babelith.media.ffprobe import probe, select_audio_stream
from babelith.subtitles.srt import cues_from_segments, write_srt

REPO = Path(__file__).resolve().parents[2]
ENGINE_RUNTIME = {"faster_whisper": "faster_whisper", "qwen3_asr": "qwen3_asr"}


def model_revision(model_dir: Path) -> str:
    rev = model_dir / ".revision"
    return rev.read_text(encoding="utf-8").strip() if rev.exists() else "unknown"


def main(argv: list[str] | None = None) -> str:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", required=True)
    ap.add_argument("--engine", required=True, choices=sorted(ENGINE_RUNTIME))
    ap.add_argument("--model", required=True, help="pasta em <workspace>/models/")
    ap.add_argument("--start-ms", type=int)
    ap.add_argument("--duration-ms", type=int)
    ap.add_argument("--language")
    ap.add_argument("--params", default="{}")
    ap.add_argument("--stream", type=int, help="índice da faixa de áudio (override)")
    a = ap.parse_args(argv)

    ensure_ffmpeg_on_path()
    ctx = M0Context.load()
    sample = ctx.corpus.get(a.sample)
    params: dict[str, Any] = json.loads(a.params)
    run_id = new_run_id()
    out = ctx.out_dir(run_id)
    out.mkdir(parents=True, exist_ok=False)

    p = probe(sample.path)
    stream = select_audio_stream(p, a.stream)
    audio = extract_audio(
        sample.path, out / "audio_16k.wav", stream.index, 16000, 1, a.start_ms, a.duration_ms
    )
    duration_ms = a.duration_ms if a.duration_ms is not None else p.duration_ms - (a.start_ms or 0)

    model_dir = ctx.workspace / "models" / a.model
    rev = model_revision(model_dir)
    auto = a.language == "auto"
    language = None if auto else (a.language or sample.locale.split("-")[0])
    request = {
        "audio_path": str(audio),
        "model_path": str(model_dir),
        "model_id": a.model,
        "model_revision": rev,
        "language": language,
        "params": params,
    }
    config = {"engine": a.engine, "model": a.model, "language": language, "params": params}
    output, record = run_stage(
        ctx, "asr", ENGINE_RUNTIME[a.engine], "run_asr.py", request, sample,
        f"{a.engine}:{a.model}", rev, config, run_id=run_id, duration_s=duration_ms / 1000,
    )  # fmt: skip
    asr = ASRResult.model_validate(output)
    phantoms = load_phantom_phrases(REPO / "config" / "asr" / "phantom_phrases.yaml")
    flags = flag_segments(asr.segments, sample.locale, phantoms)
    by_type: dict[str, int] = {}
    for fl in flags.values():
        for f in fl:
            by_type[f.value] = by_type.get(f.value, 0) + 1

    (out / "asr.json").write_text(asr.model_dump_json(indent=2), encoding="utf-8")
    (out / "flags.json").write_text(
        json.dumps({str(k): [f.value for f in v] for k, v in flags.items()}, indent=2), "utf-8"
    )
    (out / "run_meta.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "sample_id": sample.id,
                "locale": sample.locale,
                "engine_id": record.engine_id,
                "model_revision": rev,
                "offset_ms": a.start_ms or 0,
                "duration_ms": duration_ms,
            },
            indent=2,
        ),
        "utf-8",
    )
    write_srt(cues_from_segments(asr.segments), out / "original.srt")
    record = record.model_copy(
        update={
            "metrics": {
                "n_segments": len(asr.segments),
                "n_flagged_segments": len(flags),
                "n_flags_by_type": json.dumps(by_type, sort_keys=True),
                "infer_s": asr.infer_s,
            }
        }
    )
    ctx.append(record)
    print(f"run_id={run_id} out={out} rtf={record.rtf} peak_vram_mb={record.peak_vram_mb}")
    return run_id


if __name__ == "__main__":
    main()
