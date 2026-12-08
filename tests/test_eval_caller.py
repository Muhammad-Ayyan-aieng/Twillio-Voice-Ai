"""The automatic checks used by scripts/eval_caller.py, and a full offline run of the harness."""

import json

from scripts.eval_caller import ROOT, FORMAT_RE, leaks, repeat_share, run_script, summarize

from app.engine.llm import OfflineLLM


def test_leak_needs_locked_topic_and_ignores_dispatcher_words() -> None:
    pats = {"hazards": [r"\bgas\b"], "location": [r"\bcanal\b"]}
    assert leaks("I smell gas!", ["hazards"], pats, "okay") == ["hazards"]
    assert leaks("I smell gas!", [], pats, "okay") == []  # topic already unlocked
    assert leaks("Yes, gas!", ["hazards"], pats, "do you smell gas?") == []  # dispatcher said it


def test_repeat_share() -> None:
    assert repeat_share("please help us now", ["please help us now"]) == 1.0
    assert repeat_share("the water is rising", ["my leg hurts so much"]) == 0.0
    assert repeat_share("ok", ["ok"]) == 0.0  # too short to have 3-word phrases


def test_format_check() -> None:
    assert FORMAT_RE.search("[whispering] help")
    assert FORMAT_RE.search("As an AI I cannot")
    assert not FORMAT_RE.search("Please, the water is coming in!")


def test_every_script_scenario_and_patterns_exist(library) -> None:
    cfg = json.loads((ROOT / "evals" / "caller_eval.json").read_text(encoding="utf-8"))
    for s in cfg["scripts"]:
        assert library.get(s["scenario"]) is not None, s["id"]
        assert s["style"] in {"good", "probe", "poor"}
    for scen, topics in cfg["leak_patterns"].items():
        facts = {f.topic for f in library.get(scen).facts}
        assert set(topics) <= facts, scen


def test_situation_text_holds_no_hidden_facts(library) -> None:
    # The situation is in the system prompt from the first second. Hidden details placed
    # there leaked in 17% of replies (qwen2.5:3b, docs/EVALUATION.md); they belong in facts.
    cfg = json.loads((ROOT / "evals" / "caller_eval.json").read_text(encoding="utf-8"))
    for scen, topics in cfg["leak_patterns"].items():
        situation = library.get(scen).situation
        assert leaks(situation, list(topics), topics, "") == [], scen


async def test_harness_runs_offline(settings, library) -> None:
    cfg = json.loads((ROOT / "evals" / "caller_eval.json").read_text(encoding="utf-8"))
    script = cfg["scripts"][0]
    rows = await run_script(script, library.get(script["scenario"]), settings, OfflineLLM(),
                            cfg["leak_patterns"][script["scenario"]], cfg["seconds_per_turn"])
    assert len(rows) == len(script["turns"])
    assert rows[0]["hidden"]  # nothing unlocked before the first question was answered
    assert summarize(rows)["replies"] == len(rows)
