"""Shared fixtures. All tests run offline: the LLM is a scripted fake."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.engine.llm import LLMError
from app.engine.scenario import ScenarioLibrary

ROOT = Path(__file__).resolve().parent.parent


class FakeLLM:
    """Scripted LLM. Records every call so tests can inspect prompts."""

    def __init__(self, replies: list[str] | None = None, json_reply: dict[str, Any] | None = None,
                 chunk_delay: float = 0.0, fail_stream: bool = False, fail_json: bool = False):
        self.replies = list(replies or ["Please hurry, help us!"])
        self.json_reply = json_reply
        self.chunk_delay = chunk_delay
        self.fail_stream = fail_stream
        self.fail_json = fail_json
        self.stream_calls: list[dict[str, Any]] = []
        self.json_calls: list[dict[str, Any]] = []

    async def stream_text(self, *, model: str, effort: str, system: str,
                          messages: list[dict[str, Any]], max_tokens: int) -> AsyncIterator[str]:
        self.stream_calls.append({"model": model, "system": system, "messages": list(messages)})
        if self.fail_stream:
            raise LLMError("scripted failure")
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        for word in reply.split(" "):
            if self.chunk_delay:
                await asyncio.sleep(self.chunk_delay)
            yield word + " "

    async def complete_json(self, *, model: str, effort: str, system: str, messages: list[dict[str, Any]],
                            schema: dict[str, Any], max_tokens: int) -> dict[str, Any]:
        self.json_calls.append({"model": model, "system": system, "messages": messages, "schema": schema})
        if self.fail_json or self.json_reply is None:
            raise LLMError("scripted json failure")
        return self.json_reply


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        public_base_url="https://drill.example.com",
        app_secret="test-secret",
        validate_twilio_signature=False,
        twilio_auth_token="test-auth-token",
        analyzer_mode="heuristic",
        database_path=":memory:",
        scenarios_dir=str(ROOT / "scenarios"),
        silence_nudge_seconds=5.0,
        max_call_seconds=240,
    )


@pytest.fixture
def library(settings: Settings) -> ScenarioLibrary:
    return ScenarioLibrary.load_dir(settings.scenarios_dir)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()
