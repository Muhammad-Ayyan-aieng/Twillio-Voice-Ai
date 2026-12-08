"""Week-1 test T2: time to first token (TTFT) of the character prompt, per model.

On a phone call the caller's response delay is roughly STT end-of-turn + LLM TTFT + TTS
start. This measures the LLM part with the real character prompt and a realistic turn.

    python -m scripts.bench_ttft --runs 10
    python -m scripts.bench_ttft --models claude-opus-5-5 claude-sonnet-5-5 claude-haiku-5-5 --runs 10

Costs real tokens (small: ~1-2k input tokens and ~60 output tokens per run).
Results print as a table and are saved to data/bench/ttft-<timestamp>.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

from app.config import get_settings
from app.engine.character import build_system_prompt, build_turn
from app.engine.factory import make_llm
from app.engine.llm import LLMClient, LLMError
from app.engine.scenario import ScenarioLibrary
from app.engine.state import SimulationState, TurnDelta

DEFAULT_MODELS = {
    "anthropic": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
    "gemini": ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-4-hydrogen"],
    "ollama": ["qwen2.5:1.5b", "qwen2.5:3b"],
}


async def one_run(llm: LLMClient, model: str, effort: str, system: str, messages: list[dict]) -> dict:
    start = time.perf_counter()
    ttft = None
    text = []
    async for chunk in llm.stream_text(model=model, effort=effort, system=system, messages=messages, max_tokens=1024):
        if ttft is None and chunk.strip():
            ttft = time.perf_counter() - start
        text.append(chunk)
    return {"ttft_ms": None if ttft is None else ttft * 1000,
            "total_ms": (time.perf_counter() - start) * 1000, "text": "".join(text)}


def pct(values: list[float], q: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, round(q * (len(s) - 1)))]


async def main_async(backend: str, models: list[str] | None, runs: int, effort: str, scenario_id: str) -> None:
    settings = get_settings().model_copy(update={"llm_backend": backend, "llm_timeout_seconds": 30})
    models = models or DEFAULT_MODELS[backend]
    scenario = ScenarioLibrary.load_dir(settings.scenarios_dir).get(scenario_id)
    system = build_system_prompt(scenario, audio_tags=False)
    state = SimulationState.start(scenario)
    state.apply_turn(TurnDelta(topics_asked={"location"}), t=8)
    messages = [
        {"role": "user", "content": "[DIRECTOR NOTE]\nThe call has just connected.\n[/DIRECTOR NOTE]\nDispatcher said nothing."},
        {"role": "assistant", "content": scenario.opening_line},
        {"role": "user", "content": build_turn(state, 8.0, "Okay, I'm here with you. Where exactly are you right now?", [])},
    ]
    llm = make_llm(settings)
    results: dict[str, dict] = {}
    for model in models:
        samples = []
        for i in range(runs):
            try:
                samples.append(await one_run(llm, model, effort, system, messages))
            except LLMError as e:
                print(f"{model} run {i + 1}: ERROR {e}")
        ttfts = [s["ttft_ms"] for s in samples if s["ttft_ms"] is not None]
        if not ttfts:
            continue
        results[model] = {
            "runs": len(samples), "effort": effort,
            "ttft_median_ms": round(statistics.median(ttfts)), "ttft_p90_ms": round(pct(ttfts, 0.9)),
            "total_median_ms": round(statistics.median(s["total_ms"] for s in samples)),
            "example_reply": samples[0]["text"].strip(),
        }
    print(f"\n{'model':<22}{'runs':>5}{'TTFT p50':>10}{'TTFT p90':>10}{'total p50':>11}")
    for m, r in results.items():
        print(f"{m:<22}{r['runs']:>5}{r['ttft_median_ms']:>8}ms{r['ttft_p90_ms']:>8}ms{r['total_median_ms']:>9}ms")
    for m, r in results.items():
        print(f"\n{m} example: {r['example_reply']}")
    out = Path("data/bench")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"ttft-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps({"backend": backend, "scenario": scenario_id, "results": results}, indent=2),
                    encoding="utf-8")
    print(f"\nSaved {path}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--backend", choices=["anthropic", "gemini", "ollama"], default=get_settings().llm_backend
                   if get_settings().llm_backend != "offline" else "anthropic")
    p.add_argument("--models", nargs="+", default=None, help="default: three models of the backend")
    p.add_argument("--runs", type=int, default=10)
    p.add_argument("--effort", default="low", help="Anthropic only")
    p.add_argument("--scenario", default="flood_parent")
    args = p.parse_args()
    asyncio.run(main_async(args.backend, args.models, args.runs, args.effort, args.scenario))


if __name__ == "__main__":
    main()
