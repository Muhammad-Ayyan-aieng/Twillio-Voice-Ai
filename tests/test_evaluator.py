from app.engine.scenario import ScenarioLibrary
from app.evaluation.evaluator import Evaluator, compute_metrics, quote_in_transcript, score, ItemResult
from app.records import CallRecord, TranscriptEntry

from .conftest import FakeLLM


def _record(**kw) -> CallRecord:
    r = CallRecord(call_sid="CA1", scenario_id="flood_parent", caller_number="+1555", started_at=0.0)
    r.transcript = [
        TranscriptEntry(0, "caller", "Help, the water is coming in!"),
        TranscriptEntry(4, "trainee", "Where are you? What's your address?"),
        TranscriptEntry(6, "caller", "Canal Road, near the water tower."),
        TranscriptEntry(9, "trainee", "Help is on the way. Take the kids and get to the garage roof."),
    ]
    r.duration = 60
    r.distress_history = [{"t": 0, "value": 7, "delta": 0, "reasons": ["start"]},
                          {"t": 9, "value": 4.5, "delta": -2.5, "reasons": ["reassured"]}]
    r.counters = {"turns": 2, "reassured": 1, "good_instruction": 1, "instruction": 1}
    r.asked_counts = {"location": 2}
    r.location_first_asked_at = 4
    r.help_promised_at = 9
    r.turn_latencies_ms = [800, 900, 2000]
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def test_metrics() -> None:
    m = compute_metrics(_record())
    assert m["time_to_location_question_s"] == 4
    assert m["promised_help_before_location"] is False
    assert m["peak_distress"] == 7 and m["final_distress"] == 4.5
    assert m["median_response_latency_ms"] == 900


def test_help_before_location_flagged() -> None:
    m = compute_metrics(_record(location_first_asked_at=None))
    assert m["promised_help_before_location"] is True


def test_quote_matching_is_tolerant_to_punctuation_and_case() -> None:
    text = "Where are you? What's your address?"
    assert quote_in_transcript("where are you", text)
    assert quote_in_transcript("What's your address", text)
    assert not quote_in_transcript("I am sending help", text)
    assert not quote_in_transcript("", text)


def test_score_weighting() -> None:
    items = [ItemResult("a", "A", 2, "pass", ""), ItemResult("b", "B", 1, "fail", ""),
             ItemResult("c", "C", 1, "not_applicable", "")]
    assert score(items) == 67


async def test_heuristic_judge_when_no_llm(library: ScenarioLibrary) -> None:
    ev = Evaluator(None, "m", "low")
    d = await ev.evaluate(_record(), library.get("flood_parent"))
    assert d.method == "heuristic"
    verdicts = {i.id: i.verdict for i in d.items}
    assert verdicts["location"] == "pass"
    assert verdicts["callback"] == "fail"
    assert verdicts["control"] == "pass"
    assert verdicts["flood_safe_refuge"] == "pass"
    assert 0 < d.score < 100


async def test_llm_judge_unverified_pass_is_downgraded(library: ScenarioLibrary) -> None:
    scenario = library.get("flood_parent")
    ids = [i.id for i in Evaluator(None, "m", "low").checklist(scenario)]
    items = [{"id": i, "verdict": "pass", "evidence_quote": "Where are you?", "feedback": "good"} for i in ids]
    items[1] = {"id": ids[1], "verdict": "pass", "evidence_quote": "Call me back on this number", "feedback": "x"}
    llm = FakeLLM(json_reply={"items": items, "summary": "s", "top_strength": "a", "top_improvement": "b"})
    d = await Evaluator(llm, "m", "low").evaluate(_record(), scenario)
    assert d.method == "llm"
    by_id = {i.id: i for i in d.items}
    assert by_id[ids[0]].verdict == "pass" and by_id[ids[0]].evidence_verified
    assert by_id[ids[1]].verdict == "partial" and not by_id[ids[1]].evidence_verified
    assert any("downgraded" in n for n in d.notes)
    # The judge prompt includes the hidden truth and the transcript.
    prompt = llm.json_calls[0]["messages"][0]["content"]
    assert "Canal Road" in prompt and "<transcript>" in prompt


async def test_llm_judge_missing_item_falls_back(library: ScenarioLibrary) -> None:
    llm = FakeLLM(json_reply={"items": [], "summary": "s", "top_strength": "a", "top_improvement": "b"})
    d = await Evaluator(llm, "m", "low").evaluate(_record(), library.get("flood_parent"))
    assert d.method == "llm" and len(d.notes) == len(d.items)


async def test_llm_failure_falls_back_to_heuristic(library: ScenarioLibrary) -> None:
    d = await Evaluator(FakeLLM(fail_json=True), "m", "low").evaluate(_record(), library.get("flood_parent"))
    assert d.method == "heuristic"
