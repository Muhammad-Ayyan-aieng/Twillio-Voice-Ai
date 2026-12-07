"""LLM access behind a small interface, so tests and the text simulator can use a fake.

AnthropicLLM uses the official Anthropic Python SDK (async client):
- streaming text for the character (lowest time-to-first-token),
- structured outputs (output_config.format = json_schema) for the analyzer and evaluator,
- prompt caching on the stable system prompt,
- server-side refusal fallbacks on models that support them.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any, Protocol

import anthropic

log = logging.getLogger(__name__)

# Models that accept the server-side `fallbacks` parameter (beta). On a policy decline the
# API re-runs the request on a fallback model inside the same call. "default" routes by
# refusal category. Haiku 5.5 has no server-side fallback.
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(Exception):
    """Any failure to get a usable answer (network, API error, refusal, bad JSON)."""


class LLMRefusal(LLMError):
    """The model declined (stop_reason == "refusal")."""


class LLMClient(Protocol):
    def stream_text(
        self, *, model: str, effort: str, system: str, messages: list[dict[str, Any]], max_tokens: int
    ) -> AsyncIterator[str]: ...

    async def complete_json(
        self, *, model: str, effort: str, system: str, messages: list[dict[str, Any]],
        schema: dict[str, Any], max_tokens: int,
    ) -> dict[str, Any]: ...


def thinking_for_low_latency(model: str) -> dict[str, Any] | None:
    """Thinking setting for latency-critical calls (the live character voice).

    - Opus 5.5: thinking cannot be disabled (400); low effort keeps it short -> omit.
    - Sonnet 5.5: `disabled` is a 400; `between_tools` turns thinking off (effort <= high).
    - Haiku 5.5: `disabled` is accepted at effort <= high.
    Other models: leave the default.
    """
    if model == "claude-sonnet-5-5":
        return {"type": "between_tools"}
    if model == "claude-haiku-5-5":
        return {"type": "disabled"}
    return None


class OfflineLLM:
    """Free, deterministic stand-in for protocol tests and demos without API access.

    The caller always says one canned line; JSON calls fail, so the analyzer keeps its
    heuristic result and the evaluator uses its heuristic judge. Selected with LLM_BACKEND=offline.
    """

    LINE = "Please, please hurry, I don't know what to do!"

    async def stream_text(self, **_: Any) -> AsyncIterator[str]:
        for word in self.LINE.split():
            await asyncio.sleep(0.03)
            yield word + " "

    async def complete_json(self, **_: Any) -> dict[str, Any]:
        raise LLMError("offline backend has no JSON model")


class AnthropicLLM:
    def __init__(self, timeout_seconds: float = 20.0, max_retries: int = 1, api_key: str = ""):
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._api_key = api_key
        self._client_obj: anthropic.AsyncAnthropic | None = None

    @classmethod
    def from_settings(cls, settings: Any) -> "AnthropicLLM":
        return cls(timeout_seconds=settings.llm_timeout_seconds,
                   api_key=settings.anthropic_api_key.get_secret_value())

    @property
    def _client(self) -> anthropic.AsyncAnthropic:
        # Created on first use so the server starts without credentials (tests, health checks).
        # Credentials resolve from ANTHROPIC_API_KEY or an `ant auth login` profile.
        if self._client_obj is None:
            try:
                kwargs: dict[str, Any] = {"timeout": self._timeout, "max_retries": self._max_retries}
                if self._api_key:
                    kwargs["api_key"] = self._api_key
                self._client_obj = anthropic.AsyncAnthropic(**kwargs)
            except anthropic.AnthropicError as e:
                raise LLMError(f"cannot create Anthropic client (credentials?): {e}") from e
        return self._client_obj

    def _request(self, model: str, effort: str, system: str, messages: list[dict[str, Any]],
                 max_tokens: int, low_latency: bool) -> tuple[Any, dict[str, Any]]:
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            # Stable per scenario -> cacheable prefix. Volatile state goes in the messages.
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": messages,
            "output_config": {"effort": effort},
        }
        if low_latency and (thinking := thinking_for_low_latency(model)) is not None:
            kwargs["thinking"] = thinking
        if model in _FALLBACK_MODELS:
            kwargs["betas"] = [_FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
            return self._client.beta.messages, kwargs
        return self._client.messages, kwargs

    async def stream_text(
        self, *, model: str, effort: str, system: str, messages: list[dict[str, Any]], max_tokens: int
    ) -> AsyncIterator[str]:
        api, kwargs = self._request(model, effort, system, messages, max_tokens, low_latency=True)
        try:
            async with api.stream(**kwargs) as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
        except anthropic.APIStatusError as e:
            raise LLMError(f"API error {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError(f"connection error: {e}") from e
        if final.stop_reason == "refusal":
            raise LLMRefusal(str(getattr(final, "stop_details", None)))

    async def complete_json(
        self, *, model: str, effort: str, system: str, messages: list[dict[str, Any]],
        schema: dict[str, Any], max_tokens: int,
    ) -> dict[str, Any]:
        api, kwargs = self._request(model, effort, system, messages, max_tokens, low_latency=False)
        kwargs["output_config"] = {"effort": effort, "format": {"type": "json_schema", "schema": schema}}
        try:
            # Streaming avoids HTTP timeouts on long outputs; we only need the final message.
            async with api.stream(**kwargs) as stream:
                final = await stream.get_final_message()
        except anthropic.APIStatusError as e:
            raise LLMError(f"API error {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError(f"connection error: {e}") from e
        if final.stop_reason == "refusal":
            raise LLMRefusal(str(getattr(final, "stop_details", None)))
        if final.stop_reason == "max_tokens":
            raise LLMError("structured output truncated at max_tokens")
        text = next((b.text for b in final.content if b.type == "text"), "")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError(f"invalid JSON from model: {e}") from e
        if not isinstance(data, dict):
            raise LLMError("structured output was not a JSON object")
        return data
