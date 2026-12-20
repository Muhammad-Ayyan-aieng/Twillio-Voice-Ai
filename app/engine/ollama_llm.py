"""Local models through Ollama (LLM_BACKEND=ollama). Free, private, runs on this machine.

Uses Ollama's native REST API (POST /api/chat) with httpx:
- streaming: newline-delimited JSON chunks {"message": {"content": ...}, "done": bool},
- structured output: "format": <JSON schema>,
- "think": false turns off qwen3's reasoning for speed,
- options.num_thread sets CPU threads (0 = let Ollama decide),
- options.repeat_penalty (spoken replies only; a penalty could break JSON output),
- keep_alive keeps the model loaded between calls.
`effort` is an Anthropic concept and is ignored here.

Caveat: on a CPU-only laptop, latency depends heavily on model size and threads; measure
with scripts/bench_threads.py and scripts/bench_ttft.py before using it on a phone call.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .llm import LLMError

log = logging.getLogger(__name__)


class OllamaLLM:
    def __init__(self, base_url: str = "http://127.0.0.1:11434", think: bool = False, num_thread: int = 0,
                 keep_alive: str = "30m", timeout_seconds: float = 60.0, repeat_penalty: float = 0.0):
        self._base = base_url.rstrip("/")
        self._repeat_penalty = repeat_penalty
        self._think = think
        self._num_thread = num_thread
        self._keep_alive = keep_alive
        # Local CPU inference can be slow on the first (cold) call: generous read timeout.
        self._timeout = httpx.Timeout(timeout_seconds, connect=5.0)
        # The judge runs after the call (nobody is waiting on the line) and reads a long
        # transcript on CPU: a 60 s limit timed out in testing, so allow 5 minutes.
        self._json_timeout = httpx.Timeout(300.0, connect=5.0)

    @classmethod
    def from_settings(cls, settings: Any) -> "OllamaLLM":
        return cls(base_url=settings.ollama_base_url, think=settings.ollama_think,
                   num_thread=settings.ollama_num_thread, keep_alive=settings.ollama_keep_alive,
                   timeout_seconds=max(60.0, settings.llm_timeout_seconds),
                   repeat_penalty=settings.ollama_repeat_penalty)

    def _body(self, model: str, system: str, messages: list[dict[str, Any]], max_tokens: int,
              stream: bool, fmt: dict[str, Any] | None = None) -> dict[str, Any]:
        options: dict[str, Any] = {"num_predict": max_tokens}
        if self._num_thread:
            options["num_thread"] = self._num_thread
        body: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "system", "content": system}]
            + [{"role": m["role"], "content": str(m["content"])} for m in messages],
            "stream": stream,
            "think": self._think,
            "keep_alive": self._keep_alive,
            "options": options,
        }
        if fmt is not None:
            body["format"] = fmt
        return body

    async def stream_text(
        self, *, model: str, effort: str, system: str, messages: list[dict[str, Any]], max_tokens: int
    ) -> AsyncIterator[str]:
        body = self._body(model, system, messages, max_tokens, stream=True)
        if self._repeat_penalty:
            body["options"]["repeat_penalty"] = self._repeat_penalty
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                async with client.stream("POST", f"{self._base}/api/chat", json=body) as resp:
                    if resp.status_code != 200:
                        detail = (await resp.aread()).decode(errors="replace")[:300]
                        raise LLMError(f"Ollama error {resp.status_code}: {detail}")
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        data = json.loads(line)
                        if "error" in data:
                            raise LLMError(f"Ollama error: {data['error']}")
                        text = (data.get("message") or {}).get("content", "")
                        if text:
                            yield text
                        if data.get("done"):
                            return
        except httpx.HTTPError as e:
            raise LLMError(f"Ollama connection error (is `ollama serve` running?): {e}") from e
        except json.JSONDecodeError as e:
            raise LLMError(f"bad stream line from Ollama: {e}") from e

    async def complete_json(
        self, *, model: str, effort: str, system: str, messages: list[dict[str, Any]],
        schema: dict[str, Any], max_tokens: int,
    ) -> dict[str, Any]:
        # Cap output: at ~15 tok/s on CPU, the evaluator's 8000-token budget would take ~9 min,
        # and small models under a JSON grammar can run on to the limit.
        body = self._body(model, system, messages, min(max_tokens, 1500), stream=False, fmt=schema)
        try:
            async with httpx.AsyncClient(timeout=self._json_timeout) as client:
                resp = await client.post(f"{self._base}/api/chat", json=body)
        except httpx.HTTPError as e:
            raise LLMError(f"Ollama connection error (is `ollama serve` running?): {e}") from e
        if resp.status_code != 200:
            raise LLMError(f"Ollama error {resp.status_code}: {resp.text[:300]}")
        payload = resp.json()
        if payload.get("done_reason") == "length":
            raise LLMError("structured output truncated at max_tokens")
        try:
            data = json.loads((payload.get("message") or {}).get("content", ""))
        except json.JSONDecodeError as e:
            raise LLMError(f"invalid JSON from Ollama: {e}") from e
        if not isinstance(data, dict):
            raise LLMError("structured output was not a JSON object")
        return data
