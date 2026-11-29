"""Blind listening sheet from a tts_compare run: same utterances from every engine, shuffled.

uv run python scripts/m0/listening_sheet.py --run RUN_ID --engines omnivoice,qwen3_tts --n 20
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from common import M0Context

from babelith.audio.qa import make_listening_sheet


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--engines", default="omnivoice,qwen3_tts")
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=2026)
    a = ap.parse_args(argv)

    ctx = M0Context.load()
    run_dir = ctx.out_dir(a.run)
    engines = a.engines.split(",")
    per_engine = {
        e: {i["id"] for i in json.loads((run_dir / f"tts_{e}.json").read_text("utf-8"))["items"]}
        for e in engines
    }
    common_ids = sorted(set.intersection(*per_engine.values()))[: a.n]
    items = [(e, uid, run_dir / f"tts_{e}" / f"{uid}.wav") for e in engines for uid in common_ids]
    out = ctx.workspace / "m0" / "review" / f"listening_{a.run}"
    sheet, key = make_listening_sheet(items, out, a.seed)
    print(f"planilha: {sheet}\nchave (não abrir antes de ouvir): {key}\náudios: {out / 'audio'}")
    print(f"sequência longa: {[str(Path(run_dir / f'tts_{e}_long_seq.wav')) for e in engines]}")


if __name__ == "__main__":
    main()
