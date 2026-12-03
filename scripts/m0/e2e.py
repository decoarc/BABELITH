"""M0 end-to-end proof (spec §12.5 step 6): sample -> MKV with original + PT-BR dub + 2 SRTs.

uv run python scripts/m0/e2e.py --sample zh_10min --duration-ms 600000 \
    --asr faster_whisper:large-v3 --mt hy_mt2:hy-mt2-1.8b --llm qwen3.5-9b-q4km \
    --tts omnivoice --voice <ws>/voices/<id>/voice.yaml [--offline-check]

The excerpt always starts at 0 ms so the dub timeline and the copied video share time zero.
One GPU engine at a time: every stage goes through run_stage/measure_stage, which wait for
VRAM release before returning.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import adapt_eval
import asr_run
import translate_compare
import tts_compare
from common import M0Context, ensure_ffmpeg_on_path

from babelith.bench.records import RunRecord, compute_rtf
from babelith.export.mux import SubtitleTrack, mux, plan_mux
from babelith.export.verify import duration_within, video_packet_hash
from babelith.media.extract import extract_audio
from babelith.media.ffprobe import FFmpegError, ProbeResult, probe, select_audio_stream
from babelith.runtimes.invoke import build_runtime_env
from babelith.subtitles.srt import Cue, write_srt
from babelith.timeline.placement import PlacedClip, render_timeline
from babelith.util.hashing import config_hash, sha256_file

REPO = Path(__file__).resolve().parents[2]
GLOSSARY = REPO / "config" / "glossaries" / "digital-painting-en-zh-ptbr.yaml"
ISO639_2 = {"zh": "chi", "en": "eng", "pt": "por"}


def offline_check() -> None:
    env = build_runtime_env(Path("."), dict(os.environ))
    if env.get("HF_HUB_OFFLINE") != "1" or env.get("TRANSFORMERS_OFFLINE") != "1":
        raise SystemExit("offline-check: runtimes não estão em modo offline")
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=3).close()
    except OSError:
        print("offline-check: rede indisponível (ok)")
        return
    raise SystemExit("offline-check: a rede está acessível; desligue-a antes do teste offline")


def cut_excerpt(src: Path, dst: Path, duration_ms: int) -> Path:
    args = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
        "-i", str(src), "-t", f"{duration_ms / 1000:.3f}", "-map", "0:v:0", "-map", "0:a",
        "-c", "copy", str(dst),
    ]  # fmt: skip
    proc = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    if proc.returncode != 0:
        raise FFmpegError("ffmpeg", proc.returncode, proc.stderr.decode("utf-8", "replace"))
    return dst


def stream_duration_ms(p: ProbeResult, index: int) -> int:
    """Duration of one stream (ffprobe ``streams[].duration``); container duration if absent."""
    for s in p.raw.get("streams") or []:
        if s.get("index") == index and s.get("duration") not in (None, "N/A"):
            return round(float(s["duration"]) * 1000)
    return p.duration_ms


def dir_bytes(d: Path) -> int:
    return sum(f.stat().st_size for f in d.rglob("*") if f.is_file())


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", required=True)
    ap.add_argument("--duration-ms", type=int, default=600_000)
    ap.add_argument("--asr", default="faster_whisper:large-v3")
    ap.add_argument(
        "--asr-params",
        default='{"compute_type":"int8_float16","vad_filter":true,'
        '"batched":false,"condition_on_previous_text":false,"beam_size":5}',
    )
    ap.add_argument("--mt", default="hy_mt2:hy-mt2-1.8b")
    ap.add_argument("--llm", default="qwen3.5-9b-q4km")
    ap.add_argument("--tts", default="omnivoice")
    ap.add_argument("--voice", required=True)
    ap.add_argument("--rate", type=float, default=5.5)
    ap.add_argument("--offline-check", action="store_true")
    a = ap.parse_args(argv)  # fmt: skip

    if a.offline_check:
        offline_check()
    ensure_ffmpeg_on_path()
    ctx = M0Context.load()
    sample = ctx.corpus.get(a.sample)
    t_all = time.perf_counter()
    stage_s: dict[str, float] = {}
    original_hash = sha256_file(sample.path)

    def timed(name: str, fn: Any, *args: Any) -> Any:
        t = time.perf_counter()
        r = fn(*args)
        stage_s[name] = time.perf_counter() - t
        return r

    engine, model = a.asr.split(":", 1)
    run_id = timed("asr", asr_run.main, [
        "--sample", a.sample, "--engine", engine, "--model", model, "--start-ms", "0",
        "--duration-ms", str(a.duration_ms), "--params", a.asr_params,
    ])  # fmt: skip
    run_dir = ctx.out_dir(run_id)
    timed("translate", translate_compare.main,
          ["--run", run_id, "--glossary", str(GLOSSARY), "--engines", a.mt])  # fmt: skip
    tr_path = run_dir / f"translation_{translate_compare.slug(a.mt)}.json"
    timed("adapt", adapt_eval.main, ["--translation", str(tr_path), "--llm", a.llm,
          "--rate", str(a.rate), "--glossary", str(GLOSSARY)])  # fmt: skip
    ad_path = run_dir / f"adaptation_{translate_compare.slug(a.mt)}__{a.llm}.json"
    timed("tts", tts_compare.main, ["--adaptation", str(ad_path), "--engines", a.tts,
          "--voice", a.voice, "--n", "100000", "--long-seq", "0"])  # fmt: skip

    t = time.perf_counter()
    units: list[dict[str, Any]] = json.loads(ad_path.read_text("utf-8"))["units"]
    wav48 = run_dir / "dub48k"
    wav48.mkdir(exist_ok=True)
    clips: list[PlacedClip] = []
    for u in units:
        src = run_dir / f"tts_{a.tts}" / f"{u['id']}.wav"
        if src.exists():
            clips.append(
                PlacedClip(
                    u["id"], u["start_ms"], extract_audio(src, wav48 / src.name, 0, 48_000, 1)
                )
            )
    report = render_timeline(clips, a.duration_ms, run_dir / "dub_ptbr.wav")
    lang = sample.locale.split("-")[0]
    orig_srt, pt_srt = run_dir / "original.units.srt", run_dir / "ptbr.srt"
    write_srt([Cue(u["start_ms"], max(u["end_ms"], u["start_ms"] + 1), u["text"]) for u in units
               if u["text"].strip()], orig_srt)  # fmt: skip
    write_srt([Cue(u["start_ms"], max(u["end_ms"], u["start_ms"] + 1), u["translated_text"])
               for u in units if u["translated_text"].strip()], pt_srt)  # fmt: skip
    excerpt = cut_excerpt(sample.path, run_dir / f"excerpt{sample.path.suffix}", a.duration_ms)
    p = probe(excerpt)
    stream = select_audio_stream(p)
    out_mkv = run_dir / f"{a.sample}_dublado.mkv"
    # dub offset 0: the M0 clips were already placed on the media timeline
    plan = plan_mux(p, excerpt, stream.index, run_dir / "dub_ptbr.wav",
                    [SubtitleTrack(orig_srt, ISO639_2.get(lang, "und"), "Original"),
                     SubtitleTrack(pt_srt, "por", "PT-BR")], "flac",
                    0, lang)  # fmt: skip
    mux(plan, out_mkv)
    stage_s["timeline_mux"] = time.perf_counter() - t

    checks = {
        "original_unchanged": sha256_file(sample.path) == original_hash,
        "video_packets_identical": video_packet_hash(out_mkv) == video_packet_hash(excerpt),
        # Compare with the original AUDIO stream: the stream-copied excerpt cuts video on a
        # keyframe, so the container (video) can run a few hundred ms past the audio.
        "dub_duration_ok": duration_within(
            probe(run_dir / "dub_ptbr.wav").duration_ms, stream_duration_ms(p, stream.index), 100
        ),
    }
    wall = time.perf_counter() - t_all
    dur_s = a.duration_ms / 1000
    metrics: dict[str, float | int | str | None] = {
        **{f"rtf_{k}": compute_rtf(v, dur_s) for k, v in stage_s.items()},
        **{k: str(v) for k, v in checks.items()},
        "n_units": len(units),
        "n_clips": len(clips),
        "n_overlaps": len(report.overlaps),
        "overlap_ms_total": sum(o[2] for o in report.overlaps),
        "n_truncated": len(report.truncated),
        "offline": str(a.offline_check),
    }
    record = RunRecord(
        run_id=run_id,
        corpus_hash=ctx.corpus_hash(),
        sample_id=a.sample,
        duration_s=dur_s,
        locale=sample.locale,
        stage="e2e",
        engine_id=f"{a.asr}|{a.mt}|llm:{a.llm}|{a.tts}",
        model_revision="ver registros por estágio",
        config_hash=config_hash(vars(a)),
        cold_start_s=None,
        wall_s=wall,
        rtf=compute_rtf(wall, dur_s),
        peak_vram_mb=None,
        peak_ram_mb=None,
        disk_peak_bytes=dir_bytes(run_dir),
        metrics=metrics,
        errors=[k for k, v in checks.items() if not v],
        notes="picos de VRAM/RAM por estágio nos registros asr/translate/adapt/tts deste run_id",
        na_reasons={
            "cold_start_s": "agregado: ver estágios",
            "peak_vram_mb": "agregado: ver estágios",
            "peak_ram_mb": "agregado: ver estágios",
        },
    )
    ctx.append(record)
    print(json.dumps({"mkv": str(out_mkv), **metrics}, ensure_ascii=False, indent=1))
    if not all(checks.values()):
        raise SystemExit(4)


if __name__ == "__main__":
    main()
