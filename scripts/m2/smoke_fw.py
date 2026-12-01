"""M2 GPU smoke: first N seconds of a corpus sample through the real pipeline.

Run in YOUR terminal (GPU job; CLAUDE.md):

    uv run python scripts/m2/smoke_fw.py --model large-v3 --seconds 120

Uses a temporary workspace whose ``models`` is a junction to the user workspace models (no
download, no copy). Prints a JSON summary; exit 0 only if every check passes.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from sqlalchemy import select

from babelith.application.context import open_context
from babelith.application.importing import import_media
from babelith.application.jobs import JobRequest, create_job, job_tasks
from babelith.application.worker import Worker
from babelith.domain.states import JobMode
from babelith.engines.registry import load_registry
from babelith.infrastructure.db.models import JobEvent, TaskAttempt

REPO = Path(__file__).resolve().parents[2]
USER_MODELS = Path(os.environ.get("LOCALAPPDATA", "")) / "BABELITH" / "models"
SAMPLES = {"en": REPO / "vids" / "01 Intro and Lineart.mp4",
           "zh": REPO / "vids" / "01..第一课线稿以及线稿的重要性_1.mp4"}  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="large-v3")
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--lang", choices=sorted(SAMPLES), default="en")
    args = ap.parse_args()
    root = Path(tempfile.mkdtemp(prefix="babelith-m2-smoke-"))
    ws_root = root / "ws"
    ws_root.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(ws_root / "models"), str(USER_MODELS)],
                   check=True, capture_output=True)  # fmt: skip
    clip = root / f"smoke_{args.lang}.mkv"
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-n", "-t", str(args.seconds),
                    "-i", str(SAMPLES[args.lang]), "-map", "0:a:0", "-c:a", "flac", str(clip)],
                   check=True)  # fmt: skip
    profiles = root / "profiles"
    profiles.mkdir()
    text = (REPO / "config" / "profiles" / "balanced.yaml").read_text("utf-8")
    (profiles / "balanced.yaml").write_text(
        text.replace("model: large-v3", f"model: {args.model}"), "utf-8"
    )
    ctx = open_context(ws_root, profiles_dir=profiles)
    with ctx.session() as s:
        mid = import_media(s, clip, recursive=False).items[0].media_id
        assert mid is not None
        locale = "en" if args.lang == "en" else "zh-CN"
        req = JobRequest(mid, locale, "pt-BR", JobMode.subtitles, "balanced", None)
        job = create_job(s, req, ctx.profiles_dir, load_registry(ctx.engines_path),
                         ctx.settings, models_root=ctx.ws.models_dir)[0]  # fmt: skip
        job_id = job.id
    t0 = time.perf_counter()
    Worker(ctx).run(until_idle=True)
    wall = time.perf_counter() - t0
    with ctx.session() as s:
        tasks = job_tasks(s, job_id)
        asr = [t for t in tasks if t.stage == "asr"]
        loads = s.scalars(select(JobEvent).where(JobEvent.event_type == "engine_loaded")).all()
        metrics = [
            json.loads(a.metrics_json)
            for t in asr
            for a in s.scalars(select(TaskAttempt).where(TaskAttempt.task_id == t.id))
        ]
        summary = {
            "workspace": str(ws_root), "job": job_id, "wall_s": round(wall, 1),
            "rtf_total": round(wall / args.seconds, 3),
            "tasks": {t.stage + ("@" + t.unit_key if t.unit_key != "full" else ""): t.state
                      for t in tasks},
            "asr_loads": [json.loads(e.payload_json) for e in loads],
            "chunk_metrics": metrics,
        }  # fmt: skip
    checks = {
        "all_asr_succeeded": bool(asr) and all(t.state == "succeeded" for t in asr),
        "one_load": len(summary["asr_loads"]) == 1,
        "rtf_chunk_below_0.2": all(m.get("rtf_chunk", 1) < 0.2 for m in metrics if m),
    }
    summary["checks"] = checks
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
