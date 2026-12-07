"""Choose the LLM implementation from settings (LLM_BACKEND)."""

from __future__ import annotations

from ..config import Settings
from .llm import AnthropicLLM, LLMClient, OfflineLLM


def make_llm(settings: Settings) -> LLMClient:
    if settings.llm_backend == "offline":
        return OfflineLLM()
    if settings.llm_backend == "ollama":
        from .ollama_llm import OllamaLLM

        return OllamaLLM.from_settings(settings)
    if settings.llm_backend == "gemini":
        from .gemini_llm import GeminiLLM  # imported only when used

        return GeminiLLM.from_settings(settings)
    return AnthropicLLM.from_settings(settings)
