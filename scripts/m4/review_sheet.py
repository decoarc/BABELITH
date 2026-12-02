"""Human review sheet of a job's dubbing text (spec §13 M4: meaning and rules reviewed).

    uv run python scripts/m4/review_sheet.py <job-id> [--workspace DIR]

Writes a UTF-8 CSV (with BOM, so Excel opens the accents correctly) to
<workspace>/review/<job>-dublagem[-N].csv: one row per utterance with the source, the faithful
translation, the dubbed text, the adaptation status and compression, plus empty columns for
the reviewer. Contains lesson text: it stays in the local workspace, out of Git. Never
overwrites.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

from babelith.application.context import open_context
from babelith.application.edits import job_utterances
from babelith.application.exports import write_group
from babelith.application.jobs import get_job
from babelith.bench.m4_gate import collect_snapshot

COLUMNS = ["id", "inicio", "original", "traducao", "dublagem", "status", "compressao",
           "sentido ok (s/n)", "regras ok (s/n)", "comentario"]  # fmt: skip


def _clock(ms: int) -> str:
    s, milli = divmod(ms, 1000)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}.{milli:03d}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("job_id")
    ap.add_argument("--workspace", type=Path, default=None)
    args = ap.parse_args()
    ctx = open_context(args.workspace)
    with ctx.session() as s:
        doc = job_utterances(s, ctx.ws, get_job(s, args.job_id))
        snap = collect_snapshot(s, ctx.ws, args.job_id)
    dubs = {u["id"]: u for u in snap["units"]}
    off = doc.timeline_offset_ms
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    for u in doc.utterances:
        d = dubs.get(u.id, {})
        comp = f"{d['compression']:.2f}" if "compression" in d else ""
        row = [u.id, _clock(u.start_ms + off), u.source_text, u.translated_text]
        row += [d.get("dub_text", ""), d.get("adaptation_status", ""), comp, "", "", ""]
        w.writerow(row)
    data = buf.getvalue().encode("utf-8-sig")
    (path,) = write_group(ctx.ws.root / "review", f"{args.job_id}-dublagem", [(".csv", data)])
    print(f"planilha de revisão: {path} ({len(doc.utterances)} falas)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
