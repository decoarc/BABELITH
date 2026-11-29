"""Recompute hallucination flags for existing ASR runs (after detector changes).

uv run python scripts/m0/asr_reflag.py RUN_ID [RUN_ID ...]
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from common import M0Context

from babelith.asr.hallucination import flag_segments, load_phantom_phrases
from babelith.asr.schema import ASRResult

REPO = Path(__file__).resolve().parents[2]


def main(argv: list[str]) -> None:
    ctx = M0Context.load()
    phantoms = load_phantom_phrases(REPO / "config" / "asr" / "phantom_phrases.yaml")
    for run_id in argv:
        d = ctx.out_dir(run_id)
        meta = json.loads((d / "run_meta.json").read_text("utf-8"))
        asr = ASRResult.model_validate_json((d / "asr.json").read_text("utf-8"))
        flags = flag_segments(asr.segments, meta["locale"], phantoms)
        counts = Counter(f.value for fl in flags.values() for f in fl)
        flagged_ms = sum(asr.segments[i].end_ms - asr.segments[i].start_ms for i in flags)
        (d / "flags.json").write_text(
            json.dumps({str(k): [f.value for f in v] for k, v in flags.items()}, indent=2), "utf-8"
        )
        summary = {
            "run_id": run_id,
            "segments": len(asr.segments),
            "flagged_segments": len(flags),
            "flagged_minutes": round(flagged_ms / 60000, 1),
            "by_type": dict(counts),
        }
        print(json.dumps(summary))


if __name__ == "__main__":
    main(sys.argv[1:])
