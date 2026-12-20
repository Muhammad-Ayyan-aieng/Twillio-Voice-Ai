"""Application settings, loaded from environment variables or a local .env file.

Every tunable lives here so behaviour can change without code edits. See .env.example
for the documented list.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- Server ---
    public_base_url: str = "http://localhost:8000"
    app_secret: str = "dev-only-change-me"
    validate_twilio_signature: bool = True
    log_level: str = "INFO"

    # --- Twilio ---
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    sms_enabled: bool = False

    # --- LLM ---
    # anthropic | gemini | ollama (local, free) | offline (scripted caller, for protocol tests)
    llm_backend: Literal["anthropic", "gemini", "ollama", "offline"] = "anthropic"
    # The SDK only reads ANTHROPIC_API_KEY from the process environment, not from .env,
    # so we load it here and pass it explicitly. Empty = let the SDK resolve credentials
    # itself (environment variable or an `ant auth login` profile).
    anthropic_api_key: SecretStr = SecretStr("")
    character_model: str = "claude-opus-5-5"
    character_effort: Effort = "low"
    character_max_tokens: int = Field(default=1024, ge=64)
    analyzer_mode: Literal["heuristic", "hybrid"] = "hybrid"
    analyzer_model: str = "claude-opus-5-5"
    analyzer_effort: Effort = "low"
    evaluator_model: str = "claude-opus-5-5"
    evaluator_effort: Effort = "medium"
    evaluator_mode: Literal["llm", "heuristic"] = "llm"  # heuristic = rule-based judge only
    llm_timeout_seconds: float = 20.0

    # --- Google Gemini (LLM_BACKEND=gemini) ---
    gemini_api_key: SecretStr = SecretStr("")
    gemini_character_model: str = "gemini-3.5-flash-lite"  # stable, fastest, free tier
    gemini_analyzer_model: str = "gemini-3.5-flash-lite"
    gemini_evaluator_model: str = "gemini-3.8-flash"
    # Thinking level for the live caller voice (minimal|low|medium|high). Lower = faster.
    gemini_thinking_level: Literal["minimal", "low", "medium", "high"] = "minimal"

    # --- Voice (ConversationRelay) ---
    tts_provider: str = "ElevenLabs"
    tts_voice: str = ""
    transcription_provider: str = "Deepgram"
    speech_model: str = "nova-3-general"
    language: str = "en-US"
    audio_tags_enabled: bool = False

    # --- Simulation timing ---
    max_call_seconds: int = Field(default=240, ge=30)
    silence_nudge_seconds: float = Field(default=10.0, ge=3.0)
    max_silence_nudges: int = Field(default=3, ge=1)
    max_distress_drop_seconds: float = Field(default=20.0, ge=5.0)

    # --- Limits ---
    max_concurrent_calls: int = Field(default=5, ge=1)
    max_calls_per_number_per_day: int = Field(default=20, ge=1)

    # --- Storage / content ---
    database_path: str = "data/dispatch_drill.sqlite3"
    scenarios_dir: str = "scenarios"

    # --- Ollama, local models (LLM_BACKEND=ollama) ---
    # 127.0.0.1, not "localhost": on Windows "localhost" tries IPv6 first and added a
    # measured ~2 s to every request (2026-12-07, scripts/bench_threads.py).
    ollama_base_url: str = "http://127.0.0.1:11434"
    # qwen2.5:1.5b (Apache-2.0), chosen by scripts/eval_caller.py on 2026-12-08: same leak
    # rate as qwen2.5:3b (0 real leaks in 116 replies each), fewer repeats, first token
    # 0.85 s vs 1.45 s (median). The 3B is under a research-only licence.
    # qwen3:4b was rejected: it always reasons, and with think=false the reasoning leaks
    # into the spoken reply (~12 s per answer).
    ollama_character_model: str = "qwen2.5:1.5b"
    ollama_analyzer_model: str = "qwen2.5:1.5b"
    ollama_evaluator_model: str = "qwen2.5:1.5b"
    ollama_think: bool = False
    # 0 = Ollama's default. Measured: generation ~15 tok/s at 4, 8, 12 and 14 threads alike
    # (memory-bandwidth bound), so more threads do not help on this CPU.
    ollama_num_thread: int = Field(default=0, ge=0)
    ollama_keep_alive: str = "30m"  # keep the model in RAM between calls (avoids reload delay)
    # Hard cap on one spoken reply (35 words is ~50 tokens). qwen2.5:1.5b sometimes looped
    # ("I... I... I...") until the 1024-token limit: ~500 words on a live call (2026-12-07).
    ollama_character_max_tokens: int = Field(default=120, ge=32)
    # Repeat penalty for spoken replies only (not JSON). 0 = Ollama's default (1.1 over the last
    # 64 tokens). See docs/EVALUATION.md for the measured effect.
    ollama_repeat_penalty: float = Field(default=0.0, ge=0.0, le=2.0)

    def for_backend(self) -> "Settings":
        """Copy whose model fields match the selected backend, so the rest of the app can
        always read character_model / analyzer_model / evaluator_model."""
        if self.llm_backend == "ollama":
            return self.model_copy(update={
                "character_model": self.ollama_character_model,
                "analyzer_model": self.ollama_analyzer_model,
                "evaluator_model": self.ollama_evaluator_model,
                "character_max_tokens": self.ollama_character_max_tokens,
                # A local Ollama serves one request at a time: a background LLM analyzer
                # queued in front of the caller's reply pushed first-token time from
                # 0.3-2.3 s to 1.3-15.7 s (measured 2026-12-07). Heuristic only.
                "analyzer_mode": "heuristic",
                # qwen2.5:3b as judge (tested 2026-12-07): 81 s, wrong evidence, a hallucinated
                # "checked for hazards" in the summary. The rule-based judge was correct.
                "evaluator_mode": "heuristic",
            })
        if self.llm_backend == "gemini":
            return self.model_copy(update={
                "character_model": self.gemini_character_model,
                "analyzer_model": self.gemini_analyzer_model,
                "evaluator_model": self.gemini_evaluator_model,
            })
        return self

    @property
    def base_url(self) -> str:
        return self.public_base_url.rstrip("/")

    @property
    def relay_ws_url(self) -> str:
        """WebSocket URL Twilio connects to. ConversationRelay requires wss:// in production."""
        base = self.base_url
        if base.startswith("https://"):
            return "wss://" + base[len("https://"):] + "/relay"
        if base.startswith("http://"):
            return "ws://" + base[len("http://"):] + "/relay"
        return base + "/relay"


@lru_cache
def get_settings() -> Settings:
    return Settings()
