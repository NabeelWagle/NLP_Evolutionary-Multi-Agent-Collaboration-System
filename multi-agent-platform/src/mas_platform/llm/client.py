"""LLM API client adapter for chat completions against DeepSeek or HKGAI."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Protocol

from mas_platform.settings import Settings


class LLMError(RuntimeError):
    """The model call failed or returned a body this client cannot use."""


class ChatClient(Protocol):
    def chat(self, messages: list[dict]) -> str:
        """Return the assistant text for one chat completion."""


class HttpChatClient:
    """OpenAI-compatible chat client. DeepSeek and HKGAI both sit behind this."""

    def __init__(self, settings: Settings) -> None:
        if not settings.llm_api_key:
            raise RuntimeError(
                "No LLM API key. Copy multi-agent-platform/.env.example to .env and set LLM_API_KEY."
            )
        if not settings.llm_base_url:
            raise RuntimeError(
                "Set LLM_BASE_URL to the API root from the course handout."
            )
        if not settings.llm_model:
            raise RuntimeError("Set LLM_MODEL to the chat model from the course handout.")
        self.api_key = settings.llm_api_key
        self.base_url = settings.llm_base_url
        self.model = settings.llm_model
        self.timeout_s = settings.llm_timeout_s
        self.temperature = settings.llm_temperature
        self.max_tokens = settings.llm_max_tokens

    def chat(self, messages: list[dict]) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        request = urllib.request.Request(
            completions_url(self.base_url),
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise LLMError(f"LLM request failed: HTTP {exc.code} {detail}") from None
        except urllib.error.URLError as exc:
            raise LLMError(f"LLM request failed: {exc.reason}") from None

        try:
            data = json.loads(body)
            content = data["choices"][0]["message"]["content"]
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            raise LLMError("LLM response did not include message content") from None
        if not isinstance(content, str) or not content.strip():
            raise LLMError(
                "Model returned empty content. Check LLM_MODEL is a chat model such as deepseek-chat."
            )
        return content


class ScriptedChatClient:
    """Returns queued replies. Tests use this so the suite never calls the network."""

    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)
        self.calls: list[list[dict]] = []

    def chat(self, messages: list[dict]) -> str:
        self.calls.append(messages)
        if not self._replies:
            raise LLMError("no scripted replies left")
        return self._replies.pop(0)


def completions_url(base_url: str) -> str:
    root = base_url.rstrip("/")
    if root.endswith("/chat/completions"):
        return root
    return root + "/chat/completions"


def extract_json_object(text: str) -> dict:
    """Pull the first JSON object out of a model reply, fences included."""

    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            start = text.find("{", start + 1)
            continue
        if isinstance(value, dict):
            return value
        start = text.find("{", start + 1)
    raise ValueError("model output did not contain a JSON object")


def build_chat_client(settings: Settings) -> HttpChatClient:
    return HttpChatClient(settings)
