import asyncio
from typing import Any

from app.config import Settings
from app.engine.scenario import ScenarioLibrary
from app.relay.session import FALLBACK_LINE, CallSession

from .conftest import FakeClock, FakeLLM


class Wire:
    """Collects what the session sends to Twilio."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def __call__(self, msg: dict[str, Any]) -> None:
        self.sent.append(msg)

    def spoken(self) -> str:
        return "".join(m["token"] for m in self.sent if m["type"] == "text")


async def _no_sleep(_: float) -> None:
    return None


def make(settings: Settings, library: ScenarioLibrary, clock: FakeClock, llm: FakeLLM,
         scenario: str = "flood_parent") -> tuple[CallSession, Wire]:
    wire = Wire()
    s = CallSession(scenario=library.get(scenario), settings=settings, llm=llm, send=wire,
                    call_sid="CA123", caller_number="+15550001111", clock=clock, sleep=_no_sleep)
    return s, wire


async def _settle(session: CallSession) -> None:
    if session._reply_task is not None:
        await session._reply_task


async def test_prompt_streams_reply_with_last_flag(settings, library, clock) -> None:
    llm = FakeLLM(["It's Canal Road, please hurry!"])
    s, wire = make(settings, library, clock, llm)
    clock.advance(4)
    await s.on_prompt("Where are you?")
    await _settle(s)
    texts = [m for m in wire.sent if m["type"] == "text"]
    assert texts[-1] == {"type": "text", "token": "", "last": True}
    assert all(m["last"] is False for m in texts[:-1])
    assert "Canal Road" in wire.spoken()
    # The director note told the character it may share the location fact now.
    last_user = llm.stream_calls[0]["messages"][-1]["content"]
    assert "Canal Road" in last_user and 'Dispatcher said: "Where are you?"' in last_user
    assert s.history[-1]["role"] == "assistant"
    assert s.record.turn_latencies_ms


async def test_partial_prompts_are_joined(settings, library, clock) -> None:
    llm = FakeLLM(["ok"])
    s, _ = make(settings, library, clock, llm)
    await s.on_prompt("Where are", last=False)
    assert not llm.stream_calls
    await s.on_prompt("you right now?", last=True)
    await _settle(s)
    assert s.record.transcript[-2].text == "Where are you right now?"


async def test_interrupt_mid_stream_keeps_only_heard_text(settings, library, clock) -> None:
    llm = FakeLLM(["one two three four five six seven eight nine ten"], chunk_delay=0.01)
    s, wire = make(settings, library, clock, llm)
    await s.on_prompt("What is happening?")
    await asyncio.sleep(0.035)  # a few words streamed
    await s.on_interrupt("one two")
    assert s._reply_task is None
    assert s.history[-1] == {"role": "assistant", "content": "one two —"}
    caller_lines = [e for e in s.record.transcript if e.speaker == "caller"]
    assert caller_lines[-1].interrupted and caller_lines[-1].text == "one two"
    assert s.record.interruptions == 1
    # No end-of-reply marker is sent for a cancelled reply.
    assert not any(m.get("last") for m in wire.sent)


async def test_interrupt_after_stream_truncates_history(settings, library, clock) -> None:
    llm = FakeLLM(["a long answer that was still being spoken"])
    s, _ = make(settings, library, clock, llm)
    await s.on_prompt("Where are you?")
    await _settle(s)
    await s.on_interrupt("a long answer")
    assert s.history[-1]["content"] == "a long answer —"


async def test_history_alternates_roles(settings, library, clock) -> None:
    llm = FakeLLM(["reply"], chunk_delay=0.005)
    s, _ = make(settings, library, clock, llm)
    await s.on_prompt("Where are you?")
    await s.on_prompt("Anyone hurt?")  # arrives before the first reply finished
    await _settle(s)
    roles = [m["role"] for m in s.history]
    assert roles == ["user", "assistant"] * (len(roles) // 2)


async def test_timeline_event_makes_caller_speak_unprompted(settings, library, clock) -> None:
    llm = FakeLLM(["The water is on the stairs!"])
    s, wire = make(settings, library, clock, llm)
    clock.advance(46)  # past water_stairs (45 s) and past the opening line
    await s.tick()
    await _settle(s)
    assert "water_stairs" in s.record.fired_events
    assert "JUST HAPPENED" in llm.stream_calls[0]["messages"][-1]["content"]
    assert s.record.transcript[-1].unprompted


async def test_silence_nudges_then_caller_hangs_up(settings, library, clock) -> None:
    llm = FakeLLM(["Hello? Are you there?"])
    s, wire = make(settings, library, clock, llm, scenario="whisper_intruder")
    # Advance to just past the silence threshold, measured from when the caller's last line
    # is estimated to end. This stays before the first timeline event (40 s), so only
    # silence nudges happen (a due event would take priority, by design).
    def step() -> None:
        quiet_since = max(s._speech_end, s._last_trainee_at)
        clock.advance(quiet_since - s.elapsed() + settings.silence_nudge_seconds + 0.1)

    settings_nudges = settings.max_silence_nudges
    for _ in range(settings_nudges):
        step()
        await s.tick()
        await _settle(s)
    assert s.state.counters["silence"] == settings_nudges
    assert s.elapsed() < 40
    step()
    await s.tick()
    assert s.ended and s.record.end_reason == "caller_disconnected_silence"
    assert wire.sent[-1]["type"] == "end"


async def test_time_limit_ends_session(settings, library, clock) -> None:
    s, wire = make(settings, library, clock, FakeLLM())
    clock.advance(settings.max_call_seconds + 1)
    await s.tick()
    assert s.ended and s.record.end_reason == "time_limit"
    assert wire.sent[-1]["type"] == "end"


async def test_trainee_can_end_by_phrase_or_star(settings, library, clock) -> None:
    s, wire = make(settings, library, clock, FakeLLM())
    await s.on_prompt("End simulation please")
    assert s.ended and s.record.end_reason == "trainee_ended"
    s2, _ = make(settings, library, clock, FakeLLM())
    await s2.on_dtmf("*")
    assert s2.ended


async def test_llm_failure_speaks_fallback_line(settings, library, clock) -> None:
    s, wire = make(settings, library, clock, FakeLLM(fail_stream=True))
    await s.on_prompt("Where are you?")
    await _settle(s)
    assert FALLBACK_LINE in wire.spoken()
    assert wire.sent[-1]["last"] is True


async def test_looping_reply_is_cut(settings, library, clock) -> None:
    llm = FakeLLM(["I think I am hurt... I... I... I... I... I... I... I... I... I..."])
    s, wire = make(settings, library, clock, llm, scenario="quake_elder")
    await s.on_prompt("Go on.")
    await _settle(s)
    spoken = wire.spoken()
    assert spoken.count("I...") <= 4 and spoken.startswith("I think I am hurt")
    assert wire.sent[-1] == {"type": "text", "token": "", "last": True}
    assert s.loop_cuts == 1 and s.history[-1]["content"] == spoken.strip()


async def test_hybrid_analyzer_correction_applies(settings, library, clock) -> None:
    hybrid = settings.model_copy(update={"analyzer_mode": "hybrid"})
    llm = FakeLLM(["ok"], json_reply={
        "topics_asked": ["people"], "reassured": False, "gave_instruction": False,
        "good_instruction": False, "bad_instruction": False, "hostile": False, "help_promised": False,
    })
    s, _ = make(hybrid, library, clock, llm)
    await s.on_prompt("Who else is in the house with you there?")  # heuristic also catches "people"
    await s.on_prompt("Tell me about the family.")  # heuristic: "family" -> people too
    await _settle(s)
    await asyncio.sleep(0)  # let background corrections run
    for t in list(s._bg):
        await t
    assert llm.json_calls, "LLM analyzer was called"


async def test_finish_builds_record(settings, library, clock) -> None:
    s, _ = make(settings, library, clock, FakeLLM(["Canal Road"]))
    clock.advance(3)
    await s.on_prompt("Where are you?")
    await _settle(s)
    clock.advance(10)
    rec = await s.finish()
    assert rec.end_reason == "trainee_hung_up"
    assert rec.duration == 13
    assert rec.asked_counts["location"] == 1
    assert rec.location_first_asked_at == 3
    assert rec.distress_history[0]["reasons"] == ["start"]
    assert "caller_number" not in rec.to_dict()
