"""Backend selection and the per-backend defaults chosen from measurements."""

import json

import httpx
import pytest

from app.config import Settings
from app.engine.factory import make_llm
from app.engine.llm import AnthropicLLM, LLMError, OfflineLLM
from app.engine.ollama_llm import OllamaLLM


def test_ollama_defaults_from_measurements(settings: Settings) -> None:
    s = settings.model_copy(update={"llm_backend": "ollama", "analyzer_mode": "hybrid"}).for_backend()
    assert s.character_model == "qwen2.5:1.5b"
    assert s.analyzer_mode == "heuristic"  # no LLM analyzer competing with the voice
    assert s.evaluator_mode == "heuristic"  # 3B judge was unreliable
    assert "127.0.0.1" in s.ollama_base_url  # "localhost" cost ~2 s on Windows
    assert s.character_max_tokens <= 150  # small models can loop until the limit


def test_gemini_models_swapped_in(settings: Settings) -> None:
    s = settings.model_copy(update={"llm_backend": "gemini"}).for_backend()
    assert s.character_model.startswith("gemini-")


def test_anthropic_unchanged(settings: Settings) -> None:
    assert settings.for_backend().character_model == settings.character_model


def test_factory_picks_backend(settings: Settings) -> None:
    assert isinstance(make_llm(settings.model_copy(update={"llm_backend": "offline"})), OfflineLLM)
    assert isinstance(make_llm(settings.model_copy(update={"llm_backend": "ollama"})), OllamaLLM)
    assert isinstance(make_llm(settings), AnthropicLLM)


async def test_ollama_stream_parses_ndjson(monkeypatch) -> None:
    lines = [{"message": {"content": "Help "}, "done": False},
             {"message": {"content": "us!"}, "done": False},
             {"message": {"content": ""}, "done": True}]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["think"] is False and body["stream"] is True
        assert body["messages"][0]["role"] == "system"
        assert body["options"].get("repeat_penalty") == expected_penalty
        return httpx.Response(200, text="\n".join(json.dumps(l) for l in lines))

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda *a, **k: real(*a, transport=httpx.MockTransport(handler), **k))
    expected_penalty = None  # 0 = not sent, Ollama's default applies
    llm = OllamaLLM(base_url="http://ollama.test")
    out = [c async for c in llm.stream_text(model="m", effort="low", system="s",
                                             messages=[{"role": "user", "content": "hi"}], max_tokens=50)]
    assert "".join(out) == "Help us!"
    expected_penalty = 1.2
    llm = OllamaLLM(base_url="http://ollama.test", repeat_penalty=1.2)
    out = [c async for c in llm.stream_text(model="m", effort="low", system="s",
                                             messages=[{"role": "user", "content": "hi"}], max_tokens=50)]
    assert "".join(out) == "Help us!"


async def test_ollama_json_and_errors(monkeypatch) -> None:
    def ok(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["format"]["type"] == "object"
        assert body["options"]["num_predict"] == 1500  # capped
        assert "repeat_penalty" not in body["options"]  # never on JSON output
        return httpx.Response(200, json={"message": {"content": '{"answer": "yes"}'}, "done_reason": "stop"})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: real(*a, transport=httpx.MockTransport(ok), **k))
    llm = OllamaLLM(base_url="http://ollama.test", repeat_penalty=1.2)
    data = await llm.complete_json(model="m", effort="low", system="s", messages=[{"role": "user", "content": "q"}],
                                   schema={"type": "object"}, max_tokens=8000)
    assert data == {"answer": "yes"}

    def truncated(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": '{"ans'}, "done_reason": "length"})

    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda *a, **k: real(*a, transport=httpx.MockTransport(truncated), **k))
    with pytest.raises(LLMError):
        await llm.complete_json(model="m", effort="low", system="s", messages=[], schema={}, max_tokens=10)
