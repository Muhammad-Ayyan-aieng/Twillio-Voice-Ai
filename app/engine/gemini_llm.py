"""Google Gemini implementation of the LLMClient interface (LLM_BACKEND=gemini).

Uses the official `google-genai` SDK (verified against version 3.7.0):
- client.aio.models.generate_content_stream for the streamed caller voice,
- GenerateContentConfig(response_mime_type="application/json", response_json_schema=...)
  for the analyzer and evaluator,
- ThinkingConfig(thinking_level=...) to keep the live voice fast.

Messages arrive in the shared format ({"role": "user"|"assistant", "content": str}) and
are converted to Gemini contents (roles "user"/"model"). `effort` is an Anthropic concept
and is ignored here; thinking is controlled by GEMINI_THINKING_LEVEL.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from google import genai
from google.genai import errors, types

from .llm import LLMError, LLMRefusal

log = logging.getLogger(__name__)

_BLOCKED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}


def to_contents(messages: list[dict[str, Any]]) -> list[types.Content]:
    return [
        types.Content(role="model" if m["role"] == "assistant" else "user",
                      parts=[types.Part(text=str(m["content"]))])
        for m in messages
    ]


def _finish_reason(chunk: Any) -> str:
    try:
        reason = chunk.candidates[0].finish_reason
    except (AttributeError, IndexError, TypeError):
        return ""
    return getattr(reason, "name", str(reason or ""))


class GeminiLLM:
    def __init__(self, api_key: str, thinking_level: str = "minimal", timeout_seconds: float = 20.0):
        if not api_key:
            raise LLMError("GEMINI_API_KEY is not set (put it in .env)")
        self._client = genai.Client(
            api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_seconds * 1000))
        )
        self._thinking_level = thinking_level
        self._thinking_supported: dict[str, bool] = {}  # model -> accepts thinking_level

    @classmethod
    def from_settings(cls, settings: Any) -> "GeminiLLM":
        return cls(api_key=settings.gemini_api_key.get_secret_value(),
                   thinking_level=settings.gemini_thinking_level,
                   timeout_seconds=settings.llm_timeout_seconds)

    def _config(self, model: str, system: str, max_tokens: int, low_latency: bool, **extra: Any
                ) -> types.GenerateContentConfig:
        cfg: dict[str, Any] = {"system_instruction": system, "max_output_tokens": max_tokens, **extra}
        if low_latency and self._thinking_supported.get(model, True):
            cfg["thinking_config"] = types.ThinkingConfig(thinking_level=self._thinking_level.upper())
        return types.GenerateContentConfig(**cfg)

    async def stream_text(
        self, *, model: str, effort: str, system: str, messages: list[dict[str, Any]], max_tokens: int
    ) -> AsyncIterator[str]:
        contents = to_contents(messages)
        for attempt in range(2):
            config = self._config(model, system, max_tokens, low_latency=True)
            yielded = False
            reason = ""
            try:
                stream = await self._client.aio.models.generate_content_stream(
                    model=model, contents=contents, config=config
                )
                async for chunk in stream:
                    reason = _finish_reason(chunk) or reason
                    text = chunk.text
                    if text:
                        yielded = True
                        yield text
            except errors.ClientError as e:
                # Some models reject a thinking level: retry once without it and remember.
                if attempt == 0 and not yielded and "thinking" in str(e).lower():
                    log.warning("model %s rejected thinking_level; retrying without it", model)
                    self._thinking_supported[model] = False
                    continue
                raise LLMError(f"Gemini client error {e.code}: {e.message}") from e
            except errors.APIError as e:
                raise LLMError(f"Gemini API error {e.code}: {e.message}") from e
            except (OSError, TimeoutError) as e:
                raise LLMError(f"Gemini connection error: {e}") from e
            if reason in _BLOCKED and not yielded:
                raise LLMRefusal(f"Gemini blocked the reply ({reason})")
            return

    async def complete_json(
        self, *, model: str, effort: str, system: str, messages: list[dict[str, Any]],
        schema: dict[str, Any], max_tokens: int,
    ) -> dict[str, Any]:
        config = self._config(model, system, max_tokens, low_latency=False,
                              response_mime_type="application/json", response_json_schema=schema)
        try:
            resp = await self._client.aio.models.generate_content(
                model=model, contents=to_contents(messages), config=config
            )
        except errors.APIError as e:
            raise LLMError(f"Gemini API error {e.code}: {e.message}") from e
        except (OSError, TimeoutError) as e:
            raise LLMError(f"Gemini connection error: {e}") from e
        reason = _finish_reason(resp)
        if reason in _BLOCKED:
            raise LLMRefusal(f"Gemini blocked the reply ({reason})")
        if reason == "MAX_TOKENS":
            raise LLMError("structured output truncated at max_tokens")
        try:
            data = json.loads(resp.text or "")
        except json.JSONDecodeError as e:
            raise LLMError(f"invalid JSON from Gemini: {e}") from e
        if not isinstance(data, dict):
            raise LLMError("structured output was not a JSON object")
        return data
