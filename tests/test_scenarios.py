import json

import pytest
from pydantic import ValidationError

from app.engine.scenario import Scenario, ScenarioLibrary


def test_all_scenarios_load(library: ScenarioLibrary) -> None:
    ids = [s.id for s in library.all()]
    assert ids == ["flood_parent", "quake_elder", "whisper_intruder"]
    assert library.by_digit("3").id == "whisper_intruder"
    assert library.by_digit("9") is None


def test_every_scenario_is_complete(library: ScenarioLibrary) -> None:
    for s in library.all():
        assert s.facts_for("location"), s.id
        assert s.timeline, s.id
        assert s.good_instruction_patterns and s.bad_instruction_patterns, s.id
        assert s.checklist, s.id
        assert 0 <= s.initial_distress <= 10


def test_invalid_regex_rejected(library: ScenarioLibrary) -> None:
    data = json.loads(library.get("flood_parent").model_dump_json())
    data["good_instruction_patterns"] = ["(unclosed"]
    with pytest.raises(ValidationError):
        Scenario.model_validate(data)


def test_location_fact_required(library: ScenarioLibrary) -> None:
    data = json.loads(library.get("flood_parent").model_dump_json())
    data["facts"] = [f for f in data["facts"] if f["topic"] != "location"]
    with pytest.raises(ValidationError):
        Scenario.model_validate(data)


def test_duplicate_digits_rejected(library: ScenarioLibrary) -> None:
    s = library.get("flood_parent")
    with pytest.raises(ValueError):
        ScenarioLibrary([s, s])
