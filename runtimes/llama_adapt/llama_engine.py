"""Persistent speech-adaptation runtime over llama.cpp (spec §5.5.1, ADR 0006 §3).

Launcher ``core``: runs on the core interpreter (stdlib + httpx + the babelith package). ``load``
only checks the GGUF and the ``llama-server`` binary; the server starts on the first ``adapt``
request (a batch where every utterance fits never loads the LLM) and is killed (whole tree) on
shutdown. Loopback only. Error messages never contain lesson text.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
import rt_protocol  # noqa: E402

rt_protocol.isolate_channel()

from babelith.adaptation.prompt import (  # noqa: E402
    ADAPT_PROMPT_V2,
    ADAPT_PROMPT_V3,
    AdaptationItem,
    StructureError,
    build_adaptation_messages,
    build_single_messages,
    parse_adaptation_items,
    parse_single_answer,
    prompt_hash,
)
from babelith.llm.client import LocalLLMClient  # noqa: E402
from babelith.llm.server import LlamaServer, LlamaServerError, default_exe, free_port  # noqa: E402

Failure = rt_protocol.EngineFailure
ENGINE_ID = "llama_adapt"
# Answer cap: a healthy answer takes ~45 tokens per utterance. Without a cap a runaway model
# (thinking left on, repetition) fills the whole context, ~3 min per call, before failing.
ANSWER_TOKENS_PER_UNIT = 160
MIN_ANSWER_TOKENS = 512


def _write(out: Path, data: dict[str, Any]) -> None:
    tmp = out.with_name(out.name + ".partial")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out)


def adapt_batch(
    client: LocalLLMClient, payload: dict[str, Any], model_revision: str
) -> dict[str, Any]:
    """Adapts the batch; returns the ``AdaptBatchResult`` dict (also written).

    ``adaptation_v2``: one JSON call for the whole batch. ``adaptation_v3``: one plain-text call
    per utterance (a batch made the 9B model echo the translation; ADR 0006 amendment).
    """
    params: dict[str, Any] = dict(payload.get("params") or {})
    version = str(params.get("prompt") or ADAPT_PROMPT_V2)
    items = [
        AdaptationItem(
            id=str(u["id"]), source_text=str(u["source_text"]),
            translated_text=str(u["translated_text"]), target_syllables=int(u["target_syllables"]),
            glossary_terms=list(u.get("glossary_terms") or []),
            context_before=list(u.get("context_before") or []),
            context_after=list(u.get("context_after") or []), reasons=list(u.get("reasons") or []),
        )
        for u in payload["units"]
    ]  # fmt: skip
    seed = int(params.get("seed", 0)) + int(payload.get("attempt", 0))
    temperature = float(params.get("temperature", 0.2))
    no_think = {"chat_template_kwargs": {"enable_thinking": False}}
    t0 = time.perf_counter()
    units: list[dict[str, str]] = []
    error: str | None = None
    calls = 0
    if version == ADAPT_PROMPT_V3:
        for item in items:
            answer = client.complete(
                build_single_messages(item, version=version), temperature=temperature,
                seed=seed, extra=no_think, max_tokens=MIN_ANSWER_TOKENS,
            )  # fmt: skip
            calls += 1
            if answer.finish_reason == "length":
                error = "TRUNCATED"  # that utterance gets no answer; the others are kept
                continue
            units.append({"id": item.id, "dub_text": parse_single_answer(answer.content)})
    else:
        answer = client.complete(
            build_adaptation_messages(items, version=version), temperature=temperature,
            seed=seed, json_mode=True, extra=no_think,
            max_tokens=max(MIN_ANSWER_TOKENS, ANSWER_TOKENS_PER_UNIT * len(items)),
        )  # fmt: skip
        calls = 1
        if answer.finish_reason == "length":
            error = "TRUNCATED"  # a cut answer is never trusted, even when it happens to parse
        else:
            try:
                units = [
                    {"id": i, "dub_text": t} for i, t in parse_adaptation_items(answer.content)
                ]
            except StructureError as e:
                error = str(e).split(":")[0]  # the reason only: never the model's (lesson) text
    infer_s = time.perf_counter() - t0
    result: dict[str, Any] = {
        "schema_version": 1, "engine_id": ENGINE_ID, "model_id": client.model,
        "model_revision": model_revision, "prompt_hash": prompt_hash(version), "load_s": 0.0,
        "infer_s": round(infer_s, 3), "units": units, "structure_error": error, "calls": calls,
    }  # fmt: skip
    _write(Path(payload["output_path"]), result)
    return result


class LlamaAdaptEngine:
    def __init__(self) -> None:
        self.gguf: Path | None = None
        self.exe: Path = default_exe()
        self.ctx = 8192
        self.n_gpu_layers = 99
        self.model_id = ""
        self.model_revision = ""
        self.server: LlamaServer | None = None
        self.client: LocalLLMClient | None = None
        self.load_s = 0.0

    def load(self, payload: dict[str, Any]) -> dict[str, Any]:
        model_dir = Path(str(payload.get("model_path") or ""))
        ggufs = sorted(model_dir.glob("*.gguf")) if model_dir.is_dir() else []
        if not ggufs:
            raise Failure("MODEL_NOT_INSTALLED", f"GGUF ausente em {model_dir}")
        self.gguf = ggufs[0]
        self.exe = Path(str(payload.get("exe") or default_exe()))
        if not self.exe.is_file():
            raise Failure("ENGINE_INCOMPATIBLE", f"llama-server ausente: {self.exe}")
        self.ctx = int(payload.get("ctx") or 8192)
        self.n_gpu_layers = int(payload.get("n_gpu_layers") or 99)
        self.model_id = str(payload.get("model_id") or self.gguf.stem)
        self.model_revision = str(payload.get("model_revision") or "unknown")
        return {"engine_version": "b12847", "device": "cuda", "lazy": True}

    def _ensure_server(self) -> LocalLLMClient:
        if self.client is not None:
            return self.client
        assert self.gguf is not None
        logs = Path(os.environ.get("BABELITH_LOG_DIR") or self.gguf.parent)
        server = LlamaServer(
            self.gguf, logs / f"llama_adapt-{os.getpid()}.log", port=free_port(), exe=self.exe,
            ctx_size=self.ctx, n_gpu_layers=self.n_gpu_layers,
        )  # fmt: skip
        try:
            server.__enter__()
        except LlamaServerError as e:
            msg = str(e).splitlines()[0]
            code = "OOM" if "out of memory" in str(e).lower() else "ENGINE_INCOMPATIBLE"
            raise Failure(code, msg) from None
        self.server = server
        self.load_s = server.load_s or 0.0
        self.client = LocalLLMClient(server.base_url, self.model_id, timeout_s=600.0)
        return self.client

    def handle(
        self, payload: dict[str, Any], progress: Callable[[float, str], None]
    ) -> dict[str, Any]:
        if payload.get("kind") != "adapt":
            raise Failure("INVALID_INPUT", "llama_adapt só adapta")
        client = self._ensure_server()
        progress(0.0, "adaptando")
        result = adapt_batch(client, payload, self.model_revision)
        if self.load_s:
            result["load_s"], self.load_s = round(self.load_s, 3), 0.0
            _write(Path(payload["output_path"]), result)
        return {"output_path": payload["output_path"], "units": len(result["units"])}

    def close(self) -> None:
        if self.client is not None:
            self.client.close()
        if self.server is not None:
            self.server.stop()


if __name__ == "__main__":
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, signal.SIG_DFL)
    engine = LlamaAdaptEngine()
    try:
        code = rt_protocol.serve(engine)
    finally:
        engine.close()
    raise SystemExit(code)
