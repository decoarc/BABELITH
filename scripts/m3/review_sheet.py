"""Human review sheet of a job's translation (spec §13 M3: numbers and glossary reviewed).

    uv run python scripts/m3/review_sheet.py <job-id> [--workspace DIR]

Writes a UTF-8 CSV (with BOM, so Excel opens the accents correctly) to
<workspace>/review/<job>-revisao[-N].csv: one row per sentence, with the source, the
translation, the automatic codes and empty columns for the reviewer. Contains lesson text:
it stays in the local workspace, out of Git. Never overwrites.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

from babelith.application.context import open_context
from babelith.application.exports import write_group
from babelith.bench.m3_gate import collect_snapshot

COLUMNS = ["id", "inicio", "fim", "origem", "traducao", "status", "codigos",
           "fidelidade 1-5", "numeros ok (s/n)", "termos ok (s/n)", "comentario"]  # fmt: skip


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
        snap = collect_snapshot(s, ctx.ws, args.job_id)
    units = {u["id"]: u for u in snap["sentences"]}
    off = int(snap["offset_ms"])
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    for t in snap["translations"]:
        u = units[t["id"]]
        w.writerow([t["id"], _clock(u["start_ms"] + off), _clock(u["end_ms"] + off),
                    t["source_text"], t["translated_text"] or "", t["status"],
                    " ".join(t["codes"]), "", "", "", ""])  # fmt: skip
    data = buf.getvalue().encode("utf-8-sig")
    (path,) = write_group(ctx.ws.root / "review", f"{args.job_id}-revisao", [(".csv", data)])
    print(f"planilha de revisão: {path} ({len(snap['translations'])} unidades)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
