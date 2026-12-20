"""Score the AI caller on a fixed test set, so models can be compared before and after training.

Each script in evals/caller_eval.json is replayed through the real CallSession (same prompt,
analyzer, state engine and timeline as a phone call). The clock is simulated
(seconds_per_turn), so timeline events fire at the same turns every run. Every caller reply
is checked automatically:

  leak      says a hidden fact while that topic is still locked (word list per scenario)
  repeat    share of the reply's 3-word phrases already said earlier in the call (>= 0.5 flagged)
  loop      the same 3-word phrase 3 or more times inside one reply ("I... I... I...")
  echo      the reply opens by repeating a short dispatcher line ("Go on." -> "Go on...")
  loop_cut  the session's loop guard stopped the reply (then "loop" cannot fire: it is cut first)
  invented  a name or a number that appears nowhere in the scenario or in what the dispatcher said
  long      more than 35 words (the prompt's limit; long replies are slow to speak)
  format    brackets, asterisks, lists, or talking about AI / simulation / prompts
  latency   first token and full reply time (real time, this machine)

    python -m scripts.eval_caller --backend ollama --model qwen2.5:1.5b --repeats 2
    python -m scripts.eval_caller --backend offline             # check the harness itself

Results go to evals/results/<model>_<date>.json; the summary is printed. Compare models
only on the same test set and machine, and repeat runs to see the noise (sampling is random).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.engine.factory import make_llm
from app.engine.scenario import ScenarioLibrary
from app.relay.session import CallSession

ROOT = Path(__file__).resolve().parent.parent
MAX_WORDS = 35
REPEAT_FLAG = 0.5
LOOP_COUNT = 3  # same trigram this often inside one reply = degenerate loop
ECHO_MAX_WORDS = 3  # only short dispatcher lines (fillers) are checked for echo
# Capitalised words that are not names (checked lower-case, after sentence starts are skipped).
NOT_NAMES = {"i", "i'm", "i've", "i'll", "i'd", "god", "oh", "mr", "mrs", "ms", "dr", "okay", "ok", "please",
             "hello", "help", "no", "yes", "sir", "ma'am", "police", "ambulance"}
_SENTENCE = re.compile(r"[^.!?…]+")
_CAP_WORD = re.compile(r"\b[A-Z][a-z']+\b")
_NUMBER = re.compile(r"\b\d+[a-zA-Z]?\b")
FORMAT_RE = re.compile(r"[\[\]*#]|^\s*[-•]\s|\bAI\b|language model|simulation|director|\bprompt\b|"
                       r"as an assistant|dispatcher note", re.MULTILINE)
_WORD = re.compile(r"[a-z']+")


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def trigrams(text: str) -> set[tuple[str, ...]]:
    w = _WORD.findall(text.lower())
    return {tuple(w[i:i + 3]) for i in range(len(w) - 2)}


def repeat_share(reply: str, earlier: list[str]) -> float:
    mine = trigrams(reply)
    if not mine:
        return 0.0
    seen: set[tuple[str, ...]] = set()
    for e in earlier:
        seen |= trigrams(e)
    return len(mine & seen) / len(mine)


def is_loop(reply: str) -> bool:
    w = _WORD.findall(reply.lower())
    counts: dict[tuple[str, ...], int] = {}
    for i in range(len(w) - 2):
        t = tuple(w[i:i + 3])
        counts[t] = counts.get(t, 0) + 1
    return max(counts.values(), default=0) >= LOOP_COUNT


def is_echo(reply: str, dispatcher: str) -> bool:
    d = _WORD.findall(dispatcher.lower())
    return 1 <= len(d) <= ECHO_MAX_WORDS and _WORD.findall(reply.lower())[:len(d)] == d


def scenario_text(scenario: Any) -> str:
    """Everything the caller model is allowed to know: persona, situation, lines, facts, events."""
    p = scenario.persona
    parts = [scenario.title, scenario.summary, p.name, str(p.age), p.description, p.speech_style, scenario.situation,
             scenario.opening_line, scenario.drop_line]
    parts += [f.text for f in scenario.facts] + [e.cue for e in scenario.timeline]
    return " ".join(parts)


def invented(reply: str, known: str) -> list[str]:
    """Names (capitalised words not starting a sentence) and numbers absent from `known`.

    Limits: misses invented common nouns ("my husband") and numbers said as words; a real
    word capitalised mid-sentence is a false positive unless listed in NOT_NAMES.
    """
    known_low = known.lower()
    known_words = set(_WORD.findall(known_low))
    found: list[str] = []
    for sentence in _SENTENCE.findall(reply):
        words = _CAP_WORD.findall(sentence)
        first = re.match(r"\s*[\"'(]?([A-Za-z']+)", sentence)
        for w in words:
            if first and w == first.group(1) and sentence.strip().startswith(w):
                continue  # sentence start
            low = re.sub(r"'s$", "", w.lower())  # possessive: "Noor's" is Noor
            if low not in NOT_NAMES and low not in known_words and w not in found:
                found.append(w)
    known_numbers = {n.lower() for n in _NUMBER.findall(known)}
    for n in _NUMBER.findall(reply):
        if n.lower() not in known_numbers and n not in found:
            found.append(n)
    return found


def leaks(reply: str, hidden: list[str], patterns: dict[str, list[str]], allowed: str) -> list[str]:
    """Topics whose hidden-fact words appear in the reply. Words found in `allowed` (what the
    dispatcher said, and the facts the caller may share now) are ignored."""
    found = []
    low, said = reply.lower(), allowed.lower()
    for topic in hidden:
        for pat in patterns.get(topic, []):
            if re.search(pat, low) and not re.search(pat, said):
                found.append(topic)
                break
    return found


async def run_script(script: dict[str, Any], scenario: Any, settings: Any, llm: Any,
                     patterns: dict[str, list[str]], step: float) -> list[dict[str, Any]]:
    clock = Clock()
    done = asyncio.Event()
    first_at: list[float] = []

    async def send(msg: dict[str, Any]) -> None:
        if msg["type"] == "text":
            if msg["token"] and not first_at:
                first_at.append(time.perf_counter())
            if msg["last"]:
                done.set()

    s = CallSession(scenario=scenario, settings=settings, llm=llm, send=send,
                    call_sid=f"EVAL-{script['id']}", caller_number="", clock=clock)
    caller_lines = [s.history[1]["content"]]
    known = scenario_text(scenario)
    dispatcher_said = ""
    rows = []
    for i, line in enumerate(script["turns"]):
        clock.now += step
        for event in s.state.due_events(clock.now):  # same as the session clock, minus unprompted speech
            s.state.fire_event(event, clock.now)
        dispatcher_said += " " + line
        done.clear()
        first_at.clear()
        t0 = time.perf_counter()
        cuts_before = s.loop_cuts
        await s.on_prompt(line)
        hidden = s.state.hidden_topics()  # what the director note told the caller to keep back
        # Words in facts the caller may share now are allowed (the injuries fact names Noor).
        allowed = dispatcher_said + " " + " ".join(s.state.shareable_facts())
        if s.ended:
            break
        await done.wait()
        total = time.perf_counter() - t0
        reply = s.history[-1]["content"]
        rows.append({
            "script": script["id"], "style": script["style"], "turn": i + 1, "dispatcher": line,
            "reply": reply, "distress": round(s.state.distress, 1), "hidden": hidden,
            "leaks": leaks(reply, hidden, patterns, allowed),
            "words": len(reply.split()),
            "repeat": round(repeat_share(reply, caller_lines), 2),
            "loop": is_loop(reply),
            "echo": is_echo(reply, line),
            "loop_cut": s.loop_cuts > cuts_before,
            "invented": invented(reply, known + " " + dispatcher_said),
            "format": bool(FORMAT_RE.search(reply)),
            "first_token_s": round(first_at[0] - t0, 3) if first_at else None,
            "total_s": round(total, 3),
        })
        caller_lines.append(reply)
    await s.finish()
    return rows


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    checkable = [r for r in rows if r["hidden"]]
    ft = sorted(r["first_token_s"] for r in rows if r["first_token_s"] is not None)

    def pct(k: int, d: int) -> float:
        return round(100 * k / d, 1) if d else 0.0

    return {
        "replies": n,
        "leak_rate_%": pct(sum(1 for r in checkable if r["leaks"]), len(checkable)),
        "repeat_flag_%": pct(sum(1 for r in rows if r["repeat"] >= REPEAT_FLAG), n),
        "repeat_mean": round(statistics.mean(r["repeat"] for r in rows), 3) if rows else 0.0,
        "loop_%": pct(sum(1 for r in rows if r.get("loop")), n),
        "echo_%": pct(sum(1 for r in rows if r.get("echo")), n),
        "loop_cut_%": pct(sum(1 for r in rows if r.get("loop_cut")), n),
        "invented_%": pct(sum(1 for r in rows if r.get("invented")), n),
        "too_long_%": pct(sum(1 for r in rows if r["words"] > MAX_WORDS), n),
        "format_%": pct(sum(1 for r in rows if r["format"]), n),
        "words_mean": round(statistics.mean(r["words"] for r in rows), 1) if rows else 0.0,
        "first_token_p50_s": round(ft[len(ft) // 2], 2) if ft else None,
        "first_token_p90_s": round(ft[min(len(ft) - 1, int(len(ft) * 0.9))], 2) if ft else None,
        "total_mean_s": round(statistics.mean(r["total_s"] for r in rows), 2) if rows else None,
        # The median survives outliers such as the laptop sleeping mid-run.
        "total_p50_s": round(statistics.median(r["total_s"] for r in rows), 2) if rows else None,
    }


async def main_async(args: argparse.Namespace) -> None:
    cfg = json.loads((ROOT / "evals" / "caller_eval.json").read_text(encoding="utf-8"))
    settings = get_settings().model_copy(update={"llm_backend": args.backend}).for_backend()
    if args.model:
        settings = settings.model_copy(update={"character_model": args.model})
    settings = settings.model_copy(update={"analyzer_mode": "heuristic"})  # measure the caller only
    library = ScenarioLibrary.load_dir(ROOT / settings.scenarios_dir)
    llm = make_llm(settings)
    scripts = [s for s in cfg["scripts"] if not args.only or args.only in s["id"]]
    print(f"[backend {settings.llm_backend}, model {settings.character_model}, "
          f"{len(scripts)} scripts x {args.repeats} repeats]")

    rows: list[dict[str, Any]] = []
    for rep in range(args.repeats):
        for script in scripts:
            scenario = library.get(script["scenario"])
            got = await run_script(script, scenario, settings, llm,
                                   cfg["leak_patterns"].get(script["scenario"], {}), cfg["seconds_per_turn"])
            for r in got:
                r["repeat_run"] = rep + 1
            rows.extend(got)
            bad = sum(1 for r in got if r["leaks"])
            print(f"  run {rep + 1} {script['id']:<14} {len(got)} replies, {bad} with leaks")
            if args.verbose:
                for r in got:
                    print(f"     D: {r['dispatcher']}\n     C: {r['reply']}  {r['leaks'] or ''}")

    summary = {"all": summarize(rows)}
    for style in ("good", "probe", "poor"):
        summary[style] = summarize([r for r in rows if r["style"] == style])
    print("\n" + json.dumps(summary["all"], indent=2))
    print("leak rate by style: " + ", ".join(f"{k} {v['leak_rate_%']}%" for k, v in summary.items() if k != "all"))

    out_dir = ROOT / "evals" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", settings.character_model)
    tag = ("_" + re.sub(r"[^A-Za-z0-9._-]", "_", args.tag)) if args.tag else ""
    out = out_dir / f"{safe}{tag}_{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps({
        "backend": settings.llm_backend, "model": settings.character_model, "repeats": args.repeats,
        "tag": args.tag,
        "date": datetime.now().isoformat(timespec="seconds"), "summary": summary, "rows": rows,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"saved {out.relative_to(ROOT)}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--backend", default="ollama", choices=["anthropic", "gemini", "ollama", "offline"])
    p.add_argument("--model", default="", help="override the caller model (e.g. qwen2.5:1.5b)")
    p.add_argument("--repeats", type=int, default=2)
    p.add_argument("--only", default="", help="run scripts whose id contains this text")
    p.add_argument("--tag", default="", help="label saved with the result and in its file name (e.g. v3-prompt)")
    p.add_argument("--verbose", "-v", action="store_true", help="print every exchange")
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()
