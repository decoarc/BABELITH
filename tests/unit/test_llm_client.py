import json

import httpx
import pytest

from babelith.llm.client import LocalLLMClient, NonLoopbackURLError


def test_rejects_non_loopback():
    with pytest.raises(NonLoopbackURLError):
        LocalLLMClient("http://192.168.0.10:8080", "m")
    with pytest.raises(NonLoopbackURLError):
        LocalLLMClient("https://api.example.com", "m")
    with pytest.raises(NonLoopbackURLError):
        LocalLLMClient("http://127.0.0.1.evil.com:8080", "m")


def test_accepts_loopback_forms():
    for url in ("http://127.0.0.1:8080", "http://localhost:8080/", "http://[::1]:8080"):
        LocalLLMClient(url, "m")


def test_chat_sends_seed_and_json_mode():
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"a":1}'}}]})

    c = LocalLLMClient("http://127.0.0.1:8080", "m", transport=httpx.MockTransport(handler))
    assert c.chat([{"role": "user", "content": "x"}], seed=7, json_mode=True) == '{"a":1}'
    assert seen["seed"] == 7 and seen["response_format"] == {"type": "json_object"}
    assert seen["url"] == "http://127.0.0.1:8080/v1/chat/completions" and seen["model"] == "m"


def test_chat_without_seed_or_json_mode_omits_fields():
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    c = LocalLLMClient("http://localhost:8080", "m", transport=httpx.MockTransport(handler))
    assert c.chat([{"role": "user", "content": "x"}]) == "ok"
    assert "seed" not in seen and "response_format" not in seen and seen["temperature"] == 0.2


def test_http_error_raises():
    c = LocalLLMClient(
        "http://127.0.0.1:8080",
        "m",
        transport=httpx.MockTransport(lambda r: httpx.Response(500, text="boom")),
    )
    with pytest.raises(httpx.HTTPStatusError):
        c.chat([{"role": "user", "content": "x"}])


def test_chat_merges_extra_body():
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    c = LocalLLMClient("http://127.0.0.1:8080", "m", transport=httpx.MockTransport(handler))
    c.chat(
        [{"role": "user", "content": "x"}],
        extra={"chat_template_kwargs": {"enable_thinking": False}},
    )
    assert seen["chat_template_kwargs"] == {"enable_thinking": False}


def test_complete_sends_max_tokens_and_returns_finish_reason():
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content))
        choice = {"message": {"content": '{"it'}, "finish_reason": "length"}
        return httpx.Response(200, json={"choices": [choice]})

    c = LocalLLMClient("http://127.0.0.1:8080", "m", transport=httpx.MockTransport(handler))
    res = c.complete([{"role": "user", "content": "x"}], max_tokens=64)
    assert seen["max_tokens"] == 64
    assert res.content == '{"it' and res.finish_reason == "length"


def test_chat_omits_max_tokens_by_default():
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    c = LocalLLMClient("http://127.0.0.1:8080", "m", transport=httpx.MockTransport(handler))
    assert c.chat([{"role": "user", "content": "x"}]) == "ok"
    assert "max_tokens" not in seen
