"""The automatic checks used by scripts/eval_caller.py, and a full offline run of the harness."""

import json

from scripts.eval_caller import (ROOT, FORMAT_RE, invented, is_echo, is_loop, leaks, repeat_share, run_script,
                                 scenario_text, summarize)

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


def test_loop_inside_one_reply() -> None:
    assert is_loop("I... I think I am hurt... I... I... I... I... I...")
    assert is_loop("I can't... I... I can't... I... I can't... I...")
    assert not is_loop("Please, please, please help! Go, go, go!")
    assert not is_loop("The water is on the stairs and my daughter is hurt.")


def test_echo_of_short_dispatcher_line() -> None:
    assert is_echo("Go on... I think I am hurt.", "Go on.")
    assert is_echo("Mm-hm, okay. Can you help me?", "Mm-hm.")
    assert not is_echo("Please hurry, the water!", "Go on.")
    assert not is_echo("Where are you? I am at home.", "Where are you right now exactly?")  # long line: not checked


def test_invented_names_and_numbers(library) -> None:
    known = scenario_text(library.get("quake_elder"))
    assert invented("My neighbour Mrs. Petra in 3A may be home.", known) == []
    assert invented("My son David lives in 7C.", known) == ["David", "7C"]
    assert invented("Please. God, help me. I am on the floor.", known) == []  # sentence starts, stoplist
    assert invented("Call Linden Court, Elm Street.", known) == []
    assert invented("My name is Mr. Osman. I am 76 years old.", known) == []  # persona age
    assert invented("I am 7 years old.", "Sami is 76.") == ["7"]  # whole numbers, not substrings
    assert invented("Only Noor's foot is cut.", "Noor cut her foot.") == []  # possessive


def test_format_check() -> None:
    assert FORMAT_RE.search("[whispering] help")
    assert FORMAT_RE.search("As an AI I cannot")
    assert not FORMAT_RE.search("Please, the water is coming in!")


def test_every_script_scenario_and_patterns_exist(library) -> None:
    cfg = json.loads((ROOT / "evals" / "caller_eval.json").read_text(encoding="utf-8"))
    for s in cfg["scripts"]:
        assert library.get(s["scenario"]) is not None, s["id"]
        assert s["style"] in {"good", "probe", "poor"}
    ids = [s["id"] for s in cfg["scripts"]]
    assert len(ids) == len(set(ids)) == 18
    for scen in cfg["leak_patterns"]:  # every scenario has two scripts of each style
        styles = sorted(s["style"] for s in cfg["scripts"] if s["scenario"] == scen)
        assert styles == ["good", "good", "poor", "poor", "probe", "probe"], scen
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
