"""Scenario definitions.

A scenario is pure data (scenarios/*.json), validated by these models at startup, so
trainers can add new drills without touching code. See docs/SCENARIO_AUTHORING.md.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Information topics a dispatcher is expected to establish. The analyzer detects when the
# trainee asks about one; the caller only shares facts for topics that were asked about.
Topic = Literal["location", "callback", "nature", "people", "injuries", "hazards"]
TOPICS: tuple[str, ...] = ("location", "callback", "nature", "people", "injuries", "hazards")

Trait = Literal["whisper_only", "hard_of_hearing"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Persona(_Strict):
    name: str
    age: int = Field(ge=1, le=120)
    description: str
    speech_style: str
    voice: str | None = None  # ConversationRelay voice id; None = settings default


class Fact(_Strict):
    """Something the caller knows. Facts of one topic are revealed in list order,
    one more each time the trainee asks about that topic (vague first, precise later)."""

    topic: Topic
    text: str


class TimelineEvent(_Strict):
    """Something that happens on its own during the call (water rising, an aftershock)."""

    id: str
    at_seconds: float = Field(ge=0)
    distress_delta: float = Field(ge=-5, le=5)
    cue: str  # what just happened, told to the character as a director note


class ChecklistItem(_Strict):
    id: str
    label: str
    description: str
    weight: float = Field(default=1.0, gt=0)
    # Name of a deterministic signal used when the LLM judge is unavailable
    # (see evaluation/evaluator.py: HEURISTIC_SIGNALS).
    heuristic_signal: str | None = None


class Scenario(_Strict):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    dtmf_digit: str = Field(pattern=r"^[1-9]$")
    title: str
    summary: str  # spoken in the menu and shown on the debrief page
    persona: Persona
    situation: str  # hidden context for the character
    opening_line: str
    drop_line: str  # last words if the caller hangs up at maximum distress
    initial_distress: float = Field(ge=0, le=10)
    traits: list[Trait] = Field(default_factory=list)
    facts: list[Fact]
    timeline: list[TimelineEvent] = Field(default_factory=list)
    # Regexes (case-insensitive) for instructions that are right or dangerous in this
    # scenario. They drive the caller's reaction deterministically.
    good_instruction_patterns: list[str] = Field(default_factory=list)
    bad_instruction_patterns: list[str] = Field(default_factory=list)
    checklist: list[ChecklistItem] = Field(default_factory=list)

    @field_validator("good_instruction_patterns", "bad_instruction_patterns")
    @classmethod
    def _patterns_compile(cls, patterns: list[str]) -> list[str]:
        for p in patterns:
            try:
                re.compile(p, re.IGNORECASE)
            except re.error as e:
                raise ValueError(f"invalid regex {p!r}: {e}") from e
        return patterns

    @model_validator(mode="after")
    def _check_consistency(self) -> "Scenario":
        topics = {f.topic for f in self.facts}
        if "location" not in topics:
            raise ValueError(f"scenario {self.id}: needs at least one location fact")
        ids = [e.id for e in self.timeline]
        if len(ids) != len(set(ids)):
            raise ValueError(f"scenario {self.id}: duplicate timeline ids")
        return self

    def facts_for(self, topic: str) -> list[Fact]:
        return [f for f in self.facts if f.topic == topic]

    def has_trait(self, trait: str) -> bool:
        return trait in self.traits


class ScenarioLibrary:
    """All scenarios, indexed by id and by menu digit."""

    def __init__(self, scenarios: list[Scenario]):
        if not scenarios:
            raise ValueError("no scenarios loaded")
        self._by_id = {s.id: s for s in scenarios}
        self._by_digit = {s.dtmf_digit: s for s in scenarios}
        if len(self._by_id) != len(scenarios) or len(self._by_digit) != len(scenarios):
            raise ValueError("scenario ids and dtmf digits must be unique")

    @classmethod
    def load_dir(cls, path: str | Path) -> "ScenarioLibrary":
        files = sorted(Path(path).glob("*.json"))
        return cls([Scenario.model_validate(json.loads(f.read_text(encoding="utf-8"))) for f in files])

    def get(self, scenario_id: str) -> Scenario | None:
        return self._by_id.get(scenario_id)

    def by_digit(self, digit: str) -> Scenario | None:
        return self._by_digit.get(digit)

    def all(self) -> list[Scenario]:
        return sorted(self._by_id.values(), key=lambda s: s.dtmf_digit)
