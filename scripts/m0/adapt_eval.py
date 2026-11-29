"""M0 speech-adaptation evaluation (spec §5.5.1, §12.5 step 4).

uv run python scripts/m0/adapt_eval.py --translation <run>/translation_<engine>.json \
    --llm qwen3.5-9b-q4km --rate 5.5 --glossary config/glossaries/...yaml

Budget per unit = window [start, next start) * 0.95. Units that fit pass through; the rest go
to the local LLM (prompt adaptation_v1), validated and retried up to 2 times with the reason.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import time
from pathlib import Path
from typing import Any

from common import M0Context, measure_stage, stage_dir
from llm_server import LlamaServer, free_port

from babelith.adaptation.budget import (
    budget_from_window,
    estimate_ms,
    needs_adaptation,
    target_syllables,
)
from babelith.adaptation.prompt import (
    PROMPT_VERSION,
    AdaptationItem,
    StructureError,
    build_adaptation_messages,
    parse_adaptation_response,
)
from babelith.bench.sampler import ResourceSampler
from babelith.glossary import Glossary, load_glossary
from babelith.llm.client import LocalLLMClient
from babelith.quality.checks import check_preservation

NO_THINK = {"chat_template_kwargs": {"enable_thinking": False}}
_THINK = re.compile(r"<think>.*?</think>", re.S)
TOLERANCE = 1.05
MAX_RETRIES = 2


def pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, max(0, round(q * (len(s) - 1))))]


def validate(
    translated: str, dub: str, budget_ms: int, rate: float, glossary: Glossary | None
) -> list[str]:
    problems = [f"{v.code}:{v.detail}" for v in check_preservation(translated, dub, glossary)]
    est = estimate_ms(dub, rate)
    if est > budget_ms * TOLERANCE:
        problems.append(f"LONGO_DEMAIS: {est} ms > {round(budget_ms * TOLERANCE)} ms")
    return problems


def adapt_one(
    client: LocalLLMClient, item: AdaptationItem, budget_ms: int, rate: float,
    glossary: Glossary | None,
) -> tuple[str, str, list[str], int]:  # fmt: skip
    """Returns (status, dub_text, problems, attempts)."""
    messages = build_adaptation_messages([item])
    problems: list[str] = []
    dub = item.translated_text
    for attempt in range(1 + MAX_RETRIES):
        raw = client.chat(
            messages, temperature=0.2, seed=1234 + attempt, json_mode=True, extra=NO_THINK
        )
        try:
            dub = parse_adaptation_response(_THINK.sub("", raw), [item.id])[item.id]
            problems = validate(item.translated_text, dub, budget_ms, rate, glossary)
        except StructureError as e:
            problems = [f"ESTRUTURA: {e}"]
        if not problems:
            return "adapted", dub, [], attempt + 1
        messages = [
            *messages,
            {"role": "assistant", "content": raw},
            {"role": "user", "content": "A resposta falhou na validação: " + "; ".join(problems)
             + ". Corrija e responda de novo só com o JSON."},
        ]  # fmt: skip
    return "failed_validation", dub, problems, 1 + MAX_RETRIES


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--translation", required=True)
    ap.add_argument("--llm", required=True, help="pasta em <ws>/models/gguf/")
    ap.add_argument("--rate", type=float, default=5.5)
    ap.add_argument("--glossary")
    ap.add_argument("--margin", type=float, default=0.95)
    a = ap.parse_args(argv)

    ctx = M0Context.load()
    tr_path = Path(a.translation)
    tr = json.loads(tr_path.read_text("utf-8"))
    run_dir = tr_path.parent
    run_id = run_dir.name
    meta = json.loads((run_dir / "run_meta.json").read_text("utf-8"))
    sample = ctx.corpus.get(meta["sample_id"])
    glossary = load_glossary(Path(a.glossary)) if a.glossary else None
    units: list[dict[str, Any]] = tr["units"]

    rows: list[dict[str, Any]] = []
    for i, u in enumerate(units):
        nxt = units[i + 1]["start_ms"] if i + 1 < len(units) else u["end_ms"] + 500
        window = max(1, nxt - u["start_ms"])
        budget = budget_from_window(window, a.margin)
        src_ms = max(1, u["end_ms"] - u["start_ms"])
        est = estimate_ms(u["translated_text"], a.rate)
        rows.append({**u, "window_ms": window, "budget_ms": budget, "est_ms": est,
                     "expansion": est / src_ms})  # fmt: skip

    gguf_dir = ctx.workspace / "models" / "gguf" / a.llm
    gguf = next(gguf_dir.glob("*.gguf"))
    rev = (gguf_dir / ".revision").read_text("utf-8").strip()
    engine_id = f"llm:{a.llm}"
    log = stage_dir(ctx, run_id, "adapt", engine_id) / "llama-server.log"

    def body(sampler: ResourceSampler) -> tuple[dict[str, Any], float]:
        start = time.perf_counter()
        with LlamaServer(gguf, log, port=free_port()) as srv:
            sampler.attach_pid(srv.pid)
            client = LocalLLMClient(srv.base_url, gguf.stem, timeout_s=300)
            for r in rows:
                if not r["translated_text"].strip() or not needs_adaptation(
                    r["translated_text"], r["budget_ms"], a.rate
                ):
                    r.update(adaptation_status="passthrough", dub_text=r["translated_text"],
                             problems=[], attempts=0)  # fmt: skip
                    continue
                terms = [
                    e.preferred for e in (glossary.entries if glossary else [])
                    if e.preferred.lower() in r["translated_text"].lower()
                ]  # fmt: skip
                item = AdaptationItem(
                    r["id"], r["text"], r["translated_text"],
                    target_syllables(r["budget_ms"], a.rate), terms,
                )  # fmt: skip
                status, dub, problems, attempts = adapt_one(
                    client, item, r["budget_ms"], a.rate, glossary
                )
                r.update(adaptation_status=status, dub_text=dub, problems=problems,
                         attempts=attempts)  # fmt: skip
        return {"load_s": srv.load_s}, time.perf_counter() - start

    _, record = measure_stage(
        ctx, "adapt", sample, engine_id, rev,
        {"prompt": PROMPT_VERSION, "rate": a.rate, "margin": a.margin, "gguf": gguf.name,
         "translation": tr["engine"]},
        body, run_id=run_id, duration_s=meta["duration_ms"] / 1000,
    )  # fmt: skip

    n = len(rows) or 1
    status = [r["adaptation_status"] for r in rows]
    adapted = [r for r in rows if r["adaptation_status"] == "adapted"]
    compression = [estimate_ms(r["dub_text"], a.rate) / max(1, r["est_ms"]) for r in adapted]
    expansion = [r["expansion"] for r in rows if r["translated_text"].strip()]
    metrics: dict[str, float | int | str | None] = {
        "n_units": len(rows),
        "pct_passthrough": status.count("passthrough") / n,
        "pct_adapted": status.count("adapted") / n,
        "pct_failed": status.count("failed_validation") / n,
        "compression_p50": pct(compression, 0.5),
        "compression_p10": pct(compression, 0.1),
        "expansion_p50": pct(expansion, 0.5),
        "expansion_p90": pct(expansion, 0.9),
        "mean_attempts_adapted": statistics.mean([r["attempts"] for r in adapted])
        if adapted
        else None,
    }
    reasons = dict(record.na_reasons)
    for k, v in metrics.items():
        if v is None:
            reasons[k] = "nenhuma unidade adaptada"
    record = record.model_copy(update={"metrics": metrics, "na_reasons": reasons})
    ctx.append(record)

    stem = tr_path.stem.replace("translation_", "")
    out = run_dir / f"adaptation_{stem}__{a.llm}.json"
    out.write_text(
        json.dumps({"translation": tr["engine"], "llm": engine_id, "prompt": PROMPT_VERSION,
                    "rate": a.rate, "units": rows}, ensure_ascii=False, indent=1),
        "utf-8",
    )  # fmt: skip
    review = ctx.workspace / "m0" / "review" / f"adaptation_{run_id}_{stem}__{a.llm}.csv"
    review.parent.mkdir(parents=True, exist_ok=True)
    with review.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            ["id", "status", "translated", "dub", "compressao", "violacoes", "perda_de_sentido"]
        )
        for r in rows:
            comp = estimate_ms(r["dub_text"], a.rate) / max(1, r["est_ms"])
            w.writerow([r["id"], r["adaptation_status"], r["translated_text"], r["dub_text"],
                        f"{comp:.2f}", "; ".join(r["problems"]), ""])  # fmt: skip
    print(json.dumps(metrics, ensure_ascii=False))
    print(f"adaptação: {out}\nplanilha: {review}")


if __name__ == "__main__":
    main()
