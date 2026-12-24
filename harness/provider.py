"""The model servers: the deployment's model, which every agent uses, and the reviewer's, each
named by the manager's settings (the user's choice, 2026-12-24: one model and one reviewer, and
no agent names either). Only OpenAI-compatible chat completions (vLLM) is built so far.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key_env: str | None = None


class ProviderError(RuntimeError):
    pass


class OpenAICompatible:
    def __init__(self, provider: Provider, client: httpx.AsyncClient):
        self.provider = provider
        self.client = client

    def _headers(self) -> dict[str, str]:
        key = os.environ.get(self.provider.api_key_env) if self.provider.api_key_env else None
        return {"authorization": f"Bearer {key}"} if key else {}

    async def chat(self, model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None, **options: Any) -> dict[str, Any]:
        """One chat completion: the reply's text, its thinking, its tool calls, and the usage."""
        body: dict[str, Any] = {"model": model, "messages": messages, **options}
        if tools:
            body["tools"] = tools
        try:
            response = await self.client.post(f"{self.provider.base_url}/chat/completions", json=body, headers=self._headers(), timeout=900)
        except httpx.HTTPError as error:
            raise ProviderError(f"{self.provider.name} couldn't be reached: {error.__class__.__name__}") from None
        if response.status_code != 200:
            raise ProviderError(f"{self.provider.name} refused the request ({response.status_code}): {response.text[:300]}")
        data = response.json()
        choice = data["choices"][0]
        message = choice.get("message") or {}
        calls = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            calls.append({"id": call.get("id") or f"call_{len(calls)}", "name": function.get("name", ""), "arguments": function.get("arguments") or "{}"})
        return {
            "content": message.get("content") or "",
            "reasoning": message.get("reasoning_content") or message.get("reasoning") or "",
            "tool_calls": calls,
            "finish_reason": choice.get("finish_reason"),
            "usage": data.get("usage") or {},
        }

    async def models(self) -> list[str]:
        response = await self.client.get(f"{self.provider.base_url}/models", headers=self._headers(), timeout=10)
        response.raise_for_status()
        return [model["id"] for model in response.json().get("data", [])]
