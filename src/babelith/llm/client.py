"""Minimal client for a local OpenAI-compatible server (llama.cpp ``llama-server``).

Only loopback hosts are accepted: no remote or paid service can be reached through it.
"""

from dataclasses import dataclass
from typing import Any, cast
from urllib.parse import urlsplit

import httpx

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class NonLoopbackURLError(ValueError):
    pass


@dataclass(frozen=True)
class ChatResult:
    content: str
    finish_reason: str | None  # "length" when max_tokens (or the context) cut the answer


class LocalLLMClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_s: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        parts = urlsplit(base_url)
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or host not in LOOPBACK_HOSTS:
            raise NonLoopbackURLError(f"somente loopback é permitido, recebido {base_url!r}")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._http = httpx.Client(timeout=timeout_s, transport=transport, trust_env=False)

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        seed: int | None = None,
        json_mode: bool = False,
        extra: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> str:
        return self.complete(messages, temperature, seed, json_mode, extra, max_tokens).content

    def complete(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        seed: int | None = None,
        json_mode: bool = False,
        extra: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> ChatResult:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if seed is not None:
            body["seed"] = seed
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if extra:
            body.update(extra)
        resp = self._http.post(f"{self.base_url}/v1/chat/completions", json=body)
        resp.raise_for_status()
        data = cast(dict[str, Any], resp.json())
        choice = cast(dict[str, Any], data["choices"][0])
        reason = choice.get("finish_reason")
        return ChatResult(str(choice["message"]["content"]), str(reason) if reason else None)

    def close(self) -> None:
        self._http.close()
