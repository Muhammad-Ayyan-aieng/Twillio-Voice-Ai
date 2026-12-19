"""TwiML responses, built as escaped XML strings (no string concatenation of raw input).

Flow: /voice -> menu (<Gather> one digit) -> /voice/select -> <Connect><ConversationRelay>
-> WebSocket /relay -> when the session ends, Twilio requests the <Connect action> URL
(/call-ended) and plays the closing message.
"""

from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

from .config import Settings
from .engine.scenario import Scenario, ScenarioLibrary

DISCLAIMER = (
    "This is a training simulation, not an emergency line. "
    "If you have a real emergency, hang up and call your local emergency number."
)


def _doc(body: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>'


def _attrs(**kw: str | None) -> str:
    return "".join(f" {k}={quoteattr(v)}" for k, v in kw.items() if v not in (None, ""))


def say(text: str) -> str:
    return _doc(f"<Say>{escape(text)}</Say>")


def menu(settings: Settings, library: ScenarioLibrary, attempt: int) -> str:
    options = " ".join(f"Press {s.dtmf_digit} for {s.title}." for s in library.all())
    intro = f"Welcome to Dispatch Drill. {DISCLAIMER} " if attempt == 0 else "Sorry, I did not get that. "
    prompt = f"{intro}You are the dispatcher. Choose your call. {options}"
    action = f"{settings.base_url}/voice/select"
    gather = f"<Gather{_attrs(input='dtmf', numDigits='1', timeout='8', action=action, method='POST')}>" \
             f"<Say>{escape(prompt)}</Say></Gather>"
    redirect = f"<Redirect{_attrs(method='POST')}>{escape(settings.base_url)}/voice?attempt={attempt + 1}</Redirect>"
    return _doc(gather + redirect)


def connect_relay(settings: Settings, scenario: Scenario, welcome: str, token: str) -> str:
    voice = scenario.persona.voice or settings.tts_voice or None
    relay_attrs = _attrs(
        url=settings.relay_ws_url,
        welcomeGreeting=welcome,
        welcomeGreetingInterruptible="any",
        interruptible="any",
        language=settings.language,
        ttsProvider=settings.tts_provider,
        voice=voice,
        transcriptionProvider=settings.transcription_provider,
        speechModel=settings.speech_model,
        dtmfDetection="true",
    )
    params = (
        f"<Parameter{_attrs(name='scenario', value=scenario.id)}/>"
        f"<Parameter{_attrs(name='token', value=token)}/>"
    )
    connect_action = f"{settings.base_url}/call-ended"
    briefing = f"Connecting you to the caller. Scenario: {scenario.title}. Press star at any time to end the drill."
    return _doc(
        f"<Say>{escape(briefing)}</Say>"
        f"<Connect{_attrs(action=connect_action, method='POST')}>"
        f"<ConversationRelay{relay_attrs}>{params}</ConversationRelay></Connect>"
    )


END_MESSAGES = {
    "time_limit": "Time is up. ",
    "caller_disconnected_distress": "The caller has hung up. ",
    "caller_disconnected_silence": "The caller has hung up after a long silence. ",
    "trainee_ended": "",
}


def spell_digits(code: str) -> str:
    """'472913' -> '4, 7, 2, 9, 1, 3' so text-to-speech reads single digits with pauses."""
    return ", ".join(code)


def call_ended(reason: str, sms: bool, code: str | None = None) -> str:
    lead = END_MESSAGES.get(reason, "")
    parts = [lead + "Simulation complete."]
    if sms:
        parts.append("Your scored debrief will arrive by text message shortly.")
    if code:
        digits = spell_digits(code)
        parts.append(
            f"Your debrief code is {digits}. Again, your code is {digits}. "
            "To see your scored debrief, open the Dispatch Drill website and enter this code "
            "with the last four digits of the phone number you called from."
        )
    elif not sms:
        parts.append("Your scored debrief is ready on the Dispatch Drill website.")
    parts.append("Goodbye.")
    return _doc(f"<Say>{escape(' '.join(parts))}</Say><Hangup/>")
