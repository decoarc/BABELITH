"""M3 GPU smoke: one Hy-MT2 runtime load, N sentence units translated to PT-BR.

Run in YOUR terminal (GPU job; CLAUDE.md):

    uv run python scripts/m3/smoke_mt.py --model hy-mt2-7b --units 20 --lang zh

Units come from ``--sentences`` (a ``sentences.json`` artifact of a real job) or from a fixed
list of 5 EN/ZH lesson-like sentences, repeated. No download: weights must already be in
``%LOCALAPPDATA%/BABELITH/models``. Prints a JSON summary (no lesson text); exit 0 only if
every check passes.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from babelith.config.settings import ExecutionSettings
from babelith.engines.registry import load_registry
from babelith.engines.supervisor import EngineRuntime
from babelith.infrastructure.workspace import Workspace
from babelith.translate.units import SentencesDoc
from babelith.translate.validate import validate_unit

REPO = Path(__file__).resolve().parents[2]
USER_MODELS = Path(os.environ.get("LOCALAPPDATA", "")) / "BABELITH" / "models"
FIXED = {
    "zh": ["先画线稿，然后把明暗交界线找出来。", "这里我们用3个大的色块来表现色温的变化。",
           "不要一开始就画细节。", "立绘的时候要注意人物的比例。", "我们先做一个简单的故事版。"],
    "en": ["Start with a quick gesture drawing, about 30 seconds.",
           "Group your values into 3 big shapes first.", "Don't jump into details too early.",
           "Now we pick a warmer color temperature for the light.",
           "Let's sketch a simple storyboard for this scene."],
}  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="hy-mt2-7b")
    ap.add_argument("--units", type=int, default=20)
    ap.add_argument("--lang", choices=sorted(FIXED), default="zh")
    ap.add_argument("--sentences", type=Path, default=None)
    ap.add_argument("--prompt", choices=["default", "background"], default="default")
    args = ap.parse_args()
    src_locale = "zh-CN" if args.lang == "zh" else "en"
    if args.sentences is not None:
        doc = SentencesDoc.model_validate_json(args.sentences.read_text("utf-8"))
        src_locale = doc.locale
        texts = [u.text for u in doc.units][: args.units]
    else:
        base = FIXED[args.lang]
        texts = [base[i % len(base)] for i in range(args.units)]
    desc = load_registry(REPO / "config" / "engines.yaml")["hy_mt2"]
    spec = desc.models[args.model]
    ws = Workspace.open(Path(tempfile.mkdtemp(prefix="babelith-m3-smoke-")) / "ws")
    payload = {"model_path": str(USER_MODELS / spec.dir), "model_id": spec.model_id,
               "model_revision": spec.model_revision,
               "quantization": "nf4" if args.model == "hy-mt2-7b" else "none",
               "behavior": {}}  # fmt: skip
    settings = ExecutionSettings(engine_heartbeat_seconds=2, engine_stall_timeout_seconds=600)
    units = [{"id": f"sen_{i:05d}", "text": t, "context_before": texts[max(0, i - 2) : i],
              "context_after": texts[i + 1 : i + 2]} for i, t in enumerate(texts)]  # fmt: skip
    out = ws.tmp_dir / "smoke_translate.json"
    t0 = time.perf_counter()
    with EngineRuntime.start(desc, ws, settings, "wks_smoke_mt", payload, repo_root=REPO) as rt:
        ready = dict(rt.ready_payload)
        t1 = time.perf_counter()
        rt.request({"schema_version": 1, "kind": "translate", "source_locale": src_locale,
                    "target_locale": "pt-BR", "units": units, "glossary": [],
                    "params": {"batch_size": 8, "max_new_tokens": 512, "seed": 1234,
                               "prompt": args.prompt},
                    "attempt": 0, "output_path": str(out)})  # fmt: skip
        infer = time.perf_counter() - t1
    res = json.loads(out.read_text("utf-8"))
    got = {u["id"]: u["text"] for u in res["units"]}
    codes: dict[str, int] = {}
    retry = 0
    for u in units:
        v = validate_unit(str(u["text"]), got.get(str(u["id"])), src_locale, "pt-BR", None)
        retry += v.retry
        for c in v.codes:
            codes[c] = codes.get(c, 0) + 1
    summary = {
        "model": args.model, "units": len(units), "returned": len(got),
        "load_s": ready.get("load_s"), "vram_mb": ready.get("vram_mb"),
        "infer_s": round(infer, 2), "s_per_unit": round(infer / max(1, len(units)), 3),
        "wall_s": round(time.perf_counter() - t0, 1), "codes": codes,
        "output": str(out),
    }  # fmt: skip
    checks = {"all_ids_returned": set(got) == {u["id"] for u in units},
              "no_retry_needed_ratio_ge_0.9": retry <= 0.1 * len(units)}  # fmt: skip
    summary["checks"] = checks
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
