"""One live call: ConversationRelay events in, character speech out.

Concurrency model (one asyncio task per concern):
- The WebSocket reader calls on_prompt / on_interrupt / on_dtmf as messages arrive.
- At most one reply task streams LLM tokens to Twilio. A new prompt or an interrupt
  cancels it first, so the caller never talks over itself.
- A clock task calls tick() twice a second: it fires timeline events, makes the caller
  speak unprompted (escalations, "hello, are you there?"), and enforces time limits.
- Background tasks run the LLM analyzer; their corrections apply to the next turn.
All sends go through one lock, so tokens from different tasks never interleave.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from ..config import Settings
from ..engine.analyzer import HeuristicAnalyzer, LLMAnalyzer, correction
from ..engine.character import (OPENING_TURN, AudioTagFilter, LoopGuard, build_system_prompt, build_turn,
                                spoken_text)
from ..engine.llm import LLMClient, LLMError
from ..engine.scenario import Scenario
from ..engine.state import SimulationState, TurnDelta
from ..records import CallRecord, TranscriptEntry
from . import protocol

log = logging.getLogger(__name__)

Sender = Callable[[dict[str, Any]], Awaitable[None]]

# Said if the LLM fails mid-call, so the line never goes silent.
FALLBACK_LINE = "Hello? Hello, can you hear me? Please, I need help!"


def estimate_speech_seconds(text: str) -> float:
    """Rough TTS duration (about 2.7 words per second plus start-up). Used to know when
    the caller has probably stopped talking; Twilio does not report playback end."""
    words = len(text.split())
    return 0.0 if words == 0 else 0.6 + words / 2.7


class CallSession:
    def __init__(
        self,
        *,
        scenario: Scenario,
        settings: Settings,
        llm: LLMClient,
        send: Sender,
        call_sid: str,
        caller_number: str,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.scenario = scenario
        self.settings = settings
        self._llm = llm
        self._send_fn = send
        self._clock = clock
        self._sleep = sleep
        self._send_lock = asyncio.Lock()
        self._keep_tags = settings.audio_tags_enabled
        self._heuristic = HeuristicAnalyzer()
        self._llm_analyzer = (
            LLMAnalyzer(llm, settings.analyzer_model, settings.analyzer_effort)
            if settings.analyzer_mode == "hybrid" else None
        )

        self.state = SimulationState.start(scenario)
        self.system_prompt = build_system_prompt(scenario, self._keep_tags)
        opening = spoken_text(scenario.opening_line, self._keep_tags)
        # The opening line is spoken by Twilio as welcomeGreeting; mirror it in the history.
        self.history: list[dict[str, Any]] = [
            {"role": "user", "content": OPENING_TURN},
            {"role": "assistant", "content": opening},
        ]
        self.record = CallRecord(
            call_sid=call_sid, scenario_id=scenario.id, caller_number=caller_number, started_at=time.time()
        )
        self.record.transcript.append(TranscriptEntry(0.0, "caller", opening))

        self._t0 = clock()
        self._speech_end = estimate_speech_seconds(opening)  # elapsed time the caller stops talking
        self._last_trainee_at = 0.0
        self.loop_cuts = 0  # replies stopped by the loop guard
        self._nudges = 0
        self._partial: list[str] = []
        self._ending = False
        self._ended = False

        self._reply_task: asyncio.Task[None] | None = None
        self._reply_spoken: list[str] = []
        self._reply_started_at = 0.0
        self._reply_unprompted = False
        self._reply_committed = True
        self._bg: set[asyncio.Task[Any]] = set()

    # ------------------------------------------------------------------ helpers

    def elapsed(self) -> float:
        return self._clock() - self._t0

    @property
    def ended(self) -> bool:
        return self._ended

    async def _send(self, msg: dict[str, Any]) -> None:
        async with self._send_lock:
            await self._send_fn(msg)

    def _spawn(self, coro: Awaitable[Any]) -> None:
        task = asyncio.ensure_future(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    def _replying(self) -> bool:
        return self._reply_task is not None and not self._reply_task.done()

    # ------------------------------------------------------------------ inbound events

    async def on_prompt(self, text: str, last: bool = True) -> None:
        """Trainee speech, transcribed by Twilio. Partial prompts are joined until last=True."""
        if self._ended or self._ending:
            return
        self._partial.append(text)
        if not last:
            return
        utterance = " ".join(p.strip() for p in self._partial if p.strip())
        self._partial = []
        if not utterance:
            return

        t = self.elapsed()
        self._last_trainee_at = t
        self._nudges = 0
        self.record.transcript.append(TranscriptEntry(t, "trainee", utterance))

        delta = self._heuristic.analyze(utterance, self.scenario)
        if delta.ended_simulation:
            await self.end("trainee_ended")
            return
        reasons = self.state.apply_turn(delta, t)
        log.info("turn t=%.1f distress=%.1f reasons=%s", t, self.state.distress, reasons)
        if self._llm_analyzer is not None:
            self._spawn(self._llm_correct(utterance, delta))
        await self._start_reply(trainee_text=utterance, prompt_at=self._clock())

    async def on_interrupt(self, utterance_until_interrupt: str, duration_ms: float | None = None) -> None:
        """The trainee spoke over the caller. Keep only what the trainee actually heard."""
        if self._ended:
            return
        heard = (utterance_until_interrupt or "").strip()
        self.record.interruptions += 1
        if self._replying():
            await self._cancel_reply(commit_text=heard)
        else:
            # The LLM had finished, but TTS was still playing: truncate the stored reply.
            if self.history and self.history[-1]["role"] == "assistant":
                self.history[-1]["content"] = (heard or "...") + " —"
            for entry in reversed(self.record.transcript):
                if entry.speaker == "caller":
                    entry.text = heard or entry.text
                    entry.interrupted = True
                    break
        self._speech_end = self.elapsed()

    async def on_dtmf(self, digit: str) -> None:
        if digit == "*":
            await self.end("trainee_ended")

    # ------------------------------------------------------------------ replies

    async def _cancel_reply(self, commit_text: str | None = None) -> None:
        task = self._reply_task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            if not self._reply_committed:
                text = commit_text if commit_text is not None else "".join(self._reply_spoken)
                self._commit_reply(text.strip(), interrupted=True)
        self._reply_task = None

    def _commit_reply(self, text: str, *, interrupted: bool) -> None:
        if self._reply_committed:
            return
        self._reply_committed = True
        self.history.append({"role": "assistant", "content": (text or "...") + (" —" if interrupted else "")})
        if text:
            self.record.transcript.append(TranscriptEntry(
                self._reply_started_at, "caller", text, interrupted=interrupted, unprompted=self._reply_unprompted
            ))

    async def _start_reply(
        self, *, trainee_text: str | None, prompt_at: float | None = None,
        silence: float | None = None, unprompted: bool = False,
    ) -> None:
        await self._cancel_reply()
        turn = build_turn(self.state, self.elapsed(), trainee_text, self.state.take_cues(), silence)
        self.history.append({"role": "user", "content": turn})
        self._reply_spoken = []
        self._reply_started_at = self.elapsed()
        self._reply_unprompted = unprompted
        self._reply_committed = False
        self._reply_task = asyncio.create_task(self._reply(prompt_at))

    async def _reply(self, prompt_at: float | None) -> None:
        filt = AudioTagFilter(self._keep_tags)
        guard = LoopGuard()
        first = True
        try:
            async for chunk in self._llm.stream_text(
                model=self.settings.character_model,
                effort=self.settings.character_effort,
                system=self.system_prompt,
                messages=list(self.history),
                max_tokens=self.settings.character_max_tokens,
            ):
                out = filt.feed(chunk)
                if not out:
                    continue
                if not guard.allow(out):
                    # Leaving the loop closes the stream, so the model stops generating too.
                    self.loop_cuts += 1
                    log.warning("caller reply cut: repeated phrase loop")
                    break
                if first and prompt_at is not None:
                    self.record.turn_latencies_ms.append((self._clock() - prompt_at) * 1000)
                first = False
                self._reply_spoken.append(out)
                await self._send(protocol.text_token(out, last=False))
            tail = "" if guard.tripped else filt.flush()
            if tail:
                self._reply_spoken.append(tail)
                await self._send(protocol.text_token(tail, last=False))
        except LLMError as e:
            log.error("character LLM failed: %s", e)
            line = FALLBACK_LINE if not self._reply_spoken else " " + FALLBACK_LINE
            self._reply_spoken.append(line)
            await self._send(protocol.text_token(line, last=False))
        await self._send(protocol.text_token("", last=True))
        text = "".join(self._reply_spoken).strip()
        self._commit_reply(text, interrupted=False)
        self._speech_end = self.elapsed() + estimate_speech_seconds(text)

    async def _llm_correct(self, utterance: str, heuristic: TurnDelta) -> None:
        assert self._llm_analyzer is not None
        found = await self._llm_analyzer.analyze(utterance, self.scenario)
        if found is None or self._ended:
            return
        reasons = self.state.apply_turn(correction(heuristic, found), self.elapsed(), correction=True)
        if reasons:
            log.info("llm correction distress=%.1f reasons=%s", self.state.distress, reasons)

    # ------------------------------------------------------------------ clock

    async def tick(self) -> None:
        """Called periodically by the WebSocket handler."""
        if self._ended or self._ending:
            return
        t = self.elapsed()
        if t >= self.settings.max_call_seconds:
            await self.end("time_limit")
            return
        if self.state.should_drop(t, self.settings.max_distress_drop_seconds):
            await self._caller_hangs_up("caller_disconnected_distress")
            return

        for event in self.state.due_events(t):
            self.state.fire_event(event, t)
            self.record.fired_events.append(event.id)
            log.info("event %s at t=%.1f distress=%.1f", event.id, t, self.state.distress)

        line_busy = self._replying() or t < self._speech_end
        if line_busy:
            return

        # An event happened and nobody is talking: the caller reacts on their own.
        if self.state.pending_cues and t - self._last_trainee_at >= 2.0:
            await self._start_reply(trainee_text=None, unprompted=True)
            return

        quiet_since = max(self._last_trainee_at, self._speech_end)
        if t - quiet_since >= self.settings.silence_nudge_seconds:
            self._nudges += 1
            if self._nudges > self.settings.max_silence_nudges:
                await self._caller_hangs_up("caller_disconnected_silence")
                return
            self.state.apply_silence(t)
            await self._start_reply(trainee_text=None, silence=t - quiet_since, unprompted=True)

    async def _caller_hangs_up(self, reason: str) -> None:
        self._ending = True
        await self._cancel_reply()
        line = spoken_text(self.scenario.drop_line, self._keep_tags)
        self.record.transcript.append(TranscriptEntry(self.elapsed(), "caller", line, unprompted=True))
        await self._send(protocol.text_token(line, last=True))
        await self._sleep(min(estimate_speech_seconds(line), 8.0))
        await self.end(reason)

    # ------------------------------------------------------------------ ending

    async def end(self, reason: str) -> None:
        """End the ConversationRelay session; Twilio then calls the <Connect action> URL."""
        if self._ended:
            return
        self._ended = True
        await self._cancel_reply()
        self.record.end_reason = reason
        try:
            await self._send(protocol.end_session({"reason": reason, "callSid": self.record.call_sid}))
        except Exception as e:  # the socket may already be closed
            log.info("could not send end message: %s", e)

    async def finish(self) -> CallRecord:
        """Called once when the WebSocket closes, whatever the reason. Returns the record."""
        self._ended = True
        await self._cancel_reply()
        for task in list(self._bg):
            task.cancel()
        r = self.record
        if r.end_reason == "unknown":
            r.end_reason = "trainee_hung_up"
        r.duration = round(self.elapsed(), 2)
        r.distress_history = [
            {"t": round(c.t, 2), "value": round(c.value, 2), "delta": round(c.delta, 2), "reasons": c.reasons}
            for c in self.state.history
        ]
        r.counters = dict(self.state.counters)
        r.asked_counts = dict(self.state.asked_counts)
        r.revealed = dict(self.state.revealed)
        r.location_first_asked_at = self.state.location_first_asked_at
        r.help_promised_at = self.state.help_promised_at
        return r
