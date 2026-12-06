"""Application settings, loaded from environment variables or a local .env file.

Every tunable lives here so behaviour can change without code edits. See .env.example
for the documented list.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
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
    llm_backend: Literal["anthropic", "offline"] = "anthropic"  # offline = free scripted caller
    character_model: str = "claude-opus-5-5"
    character_effort: Effort = "low"
    character_max_tokens: int = Field(default=1024, ge=64)
    analyzer_mode: Literal["heuristic", "hybrid"] = "hybrid"
    analyzer_model: str = "claude-opus-5-5"
    analyzer_effort: Effort = "low"
    evaluator_model: str = "claude-opus-5-5"
    evaluator_effort: Effort = "medium"
    llm_timeout_seconds: float = 20.0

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
