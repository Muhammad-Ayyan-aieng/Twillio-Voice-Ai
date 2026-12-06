"""SMS debrief via Twilio Programmable Messaging."""

from __future__ import annotations

import asyncio
import logging

from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

from .config import Settings
from .evaluation.evaluator import Debrief

log = logging.getLogger(__name__)


def debrief_sms_text(debrief: Debrief, scenario_title: str, url: str) -> str:
    return (
        f"Dispatch Drill: {scenario_title}\n"
        f"Score: {debrief.score}/100\n"
        f"Strength: {debrief.top_strength}\n"
        f"Work on: {debrief.top_improvement}\n"
        f"Full debrief: {url}"
    )


async def send_sms(settings: Settings, to: str, body: str) -> bool:
    if not (settings.sms_enabled and settings.twilio_account_sid and settings.twilio_auth_token
            and settings.twilio_phone_number and to):
        log.info("SMS disabled or not configured; skipping")
        return False

    def _send() -> None:
        Client(settings.twilio_account_sid, settings.twilio_auth_token).messages.create(
            to=to, from_=settings.twilio_phone_number, body=body[:1500]
        )

    try:
        await asyncio.to_thread(_send)
        return True
    except TwilioRestException as e:
        log.error("SMS failed: %s", e)
        return False
