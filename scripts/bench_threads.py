"""How many CPU threads should Ollama use? Measures prompt speed and generation speed.

    python -m scripts.bench_threads --model qwen2.5:1.5b --threads 4 8 12 14 --runs 3

Uses the real character prompt (flood scenario). Reads Ollama's own timings:
- prompt_eval: time to read the prompt (dominates time-to-first-token on CPU),
- eval: generation speed in tokens per second,
- first token: wall-clock time until the first streamed text.
Hybrid CPUs (performance + efficiency cores) are often fastest below the total core count.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time

import httpx

from app.config import get_settings
from app.engine.character import build_system_prompt, build_turn
from app.engine.scenario import ScenarioLibrary
from app.engine.state import SimulationState, TurnDelta


def messages_for(scenario_id: str) -> list[dict]:
    settings = get_settings()
    scenario = ScenarioLibrary.load_dir(settings.scenarios_dir).get(scenario_id)
    state = SimulationState.start(scenario)
    state.apply_turn(TurnDelta(topics_asked={"location"}), t=8)
    return [
        {"role": "system", "content": build_system_prompt(scenario, audio_tags=False)},
        {"role": "user", "content": "[DIRECTOR NOTE]\nThe call has just connected.\n[/DIRECTOR NOTE]\nDispatcher said nothing."},
        {"role": "assistant", "content": scenario.opening_line},
        {"role": "user", "content": build_turn(state, 8.0, "Okay, I'm with you. Where exactly are you right now?", [])},
    ]


def one_run(base: str, model: str, threads: int, msgs: list[dict]) -> dict:
    body = {"model": model, "messages": msgs, "stream": True, "think": False, "keep_alive": "30m",
            "options": {"num_predict": 80, "num_thread": threads}}
    start = time.perf_counter()
    first = None
    text = []
    final: dict = {}
    with httpx.stream("POST", f"{base}/api/chat", json=body, timeout=300) as r:
        for line in r.iter_lines():
            if not line:
                continue
            d = json.loads(line)
            chunk = (d.get("message") or {}).get("content", "")
            if chunk and first is None:
                first = time.perf_counter() - start
            text.append(chunk)
            if d.get("done"):
                final = d
    ns = 1e9
    return {
        "first_token_s": first,
        "prompt_tokens": final.get("prompt_eval_count", 0),
        "prompt_s": final.get("prompt_eval_duration", 0) / ns,
        "gen_tok_per_s": final.get("eval_count", 0) / max(final.get("eval_duration", 1) / ns, 1e-9),
        "text": "".join(text).strip(),
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", default="qwen2.5:1.5b")
    p.add_argument("--threads", type=int, nargs="+", default=[4, 8, 12, 14])
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--scenario", default="flood_parent")
    args = p.parse_args()
    base = get_settings().ollama_base_url.rstrip("/")
    msgs = messages_for(args.scenario)
    print(f"model {args.model}; warming up (loads the model)...")
    one_run(base, args.model, args.threads[0], msgs)
    print(f"\n{'threads':>7} {'first token':>12} {'prompt read':>12} {'generation':>12}")
    example = ""
    for t in args.threads:
        runs = [one_run(base, args.model, t, msgs) for _ in range(args.runs)]
        ft = statistics.median(r["first_token_s"] or 0 for r in runs)
        ps = statistics.median(r["prompt_s"] for r in runs)
        gen = statistics.median(r["gen_tok_per_s"] for r in runs)
        print(f"{t:>7} {ft:>10.2f} s {ps:>10.2f} s {gen:>8.1f} tok/s")
        example = runs[-1]["text"]
    print(f"\nprompt size: {runs[-1]['prompt_tokens']} tokens\nexample reply: {example}")


if __name__ == "__main__":
    main()
