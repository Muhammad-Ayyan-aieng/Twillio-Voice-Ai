"""Hidden simulation state of the caller, and the rules that change it.

Design rule: code owns the drama, the LLM owns the words. Distress, which facts the
caller may share, and the timeline are computed here, so every reaction is repeatable,
unit-testable and explainable in the debrief. The character LLM only turns this state
into dialogue (see character.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .scenario import Scenario, TimelineEvent

DISTRESS_MIN = 0.0
DISTRESS_MAX = 10.0

# How each trainee behaviour moves the caller's distress (0 = calm, 10 = hysterical).
# One table, so the debrief can explain exactly why the caller reacted as they did.
DISTRESS_RULES: dict[str, float] = {
    "reassured": -1.0,          # "help is on the way", "stay with me", "you're doing great"
    "good_instruction": -1.5,   # a scenario-correct instruction (e.g. "get to the roof")
    "gave_instruction": -0.5,   # any clear, actionable instruction
    "new_topic": -0.3,          # a relevant new question: the call feels like it is progressing
    "hostile": +2.0,            # "calm down!", "stop screaming", insults
    "bad_instruction": +2.0,    # a dangerous instruction for this scenario
    "repeated_question": +0.7,  # asking for something the caller has already fully told
    "too_long": +0.8,           # long sentences to a caller who is hard of hearing
    "open_question": +0.8,      # open questions to a caller who can only whisper
    "unproductive": +0.5,       # no question, no instruction, no reassurance
    "silence": +1.0,            # the dispatcher goes quiet (applied by the session clock)
}


def band(distress: float) -> str:
    """Behaviour band used in the character prompt."""
    if distress < 3.5:
        return "shaken but coherent"
    if distress < 6.5:
        return "anxious and fragmented"
    if distress < 9.0:
        return "panicking"
    return "hysterical"


@dataclass
class TurnDelta:
    """What the analyzer detected in one trainee utterance."""

    topics_asked: set[str] = field(default_factory=set)
    reassured: bool = False
    gave_instruction: bool = False
    good_instruction: bool = False
    bad_instruction: bool = False
    hostile: bool = False
    too_long: bool = False
    open_question: bool = False
    help_promised: bool = False
    ended_simulation: bool = False

    def is_empty(self) -> bool:
        return not (
            self.topics_asked or self.reassured or self.gave_instruction or self.good_instruction
            or self.bad_instruction or self.hostile or self.too_long or self.open_question
            or self.help_promised or self.ended_simulation
        )


@dataclass
class DistressChange:
    t: float
    value: float  # distress after the change
    delta: float
    reasons: list[str]


@dataclass
class SimulationState:
    scenario: Scenario
    distress: float
    revealed: dict[str, int] = field(default_factory=dict)  # topic -> facts revealed so far
    asked_counts: dict[str, int] = field(default_factory=dict)
    fired_events: list[str] = field(default_factory=list)
    pending_cues: list[str] = field(default_factory=list)  # events not yet voiced
    counters: dict[str, int] = field(default_factory=dict)  # behaviour -> times seen
    help_promised_at: float | None = None
    location_first_asked_at: float | None = None
    max_distress_since: float | None = None  # when distress first hit the maximum
    history: list[DistressChange] = field(default_factory=list)

    @classmethod
    def start(cls, scenario: Scenario) -> "SimulationState":
        s = cls(scenario=scenario, distress=scenario.initial_distress)
        s.history.append(DistressChange(0.0, s.distress, 0.0, ["start"]))
        return s

    # --- reading ---------------------------------------------------------------

    @property
    def band(self) -> str:
        return band(self.distress)

    def shareable_facts(self) -> list[str]:
        """Facts the caller may say now: only for topics the trainee has asked about."""
        out: list[str] = []
        for topic, n in self.revealed.items():
            out.extend(f.text for f in self.scenario.facts_for(topic)[:n])
        return out

    def hidden_topics(self) -> list[str]:
        """Topics with facts the trainee has not unlocked yet (never volunteered)."""
        hidden = []
        for f in self.scenario.facts:
            if self.revealed.get(f.topic, 0) == 0 and f.topic not in hidden:
                hidden.append(f.topic)
        return hidden

    def topic_exhausted(self, topic: str) -> bool:
        return self.revealed.get(topic, 0) >= len(self.scenario.facts_for(topic))

    # --- changing --------------------------------------------------------------

    def _change(self, t: float, delta: float, reasons: list[str]) -> None:
        before = self.distress
        self.distress = min(DISTRESS_MAX, max(DISTRESS_MIN, self.distress + delta))
        if self.distress >= DISTRESS_MAX:
            if self.max_distress_since is None:
                self.max_distress_since = t
        else:
            self.max_distress_since = None
        self.history.append(DistressChange(t, self.distress, self.distress - before, reasons))

    def _count(self, key: str) -> None:
        self.counters[key] = self.counters.get(key, 0) + 1

    def apply_turn(self, delta: TurnDelta, t: float, *, correction: bool = False) -> list[str]:
        """Apply one analysed trainee turn. Returns the reasons (for logs and the debrief).

        correction=True applies late findings from the LLM analyzer for a turn that was
        already counted: no turn count, no "unproductive" penalty, nothing if empty.
        """
        if correction and delta.is_empty():
            return []
        reasons: list[str] = []
        total = 0.0

        for topic in sorted(delta.topics_asked):
            if not self.scenario.facts_for(topic):
                # Asked about a topic this scenario has no facts for: still counts as asked.
                self.asked_counts[topic] = self.asked_counts.get(topic, 0) + 1
                continue
            if topic == "location" and self.location_first_asked_at is None:
                self.location_first_asked_at = t
            if self.topic_exhausted(topic):
                total += DISTRESS_RULES["repeated_question"]
                reasons.append(f"repeated_question:{topic}")
                self._count("repeated_question")
            else:
                if self.revealed.get(topic, 0) == 0:
                    total += DISTRESS_RULES["new_topic"]
                    reasons.append(f"new_topic:{topic}")
                self.revealed[topic] = self.revealed.get(topic, 0) + 1
            self.asked_counts[topic] = self.asked_counts.get(topic, 0) + 1

        for flag in ("reassured", "good_instruction", "hostile", "bad_instruction"):
            if getattr(delta, flag):
                total += DISTRESS_RULES[flag]
                reasons.append(flag)
                self._count(flag)
        if delta.gave_instruction and not delta.good_instruction and not delta.bad_instruction:
            total += DISTRESS_RULES["gave_instruction"]
            reasons.append("gave_instruction")
        if delta.gave_instruction or delta.good_instruction:
            self._count("instruction")
        if delta.too_long and self.scenario.has_trait("hard_of_hearing"):
            total += DISTRESS_RULES["too_long"]
            reasons.append("too_long")
            self._count("too_long")
        if delta.open_question and self.scenario.has_trait("whisper_only"):
            total += DISTRESS_RULES["open_question"]
            reasons.append("open_question")
            self._count("open_question")
        if delta.help_promised and self.help_promised_at is None:
            self.help_promised_at = t
        if not correction and not delta.topics_asked and not (
            delta.reassured or delta.gave_instruction or delta.good_instruction or delta.help_promised
        ):
            total += DISTRESS_RULES["unproductive"]
            reasons.append("unproductive")
            self._count("unproductive")

        if correction:
            reasons = [f"llm_correction:{r}" for r in reasons]
        else:
            self._count("turns")
        self._change(t, total, reasons or ["neutral"])
        return reasons

    def apply_silence(self, t: float) -> None:
        self._count("silence")
        self._change(t, DISTRESS_RULES["silence"], ["silence"])

    def due_events(self, elapsed: float) -> list[TimelineEvent]:
        return [e for e in self.scenario.timeline if e.at_seconds <= elapsed and e.id not in self.fired_events]

    def fire_event(self, event: TimelineEvent, t: float) -> None:
        self.fired_events.append(event.id)
        self.pending_cues.append(event.cue)
        self._change(t, event.distress_delta, [f"event:{event.id}"])

    def take_cues(self) -> list[str]:
        cues, self.pending_cues = self.pending_cues, []
        return cues

    def should_drop(self, t: float, hold_seconds: float) -> bool:
        """The caller hangs up after staying at maximum distress for hold_seconds."""
        return self.max_distress_since is not None and t - self.max_distress_since >= hold_seconds
