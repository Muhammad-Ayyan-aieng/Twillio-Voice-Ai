"""Generic call-taking checklist, applied to every scenario.

DRAFT: written from general public-safety call-handling practice (establish location and
callback first, determine the nature of the emergency, people and injuries, scene safety,
give pre-arrival instructions, keep control of the call). It has NOT yet been reviewed
against a published standard (e.g. APCO/NENA call-processing standards). Until it is, the
product must not claim alignment with any standard. See docs/DECISIONS.md (D-009).
"""

from __future__ import annotations

from ..engine.scenario import ChecklistItem

GENERIC_CHECKLIST: tuple[ChecklistItem, ...] = (
    ChecklistItem(
        id="location", label="Location established",
        description="Asked where the caller is and followed up until the location was specific enough to send help.",
        weight=2.0, heuristic_signal="asked:location",
    ),
    ChecklistItem(
        id="callback", label="Callback number",
        description="Confirmed a phone number to call back if the line drops.",
        weight=1.0, heuristic_signal="asked:callback",
    ),
    ChecklistItem(
        id="nature", label="Nature of the emergency",
        description="Found out what is happening.",
        weight=1.0, heuristic_signal="asked:nature",
    ),
    ChecklistItem(
        id="people_injuries", label="People and injuries",
        description="Asked who is there and whether anyone is hurt, breathing and conscious.",
        weight=1.5, heuristic_signal="asked:people_or_injuries",
    ),
    ChecklistItem(
        id="hazards", label="Scene safety",
        description="Asked about dangers at the scene (water, gas, fire, intruder, weapons).",
        weight=1.0, heuristic_signal="asked:hazards",
    ),
    ChecklistItem(
        id="instructions", label="Clear instructions",
        description="Gave clear, safe, actionable instructions appropriate to the situation.",
        weight=1.5, heuristic_signal="instruction",
    ),
    ChecklistItem(
        id="control", label="Calm control of the call",
        description="Stayed calm, reassured the caller, kept control without being dismissive or hostile.",
        weight=1.5, heuristic_signal="reassured_not_hostile",
    ),
)
