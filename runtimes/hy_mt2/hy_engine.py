"""Persistent Hy-MT2 translation runtime (spec §5.3, §6.3, ADR 0005).

Loads tokenizer + model once (``trust_remote_code=False``: the model config has no
``auto_map``; nf4 via bitsandbytes when ``quantization == "nf4"``), then serves ``translate``
requests (one batch of sentence units, model-card prompts, card sampling with
``seed + attempt``) over the JSONL protocol until ``shutdown``.
Error messages never contain lesson text.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rt_protocol  # noqa: E402

rt_protocol.isolate_channel()  # before any AI import: libraries may print to stdout

import hy_core  # noqa: E402
import torch  # noqa: E402
import transformers  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402

Failure = rt_protocol.EngineFailure
DEVICE = "cuda:0"


def _write(out: Path, data: dict[str, Any]) -> None:
    tmp = out.with_name(out.name + ".partial")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out)


class HyMT2Engine:
    def __init__(self) -> None:
        self.tok: Any = None
        self.model: Any = None
        self.meta: dict[str, Any] = {}

    def load(self, payload: dict[str, Any]) -> dict[str, Any]:
        model_path = str(payload.get("model_path") or "")
        if not model_path or not (Path(model_path) / "config.json").is_file():
            raise Failure("MODEL_NOT_INSTALLED", f"pesos ausentes em {model_path or '<vazio>'}")
        if not torch.cuda.is_available():
            raise Failure("ENGINE_INCOMPATIBLE", "CUDA indisponível para o Hy-MT2")
        quant = str(payload.get("quantization") or "none")
        t0 = time.perf_counter()
        try:
            tok = AutoTokenizer.from_pretrained(model_path, trust_remote_code=False)
            tok.padding_side = "left"
            if tok.pad_token is None:
                tok.pad_token = tok.eos_token
            kwargs: dict[str, Any] = {"device_map": DEVICE, "trust_remote_code": False}
            if quant == "nf4":
                from transformers import BitsAndBytesConfig

                kwargs["quantization_config"] = BitsAndBytesConfig(
                    load_in_4bit=True, bnb_4bit_quant_type="nf4",
                    bnb_4bit_compute_dtype=torch.bfloat16,
                )  # fmt: skip
            else:
                kwargs["dtype"] = torch.bfloat16
            model = AutoModelForCausalLM.from_pretrained(model_path, **kwargs)
            model.eval()
        except Exception as e:  # noqa: BLE001 - classify for the supervisor
            if hy_core.is_oom(e):
                raise Failure("OOM", "sem memória ao carregar o modelo") from e
            raise Failure("ENGINE_INCOMPATIBLE", f"falha ao carregar o modelo: {e}") from e
        self.tok, self.model = tok, model
        self.meta = {
            "engine_version": transformers.__version__,
            "model_id": payload.get("model_id"),
            "model_revision": payload.get("model_revision"),
            "device": DEVICE,
            "quantization": quant,
            "load_s": round(time.perf_counter() - t0, 3),
            "vram_mb": round(torch.cuda.max_memory_allocated() / 2**20),
        }
        return dict(self.meta)

    def handle(
        self, payload: dict[str, Any], progress: Callable[[float, str], None]
    ) -> dict[str, Any]:
        if payload.get("kind") != "translate":
            raise Failure("INVALID_INPUT", f"pedido não suportado: {payload.get('kind')!r}")
        try:
            return self._translate(payload, progress)
        except Failure:
            raise
        except Exception as e:  # noqa: BLE001
            if hy_core.is_oom(e):
                torch.cuda.empty_cache()
                raise Failure("OOM", "CUDA sem memória durante a tradução") from e
            raise Failure("UNKNOWN", f"{type(e).__name__} na inferência") from e

    def _translate(
        self, payload: dict[str, Any], progress: Callable[[float, str], None]
    ) -> dict[str, Any]:
        params: dict[str, Any] = dict(payload.get("params") or {})
        template = str(params.get("prompt", "default"))
        batch_size = max(1, int(params.get("batch_size", 8)))
        max_new_tokens = int(params.get("max_new_tokens", 512))
        seed = int(params.get("seed", 1234)) + int(payload.get("attempt", 0))
        sampling = hy_core.sampling(params)
        src, tgt = str(payload["source_locale"]), str(payload["target_locale"])
        glossary: list[dict[str, str]] = list(payload.get("glossary") or [])
        units: list[dict[str, Any]] = list(payload["units"])
        out_units: list[dict[str, str]] = []
        torch.manual_seed(seed)
        t0 = time.perf_counter()
        for i in range(0, len(units), batch_size):
            batch = units[i : i + batch_size]
            prompts = [
                self.tok.apply_chat_template(
                    [{"role": "user", "content": hy_core.build_prompt(
                        u["text"], src, tgt, glossary, template,
                        u.get("context_before") or (), u.get("context_after") or (),
                    )}],
                    add_generation_prompt=True, tokenize=False,
                )
                for u in batch
            ]  # fmt: skip
            enc = self.tok(prompts, return_tensors="pt", padding=True, add_special_tokens=False)
            enc = enc.to(DEVICE)
            with torch.no_grad():
                gen = self.model.generate(
                    **enc, max_new_tokens=max_new_tokens, do_sample=True,
                    pad_token_id=self.tok.pad_token_id, **sampling,
                )  # fmt: skip
            width = enc["input_ids"].shape[1]
            for u, row in zip(batch, gen, strict=True):
                text = self.tok.decode(row[width:], skip_special_tokens=True)
                out_units.append({"id": str(u["id"]), "text": hy_core.clean_output(text)})
            progress(min(1.0, (i + len(batch)) / max(1, len(units))), "translate")
        out = Path(payload["output_path"])
        _write(out, {
            "schema_version": 1, "engine_id": "hy_mt2",
            "model_id": str(self.meta.get("model_id") or ""),
            "model_revision": str(self.meta.get("model_revision") or ""),
            "prompt_template": f"hy_mt2_card:{hy_core.prompt_lang(src)}_{template}+terminology",
            "load_s": float(self.meta.get("load_s") or 0.0),
            "infer_s": round(time.perf_counter() - t0, 3), "units": out_units,
        })  # fmt: skip
        return {"output_path": str(out), "units": len(out_units)}


if __name__ == "__main__":
    raise SystemExit(rt_protocol.serve(HyMT2Engine()))
