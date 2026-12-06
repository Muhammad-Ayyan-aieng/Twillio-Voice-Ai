"""ConversationRelay WebSocket messages.

Twilio -> us:  setup, prompt, interrupt, dtmf, info, error
us -> Twilio:  text (streamed tokens, `last` marks the end of a reply), play, end, ...
Reference: https://www.twilio.com/docs/voice/conversationrelay/websocket-messages
"""

from __future__ import annotations

import json
from typing import Any


def text_token(token: str, last: bool, *, interruptible: bool | None = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"type": "text", "token": token, "last": last}
    if interruptible is not None:
        msg["interruptible"] = interruptible
    return msg


def end_session(handoff: dict[str, Any]) -> dict[str, Any]:
    # handoffData is a string; Twilio passes it to the <Connect action> URL as HandoffData.
    return {"type": "end", "handoffData": json.dumps(handoff)}


def play(url: str, *, loop: int = 1, preemptible: bool = True) -> dict[str, Any]:
    return {"type": "play", "source": url, "loop": loop, "preemptible": preemptible}


def parse(raw: str) -> dict[str, Any]:
    """Parse one inbound frame. Raises ValueError on anything that is not a JSON object with a type."""
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("type"), str):
        raise ValueError("message must be a JSON object with a string 'type'")
    return data
