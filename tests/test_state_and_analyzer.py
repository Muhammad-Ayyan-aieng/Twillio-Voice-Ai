from app.engine.analyzer import HeuristicAnalyzer, correction
from app.engine.scenario import ScenarioLibrary
from app.engine.state import DISTRESS_RULES, SimulationState, TurnDelta, band

A = HeuristicAnalyzer()


def test_analyzer_detects_topics(library: ScenarioLibrary) -> None:
    s = library.get("flood_parent")
    d = A.analyze("Where are you right now? What's the address?", s)
    assert "location" in d.topics_asked
    d = A.analyze("Is anyone hurt? Is everyone breathing?", s)
    assert "injuries" in d.topics_asked
    d = A.analyze("What number are you calling from? Your phone number please.", s)
    assert "callback" in d.topics_asked


def test_topics_only_counted_in_questions(library: ScenarioLibrary) -> None:
    s = library.get("flood_parent")
    instr = A.analyze("Take the kids and get to the garage roof.", s)
    assert "people" not in instr.topics_asked
    mixed = A.analyze("Stay upstairs. Is anyone hurt", s)  # no "?" but starts like a question
    assert mixed.topics_asked == {"injuries"}
    assert "location" in A.analyze("Tell me the street name", s).topics_asked


def test_analyzer_good_and_bad_instructions(library: ScenarioLibrary) -> None:
    s = library.get("flood_parent")
    good = A.analyze("Take the kids and get to the highest point, the garage roof.", s)
    assert good.good_instruction and not good.bad_instruction
    bad = A.analyze("Go downstairs and walk through the water to the car.", s)
    assert bad.bad_instruction


def test_analyzer_reassurance_and_hostility(library: ScenarioLibrary) -> None:
    s = library.get("flood_parent")
    d = A.analyze("Help is on the way, stay with me.", s)
    assert d.reassured and d.help_promised
    h = A.analyze("Just calm down and stop screaming.", s)
    assert h.hostile


def test_end_simulation_phrase(library: ScenarioLibrary) -> None:
    assert A.analyze("okay, end simulation", library.get("flood_parent")).ended_simulation


def test_facts_revealed_progressively(library: ScenarioLibrary) -> None:
    s = library.get("flood_parent")
    st = SimulationState.start(s)
    assert st.shareable_facts() == []
    assert "location" in st.hidden_topics()
    st.apply_turn(TurnDelta(topics_asked={"location"}), t=5)
    assert len(st.shareable_facts()) == 1 and "Canal Road" in st.shareable_facts()[0]
    st.apply_turn(TurnDelta(topics_asked={"location"}), t=10)
    assert any("number 14" in f for f in st.shareable_facts())
    assert st.location_first_asked_at == 5


def test_repeated_question_raises_distress(library: ScenarioLibrary) -> None:
    s = library.get("flood_parent")
    st = SimulationState.start(s)
    st.apply_turn(TurnDelta(topics_asked={"callback"}), t=1)
    before = st.distress
    st.apply_turn(TurnDelta(topics_asked={"callback"}), t=2)  # only one callback fact: exhausted
    assert st.distress == before + DISTRESS_RULES["repeated_question"]


def test_good_handling_calms_and_hostility_escalates(library: ScenarioLibrary) -> None:
    s = library.get("flood_parent")
    calm = SimulationState.start(s)
    calm.apply_turn(TurnDelta(reassured=True, good_instruction=True, gave_instruction=True), t=1)
    assert calm.distress < s.initial_distress
    angry = SimulationState.start(s)
    angry.apply_turn(TurnDelta(hostile=True), t=1)
    assert angry.distress > s.initial_distress


def test_distress_is_clamped(library: ScenarioLibrary) -> None:
    st = SimulationState.start(library.get("flood_parent"))
    for i in range(10):
        st.apply_turn(TurnDelta(hostile=True, bad_instruction=True), t=i)
    assert st.distress == 10
    assert st.max_distress_since is not None
    assert st.should_drop(st.max_distress_since + 25, hold_seconds=20)
    for i in range(20):
        st.apply_turn(TurnDelta(reassured=True, good_instruction=True), t=20 + i)
    assert st.distress == 0
    assert st.max_distress_since is None


def test_traits_only_apply_to_matching_scenarios(library: ScenarioLibrary) -> None:
    quake = SimulationState.start(library.get("quake_elder"))
    flood = SimulationState.start(library.get("flood_parent"))
    long_turn = TurnDelta(too_long=True, topics_asked={"location"})
    quake.apply_turn(long_turn, t=1)
    flood.apply_turn(long_turn, t=1)
    assert "too_long" in quake.history[-1].reasons
    assert "too_long" not in flood.history[-1].reasons


def test_timeline_events(library: ScenarioLibrary) -> None:
    st = SimulationState.start(library.get("flood_parent"))
    assert st.due_events(10) == []
    due = st.due_events(50)
    assert [e.id for e in due] == ["water_stairs"]
    st.fire_event(due[0], 50)
    assert st.due_events(50) == []
    assert st.take_cues() and st.take_cues() == []


def test_correction_only_adds() -> None:
    h = TurnDelta(topics_asked={"location"}, reassured=True)
    l = TurnDelta(topics_asked={"location", "people"}, reassured=False, gave_instruction=True)
    c = correction(h, l)
    assert c.topics_asked == {"people"} and c.gave_instruction and not c.reassured


def test_correction_does_not_count_turn(library: ScenarioLibrary) -> None:
    st = SimulationState.start(library.get("flood_parent"))
    st.apply_turn(TurnDelta(), t=1)
    assert st.counters["turns"] == 1
    assert st.apply_turn(TurnDelta(), t=2, correction=True) == []
    st.apply_turn(TurnDelta(topics_asked={"people"}), t=3, correction=True)
    assert st.counters["turns"] == 1
    assert "unproductive" not in st.history[-1].reasons


def test_bands() -> None:
    assert band(1) == "shaken but coherent"
    assert band(5) == "anxious and fragmented"
    assert band(8) == "panicking"
    assert band(9.5) == "hysterical"
