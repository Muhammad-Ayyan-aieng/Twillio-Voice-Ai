"""Data recorded during a call, handed to the evaluator and storage when the call ends."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Speaker = Literal["caller", "trainee"]


@dataclass
class TranscriptEntry:
    t: float  # seconds since the call started
    speaker: Speaker
    text: str
    interrupted: bool = False  # caller line cut off by the trainee (barge-in)
    unprompted: bool = False  # caller spoke on their own (event or silence)


@dataclass
class CallRecord:
    call_sid: str
    scenario_id: str
    caller_number: str  # full number, kept in memory only for the SMS; storage keeps a hash
    started_at: float  # unix time
    duration: float = 0.0
    end_reason: str = "unknown"
    transcript: list[TranscriptEntry] = field(default_factory=list)
    distress_history: list[dict[str, Any]] = field(default_factory=list)
    counters: dict[str, int] = field(default_factory=dict)
    asked_counts: dict[str, int] = field(default_factory=dict)
    revealed: dict[str, int] = field(default_factory=dict)
    location_first_asked_at: float | None = None
    help_promised_at: float | None = None
    interruptions: int = 0
    fired_events: list[str] = field(default_factory=list)
    turn_latencies_ms: list[float] = field(default_factory=list)  # prompt -> first token sent

    def trainee_text(self) -> str:
        return "\n".join(e.text for e in self.transcript if e.speaker == "trainee")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("caller_number", None)  # never persisted
        return d
