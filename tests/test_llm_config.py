from pydantic import SecretStr

from app.config import Settings
from app.engine.llm import AnthropicLLM


def test_api_key_from_settings_is_passed_to_sdk(settings: Settings) -> None:
    s = settings.model_copy(update={"anthropic_api_key": SecretStr("sk-ant-test-key")})
    llm = AnthropicLLM.from_settings(s)
    assert llm._client.api_key == "sk-ant-test-key"


def test_api_key_read_from_env_file(tmp_path) -> None:
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=sk-ant-from-dotenv\n", encoding="utf-8")
    s = Settings(_env_file=str(env))
    assert s.anthropic_api_key.get_secret_value() == "sk-ant-from-dotenv"
    assert "sk-ant-from-dotenv" not in repr(s)  # never printed in logs
