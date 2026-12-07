"""Check that the configured LLM backend and key work: one streamed reply, one JSON reply.

    python -m scripts.check_llm                 # backend from .env (LLM_BACKEND)
    python -m scripts.check_llm --backend gemini

Costs one or two tiny requests. Never prints the key.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time

from app.config import get_settings
from app.engine.factory import make_llm
from app.engine.llm import LLMError


async def run(backend: str | None) -> int:
    settings = get_settings()
    if backend:
        settings = settings.model_copy(update={"llm_backend": backend})
    settings = settings.for_backend()
    print(f"backend={settings.llm_backend} caller_model={settings.character_model} "
          f"judge_model={settings.evaluator_model}")
    try:
        llm = make_llm(settings)
        start = time.perf_counter()
        first = None
        parts = []
        async for chunk in llm.stream_text(
            model=settings.character_model, effort="low",
            system="You are a frightened caller on an emergency line in a training simulation. One short sentence.",
            messages=[{"role": "user", "content": 'Dispatcher said: "Emergency services, where are you?"'}],
            max_tokens=200,
        ):
            first = first or time.perf_counter() - start
            parts.append(chunk)
        print(f"stream OK  first token {first * 1000:.0f} ms  reply: {''.join(parts).strip()}")
        data = await llm.complete_json(
            model=settings.evaluator_model, effort="low", system="Answer as JSON.",
            messages=[{"role": "user", "content": "Is water wet? Answer yes or no."}],
            schema={"type": "object", "properties": {"answer": {"type": "string", "enum": ["yes", "no"]}},
                    "required": ["answer"], "additionalProperties": False},
            max_tokens=500,
        )
        print(f"json OK    {data}")
        return 0
    except LLMError as e:
        print(f"FAILED: {e}")
        return 1


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--backend", choices=["anthropic", "gemini", "ollama", "offline"], default=None)
    sys.exit(asyncio.run(run(p.parse_args().backend)))


if __name__ == "__main__":
    main()
