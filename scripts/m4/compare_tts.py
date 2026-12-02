"""Blind TTS comparison (ADR 0006 §5): the same adapted utterances of a dubbing job through
OmniVoice and Qwen3-TTS with the same voice. GPU: run in YOUR terminal.

    uv run python scripts/m4/compare_tts.py <job-id> --voice <id> [--n 10] [--workspace DIR]

Writes <workspace>/review/tts-compare-<job>[-N]/ with randomly named WAVs, ``sheet.csv`` for the
listener and ``_key/key.csv`` (keep it away until the sheet is filled). One engine at a time:
each runtime is shut down before the next loads. Contains lesson audio: local only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from babelith.application.context import open_context
from babelith.audio.qa import make_listening_sheet
from babelith.bench.m4_gate import collect_snapshot
from babelith.domain.ids import new_id
from babelith.engines.contracts import TTSBatchRequest, TTSBatchResult, TTSItemIn, TTSVoice
from babelith.engines.registry import load_registry
from babelith.engines.supervisor import EngineRuntime
from babelith.voices.profile import load_voice

ENGINES = ("omnivoice", "qwen3_tts")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("job_id")
    ap.add_argument("--voice", required=True)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--workspace", type=Path, default=None)
    args = ap.parse_args()
    ctx = open_context(args.workspace)
    with ctx.session() as s:
        snap = collect_snapshot(s, ctx.ws, args.job_id)
    units = [u for u in snap["units"] if u["adaptation_status"] == "adapted"] or snap["units"]
    units = units[: args.n]
    if not units:
        print("nenhuma fala no job", file=sys.stderr)
        return 2
    v = load_voice(ctx.ws.voices_dir, args.voice)
    voice = TTSVoice(id=v.id, reference_wav=v.reference_wav, reference_text=v.reference_text,
                     reference_sha256=v.reference_sha256)  # fmt: skip
    registry = load_registry(ctx.engines_path)
    work = ctx.ws.tmp_dir / f"tts-compare-{new_id('cmp')}"
    items: list[tuple[str, str, Path]] = []
    for engine_id in ENGINES:
        desc = registry[engine_id]
        spec = next(iter(desc.models.values()))
        payload = {"model_path": str(ctx.ws.models_dir / spec.dir), "model_id": spec.model_id,
                   "model_revision": spec.model_revision, "behavior": {}}  # fmt: skip
        out = work / engine_id / "result.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        rt = EngineRuntime.start(desc, ctx.ws, ctx.settings.execution, new_id("wks"), payload,
                                 repo_root=ctx.repo_root)  # fmt: skip
        try:
            req = TTSBatchRequest(
                schema_version=1, kind="tts", locale="pt-BR", seed=1234, attempt=0, params={},
                items=[TTSItemIn(id=u["id"], text=u["dub_text"]) for u in units], voice=voice,
                out_dir=str(work / engine_id / "takes"), output_path=str(out),
            )  # fmt: skip
            rt.request(req.model_dump(mode="json"))
        finally:
            rt.shutdown()
        result = TTSBatchResult.model_validate_json(out.read_text("utf-8"))
        items += [(engine_id, k.id, Path(k.wav_path)) for k in result.items]
        print(f"{engine_id}: {len(result.items)} takes (load {result.load_s:.1f}s, "
              f"síntese {result.infer_s:.1f}s)")  # fmt: skip
    review = ctx.ws.root / "review"
    dest = review / f"tts-compare-{args.job_id}"
    n = 2
    while dest.exists():
        dest = review / f"tts-compare-{args.job_id}-{n}"
        n += 1
    sheet, key = make_listening_sheet(items, dest, seed=1234)
    print(f"planilha: {sheet}\ngabarito (não abra antes de ouvir): {key}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
