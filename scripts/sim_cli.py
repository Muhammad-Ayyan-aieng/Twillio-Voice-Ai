"""Text-mode drill: type as the dispatcher, the AI caller answers in the terminal.

Same CallSession, analyzer, character prompt, timeline and evaluator as the phone line,
without Twilio. Use it to write and tune scenarios fast.

    python -m scripts.sim_cli --scenario flood_parent          # real Claude (billed)
    python -m scripts.sim_cli --scenario quake_elder --offline # scripted fake, free

Commands while running:  /quit  end the call     /state  show hidden state
                         /cut <words heard>  simulate interrupting the caller
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

from app.config import get_settings
from app.engine.factory import make_llm
from app.engine.scenario import ScenarioLibrary
from app.evaluation.evaluator import Evaluator
from app.relay.session import CallSession


async def run(scenario_id: str, offline: bool) -> None:
    settings = get_settings()
    if offline:
        settings = settings.model_copy(update={"llm_backend": "offline"})
    settings = settings.for_backend()
    library = ScenarioLibrary.load_dir(settings.scenarios_dir)
    scenario = library.get(scenario_id)
    if scenario is None:
        sys.exit(f"unknown scenario {scenario_id!r}; choose from {[s.id for s in library.all()]}")
    llm = make_llm(settings)
    print(f"[backend: {settings.llm_backend}, caller model: {settings.character_model}]")

    async def send(msg: dict[str, Any]) -> None:
        if msg["type"] == "text":
            print(msg["token"], end="\n" if msg["last"] else "", flush=True)
        elif msg["type"] == "end":
            print(f"\n[session ended: {json.loads(msg['handoffData'])['reason']}] (press Enter)")

    session = CallSession(scenario=scenario, settings=settings, llm=llm, send=send,
                          call_sid="CLI", caller_number="")
    print(f"=== {scenario.title} ===\nYou are the dispatcher. /quit to end, /state to peek.\n")
    print(f"CALLER: {session.history[1]['content']}")

    async def ticker() -> None:
        while not session.ended:
            await asyncio.sleep(0.5)
            await session.tick()

    tick_task = asyncio.create_task(ticker())
    while not session.ended:
        try:
            line = (await asyncio.to_thread(input, "")).strip()
        except EOFError:
            line = "/quit"
        if session.ended or line == "/quit":
            break
        if line == "/state":
            st = session.state
            print(f"[distress {st.distress:.1f} ({st.band}) revealed={st.revealed} events={st.fired_events}]")
            continue
        if line.startswith("/cut "):
            await session.on_interrupt(line[5:])
            print("[interrupted]")
            continue
        if line:
            print("CALLER: ", end="", flush=True)
            await session.on_prompt(line)
    tick_task.cancel()
    record = await session.finish()

    print("\nEvaluating...")
    judge = llm if (settings.evaluator_mode == "llm" and not offline) else None
    debrief = await Evaluator(judge, settings.evaluator_model,
                              settings.evaluator_effort).evaluate(record, scenario)
    print(f"\nSCORE {debrief.score}/100 ({debrief.method})\n{debrief.summary}")
    for item in debrief.items:
        print(f"  [{item.verdict:>14}] {item.label}: {item.feedback}")
    print(f"\nMetrics: {json.dumps(debrief.metrics, indent=2)}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scenario", default="flood_parent")
    p.add_argument("--offline", action="store_true", help="use a scripted fake instead of Claude")
    args = p.parse_args()
    asyncio.run(run(args.scenario, args.offline))


if __name__ == "__main__":
    main()
