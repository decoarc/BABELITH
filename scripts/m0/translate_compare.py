"""M0 translation comparison over the sentence units of an ASR run (spec §12.5 step 3).

uv run python scripts/m0/translate_compare.py --run ASR_RUN_ID \
    --glossary config/glossaries/digital-painting-en-zh-ptbr.yaml \
    --engines hy_mt2:hy-mt2-1.8b,hy_mt2:hy-mt2-7b:nf4,llm:qwen3.5-9b-q4km

Engine specs: ``hy_mt2:<model dir>[:nf4]`` (isolated Transformers runtime) or
``llm:<gguf dir>`` (llama-server on loopback). Writes ``translation_<engine>.json`` per engine,
a human review sheet and one record per engine.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from pathlib import Path
from typing import Any

from common import M0Context, measure_stage, run_stage, stage_dir
from llm_server import LlamaServer, free_port

from babelith.asr.schema import ASRResult
from babelith.bench.corpus import CorpusSample
from babelith.bench.records import RunRecord
from babelith.bench.sampler import ResourceSampler
from babelith.glossary import Glossary, load_glossary
from babelith.llm.client import LocalLLMClient
from babelith.quality.checks import check_translation
from babelith.text.sentences import SentenceInput, SentenceUnit, segment_sentences

REPO = Path(__file__).resolve().parents[2]
LLM_PROMPT = REPO / "config" / "prompts" / "translate_llm_v1.md"
NO_THINK = {"chat_template_kwargs": {"enable_thinking": False}}
_THINK = re.compile(r"<think>.*?</think>", re.S)


def slug(engine: str) -> str:
    return re.sub(r"[^\w.-]+", "_", engine)


def load_units(ctx: M0Context, run_id: str) -> tuple[dict[str, Any], list[SentenceUnit]]:
    out = ctx.out_dir(run_id)
    meta = json.loads((out / "run_meta.json").read_text("utf-8"))
    asr = ASRResult.model_validate_json((out / "asr.json").read_text("utf-8"))
    segs = [SentenceInput(f"seg_{i:05d}", s.start_ms, s.end_ms, s.text)
            for i, s in enumerate(asr.segments)]  # fmt: skip
    return meta, segment_sentences(segs, meta["locale"])


def translate_hy(
    ctx: M0Context, spec: str, units: list[SentenceUnit], meta: dict[str, Any],
    sample: CorpusSample, glossary: Glossary, run_id: str,
) -> tuple[dict[str, Any], RunRecord]:  # fmt: skip
    parts = spec.split(":")
    model = parts[1]
    quant = parts[2] if len(parts) > 2 else "none"
    model_dir = ctx.workspace / "models" / model
    rev = (model_dir / ".revision").read_text("utf-8").strip()
    request = {
        "model_path": str(model_dir),
        "model_id": model,
        "model_revision": rev,
        "source_locale": meta["locale"],
        "target_locale": "pt-BR",
        "units": [{"id": u.id, "text": u.text} for u in units],
        "glossary": [{"source": e.source, "preferred": e.preferred} for e in glossary.entries],
        "params": {"quantization": quant, "batch_size": 8, "seed": 1234},
    }
    return run_stage(
        ctx, "translate", "hy_mt2", "run_translate.py", request, sample, spec, rev,
        {"request_params": request["params"], "glossary": glossary.content_hash},
        run_id=run_id, duration_s=meta["duration_ms"] / 1000,
    )  # fmt: skip


def translate_llm(
    ctx: M0Context, spec: str, units: list[SentenceUnit], meta: dict[str, Any],
    sample: CorpusSample, glossary: Glossary, run_id: str,
) -> tuple[dict[str, Any], RunRecord]:  # fmt: skip
    gguf_dir = ctx.workspace / "models" / "gguf" / spec.split(":", 1)[1]
    gguf = next(gguf_dir.glob("*.gguf"))
    rev = (gguf_dir / ".revision").read_text("utf-8").strip()
    system = LLM_PROMPT.read_text("utf-8")
    log = stage_dir(ctx, run_id, "translate", spec) / "llama-server.log"

    def body(sampler: ResourceSampler) -> tuple[dict[str, Any], float]:
        start = time.perf_counter()
        port = free_port()
        with LlamaServer(gguf, log, port=port) as srv:
            sampler.attach_pid(srv.pid)
            client = LocalLLMClient(srv.base_url, gguf.stem, timeout_s=300)
            t0 = time.perf_counter()
            out_units: list[dict[str, str]] = []
            prev = ""
            for u in units:
                terms = [e for e in glossary.entries if e.source.lower() in u.text.lower()]
                terms_txt = "\n".join(f"{e.source} -> {e.preferred}" for e in terms) or "(nenhum)"
                user = (
                    f"CONTEXTO ANTERIOR (não traduzir): {prev or '(início)'}\n"
                    f"TERMOS:\n{terms_txt}\n<<<TEXTO\n{u.text}\nTEXTO>>>"
                )
                text = client.chat(
                    [{"role": "system", "content": system}, {"role": "user", "content": user}],
                    temperature=0.2, seed=1234, extra=NO_THINK,
                )  # fmt: skip
                out_units.append({"id": u.id, "translated_text": _THINK.sub("", text).strip()})
                prev = u.text
            infer_s = time.perf_counter() - t0
        return {
            "schema_version": 1,
            "engine_id": spec,
            "model_revision": rev,
            "prompt_template": "translate_llm_v1",
            "load_s": srv.load_s,
            "infer_s": infer_s,
            "units": out_units,
        }, time.perf_counter() - start

    return measure_stage(
        ctx, "translate", sample, spec, rev,
        {"prompt": "translate_llm_v1", "gguf": gguf.name, "glossary": glossary.content_hash},
        body, run_id=run_id, duration_s=meta["duration_ms"] / 1000,
    )  # fmt: skip


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="run_id de um asr_run")
    ap.add_argument("--glossary", required=True)
    ap.add_argument("--engines", required=True)
    a = ap.parse_args(argv)

    ctx = M0Context.load()
    meta, units = load_units(ctx, a.run)
    sample = ctx.corpus.get(meta["sample_id"])
    glossary = load_glossary(Path(a.glossary))
    out = ctx.out_dir(a.run)
    (out / "units.json").write_text(
        json.dumps([u.__dict__ for u in units], ensure_ascii=False, indent=1), "utf-8"
    )
    results: dict[str, dict[str, str]] = {}
    violations: dict[str, dict[str, list[str]]] = {}
    for spec in a.engines.split(","):
        fn = translate_llm if spec.startswith("llm:") else translate_hy
        output, record = fn(ctx, spec, units, meta, sample, glossary, a.run)
        got = [x["id"] for x in output["units"]]
        expected = [u.id for u in units]
        missing = sorted(set(expected) - set(got))
        extra = sorted(set(got) - set(expected))
        dup = len(got) - len(set(got))
        by_id = {x["id"]: x["translated_text"] for x in output["units"]}
        viol: dict[str, list[str]] = {}
        counts: dict[str, int] = {}
        for u in units:
            v = check_translation(u.text, by_id.get(u.id, ""), glossary)
            viol[u.id] = [f"{x.code}:{x.detail}" for x in v]
            for x in v:
                counts[x.code] = counts.get(x.code, 0) + 1
        empty = sum(1 for u in units if not by_id.get(u.id, "").strip())
        errors = list(record.errors)
        if missing or extra or dup:
            errors.append(f"COVERAGE: faltando={missing[:10]} extras={extra[:10]} duplicados={dup}")
        record = record.model_copy(
            update={
                "errors": errors,
                "metrics": {
                    "n_units": len(units),
                    "missing_ids": len(missing),
                    "extra_ids": len(extra),
                    "duplicate_ids": dup,
                    "empty_translations": empty,
                    "units_with_violations": sum(1 for v in viol.values() if v),
                    "violations_by_code": json.dumps(counts, sort_keys=True),
                    "infer_s": float(output.get("infer_s") or 0.0),
                },
            }
        )
        ctx.append(record)
        (out / f"translation_{slug(spec)}.json").write_text(
            json.dumps(
                {
                    "engine": spec,
                    "prompt_template": output.get("prompt_template"),
                    "locale": meta["locale"],
                    "units": [
                        {
                            **u.__dict__,
                            "translated_text": by_id.get(u.id, ""),
                            "violations": viol[u.id],
                        }  # fmt: skip
                        for u in units
                    ],
                },
                ensure_ascii=False,
                indent=1,
            ),
            "utf-8",
        )
        results[spec], violations[spec] = by_id, viol
        print(f"{spec}: rtf={record.rtf} vram={record.peak_vram_mb} viol={counts}")

    review = ctx.workspace / "m0" / "review" / f"translation_{a.run}.csv"
    review.parent.mkdir(parents=True, exist_ok=True)
    engines = list(results)
    with review.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "source", *engines, "violations", "nota_fidelidade", "erro_critico"])
        for u in units:
            vs = "; ".join(
                f"{e}: {','.join(violations[e][u.id])}" for e in engines if violations[e][u.id]
            )
            w.writerow([u.id, u.text, *(results[e].get(u.id, "") for e in engines), vs, "", ""])
    print(f"planilha de revisão: {review}")


if __name__ == "__main__":
    main()
