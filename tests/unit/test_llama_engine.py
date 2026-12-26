import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from babelith.llm.client import LocalLLMClient, NonLoopbackURLError

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def mod() -> Any:
    path = REPO / "runtimes" / "llama_adapt" / "llama_engine.py"
    spec = importlib.util.spec_from_file_location("llama_engine_mod", path)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    sys.modules["llama_engine_mod"] = m
    spec.loader.exec_module(m)
    return m


def _payload(tmp: Path, attempt: int = 0) -> dict[str, Any]:
    return {
        "schema_version": 1, "kind": "adapt", "target_locale": "pt-BR", "attempt": attempt,
        "params": {"prompt": "adaptation_v2", "temperature": 0.2, "seed": 1234},
        "output_path": str(tmp / "out.json"),
        "units": [{"id": "u1", "source_text": "先看大形", "translated_text": "Observe primeiro.",
                   "target_syllables": 5, "glossary_terms": [], "reasons": ["NUMBERS"]}],
    }  # fmt: skip


def _client(answer: str, seen: list[dict[str, Any]], finish: str = "stop") -> LocalLLMClient:
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(json.loads(req.content))
        choice = {"message": {"content": answer}, "finish_reason": finish}
        return httpx.Response(200, json={"choices": [choice]})

    return LocalLLMClient("http://127.0.0.1:9", "m", transport=httpx.MockTransport(handler))


def test_request_maps_to_delimited_json_chat(mod: Any, tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []
    answer = '```json\n{"items":[{"id":"u1","dub_text":"Veja antes."}]}\n```'
    result = mod.adapt_batch(_client(answer, seen), _payload(tmp_path, attempt=2), "m-rev")
    body = seen[0]
    assert body["response_format"] == {"type": "json_object"} and body["seed"] == 1236
    assert body["temperature"] == 0.2
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["messages"][0]["role"] == "system" and "<<<DATA" in body["messages"][1]["content"]
    assert '"reasons"' in body["messages"][1]["content"]
    assert result["units"] == [{"id": "u1", "dub_text": "Veja antes."}]
    assert result["structure_error"] is None and result["calls"] == 1
    assert result["engine_id"] == "llama_adapt" and len(result["prompt_hash"]) == 64


def test_non_json_answer_is_a_structure_error_without_lesson_text(mod: Any, tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []
    result = mod.adapt_batch(_client("Observe primeiro, claro!", seen), _payload(tmp_path), "r")
    assert result["units"] == [] and result["structure_error"]
    assert "Observe" not in result["structure_error"]


def test_thinking_block_is_ignored(mod: Any, tmp_path: Path) -> None:
    answer = '<think>pensando…</think>{"items":[{"id":"u1","dub_text":"Veja."}]}'
    result = mod.adapt_batch(_client(answer, []), _payload(tmp_path), "r")
    assert result["units"] == [{"id": "u1", "dub_text": "Veja."}]


def test_non_loopback_url_refused() -> None:
    with pytest.raises(NonLoopbackURLError):
        LocalLLMClient("http://10.0.0.2:8080", "m")


def test_load_finds_gguf_without_starting_the_server(mod: Any, tmp_path: Path) -> None:
    (tmp_path / "m.gguf").write_bytes(b"GGUF")
    eng = mod.LlamaAdaptEngine()
    exe = tmp_path / "llama-server.exe"
    exe.write_bytes(b"")
    meta = eng.load({"model_path": str(tmp_path), "model_id": "q", "model_revision": "r",
                     "ctx": 4096, "n_gpu_layers": 10, "exe": str(exe)})  # fmt: skip
    assert meta["lazy"] is True and eng.server is None
    assert eng.gguf == tmp_path / "m.gguf"
    with pytest.raises(mod.rt_protocol.EngineFailure):
        mod.LlamaAdaptEngine().load({"model_path": str(tmp_path / "vazio"), "exe": str(exe)})


def test_answer_is_capped_by_batch_size(mod: Any, tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []
    one = _payload(tmp_path)
    many = {**one, "units": [{**one["units"][0], "id": f"u{i}"} for i in range(40)]}
    mod.adapt_batch(_client('{"items":[]}', seen), one, "r")
    mod.adapt_batch(_client('{"items":[]}', seen), many, "r")
    assert seen[0]["max_tokens"] == mod.MIN_ANSWER_TOKENS
    assert seen[1]["max_tokens"] == 40 * mod.ANSWER_TOKENS_PER_UNIT


def test_answer_cut_by_the_cap_is_truncated_not_parsed(mod: Any, tmp_path: Path) -> None:
    answer = '{"items":[{"id":"u1","dub_text":"Veja."}]}'  # parseable, but the model was cut off
    result = mod.adapt_batch(_client(answer, [], finish="length"), _payload(tmp_path), "r")
    assert result["units"] == [] and result["structure_error"] == "TRUNCATED"


def _v3(tmp: Path, n: int) -> dict[str, Any]:
    p = _payload(tmp)
    p["params"] = {**p["params"], "prompt": "adaptation_v3"}
    p["units"] = [{**p["units"][0], "id": f"u{i}"} for i in range(n)]
    return p


def test_v3_makes_one_plain_call_per_utterance(mod: Any, tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []
    result = mod.adapt_batch(_client(" Veja antes. ", seen), _v3(tmp_path, 3), "r")
    assert len(seen) == 3 and result["calls"] == 3
    assert all("response_format" not in b and len(b["messages"]) == 1 for b in seen)
    assert all(b["max_tokens"] == mod.MIN_ANSWER_TOKENS for b in seen)
    assert all(b["chat_template_kwargs"] == {"enable_thinking": False} for b in seen)
    assert result["units"] == [{"id": f"u{i}", "dub_text": "Veja antes."} for i in range(3)]
    assert result["structure_error"] is None


def test_v3_cut_answer_drops_only_that_utterance(mod: Any, tmp_path: Path) -> None:
    answers = iter([("Veja.", "stop"), ("Veja antes de", "length"), ("Olhe.", "stop")])

    def handler(req: httpx.Request) -> httpx.Response:
        text, finish = next(answers)
        choice = {"message": {"content": text}, "finish_reason": finish}
        return httpx.Response(200, json={"choices": [choice]})

    client = LocalLLMClient("http://127.0.0.1:9", "m", transport=httpx.MockTransport(handler))
    result = mod.adapt_batch(client, _v3(tmp_path, 3), "r")
    assert [u["id"] for u in result["units"]] == ["u0", "u2"]
    assert result["structure_error"] == "TRUNCATED"
