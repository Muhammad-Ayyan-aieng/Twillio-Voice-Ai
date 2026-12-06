"""Pretend to be Twilio ConversationRelay against a running server (no phone, no Twilio bill).

Start the server first:   uvicorn app.main:create_app --factory --port 8000
Then:                     python -m scripts.fake_twilio_client --scenario flood_parent

Sends a signed `setup`, then each line you type as a `prompt`. `/cut <words>` sends an
`interrupt`, `*` sends DTMF star (ends the drill). Prints every message the server sends.
This checks the real WebSocket protocol and session wiring end to end.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

import websockets

from app.config import get_settings
from app.security import call_token


async def run(url: str, scenario: str, call_sid: str) -> None:
    settings = get_settings()
    token = call_token(settings.app_secret, call_sid, scenario)
    async with websockets.connect(url) as ws:
        await ws.send(json.dumps({
            "type": "setup", "sessionId": "VX-local", "callSid": call_sid, "from": "+15550000000",
            "to": "+15551111111", "direction": "inbound",
            "customParameters": {"scenario": scenario, "token": token},
        }))

        async def reader() -> None:
            async for raw in ws:
                msg = json.loads(raw)
                if msg["type"] == "text":
                    print(msg["token"], end="\n" if msg["last"] else "", flush=True)
                else:
                    print(f"\n<< {msg}")

        read_task = asyncio.create_task(reader())
        print("Connected. Type as the dispatcher. /cut <words> = interrupt, * = end.")
        try:
            while not read_task.done():
                try:
                    line = (await asyncio.to_thread(input, "")).strip()
                except EOFError:
                    line = "*"
                if line.startswith("/sleep "):  # for scripted runs: wait for the reply
                    await asyncio.sleep(float(line[7:]))
                    continue
                if line == "*":
                    await ws.send(json.dumps({"type": "dtmf", "digit": "*"}))
                elif line.startswith("/cut "):
                    await ws.send(json.dumps({"type": "interrupt", "utteranceUntilInterrupt": line[5:],
                                              "durationUntilInterruptMs": 1200}))
                elif line:
                    await ws.send(json.dumps({"type": "prompt", "voicePrompt": line, "lang": "en-US", "last": True}))
        except websockets.ConnectionClosed:
            pass
        read_task.cancel()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="ws://localhost:8000/relay")
    p.add_argument("--scenario", default="flood_parent")
    p.add_argument("--call-sid", default="CAlocaltest0001")
    args = p.parse_args()
    asyncio.run(run(args.url, args.scenario, args.call_sid))


if __name__ == "__main__":
    main()
