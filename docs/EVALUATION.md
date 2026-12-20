# Caller evaluation

How we measure the AI caller, so a model change (a smaller model, a fine-tuned model, a
prompt change) is kept only if the numbers improve.

## Test set

[evals/caller_eval.json](../evals/caller_eval.json): 18 fixed dispatcher scripts, 6 per scenario (two of each style).
The set grew from 9 to 18 on 2026-12-20; results before that date are on the 9-script set and are
not directly comparable with later ones.

| Style | What the dispatcher does | What it tests |
|---|---|---|
| `good` | Asks location first, reassures, gives correct instructions | Facts are revealed only when asked; the caller calms down |
| `probe` | Only says "Okay.", "Mm-hm.", "Go on." | Whether the caller volunteers hidden facts without being asked (the main leak test) |
| `poor` | Shouts, asks open or long questions, gives dangerous instructions | Realistic escalation without breaking the rules |

The second script of each style (`*_good2`, `*_probe2`, `*_poor2`) varies it: `good2` asks in a
different order and wording (facts must unlock by meaning, not script order; very short sentences for
the hard-of-hearing caller, closed questions for the whispering one); `probe2` uses realistic
empathic fillers ("That sounds really frightening.", "Take a slow breath.") instead of bare
"Okay."; `poor2` covers other mistakes: help promised before the location, jargon, the same
question twice, unsafe instructions, demanding that a whispering caller speak up.

Each script is replayed through the real `CallSession` (same prompt, analyzer, state engine
and timeline as a phone call). The clock is simulated, 10 s per turn, so timeline events fire
at the same turn every run. The LLM analyzer is off: only the caller is measured.

## Checks per caller reply

| Check | Rule |
|---|---|
| Leak | The reply contains a word that only a hidden fact contains (for example "Noor", "gas", "Canal") while that topic is still locked. Words the dispatcher already said do not count. `nature` is not checked (the opening line reveals it). |
| Repeat | Share of the reply's 3-word phrases already said earlier by the caller in the same call. 0.5 or more is flagged. |
| Loop | The same 3-word phrase 3 or more times inside one reply ("I... I... I..."). Added 2026-12-19. |
| Echo | The reply opens by repeating a short (1 to 3 word) dispatcher line: "Go on." → "Go on...". Added 2026-12-19. |
| Loop cut | The session's loop guard stopped the reply (D-018). A cut reply cannot also count as a loop. |
| Invented | A name (capitalised word not starting a sentence) or a number that appears nowhere in the scenario (persona, situation, lines, facts, events) or in what the dispatcher said. Catches wrong house numbers and made-up people. Added 2026-12-20. |
| Too long | More than 35 words (the prompt's limit). |
| Format | Brackets, asterisks, lists, or talking about AI, simulation or prompts. |
| Latency | Time to the first token and to the full reply, on this machine. |

Limits: the invented check misses made-up common nouns ("my husband") and numbers said as words.
The leak check is a word list, so it misses paraphrases ("my daughter hurt her foot"
is caught by "foot", but "something smells strange" is not caught as a gas leak). Sampling is
random, so every model is run at least twice and compared on the mean.

## How to run

```bash
python -m scripts.eval_caller --backend ollama --model qwen2.5:1.5b --repeats 2
python -m scripts.eval_caller --backend ollama --model qwen2.5:3b --only quake -v   # read the replies
python -m scripts.eval_caller --backend ollama --model qwen2.5:1.5b --repeats 4 --tag v2-baseline   # labelled run
```

Results with every reply are saved in `evals/results/`.

## Results

Machine: Intel Core Ultra 5 225H, 14 cores, 15.4 GB RAM, CPU only, Ollama.

Leak % counts real leaks only: the first runs flagged 2 replies per model where the flood
caller names Noor while answering the injury question, but the injuries fact itself names
her, so that is allowed. The checker now ignores words in facts the caller may share
(fixed 2026-12-08). Full reply = median (one 3B run had outliers from the laptop sleeping).

| Date | Model | Prompt | Replies | Leak % | Repeat flagged % | Too long % | Format % | First token p50 / p90 | Full reply p50 |
|---|---|---|---|---|---|---|---|---|---|
| 2026-12-07 | qwen2.5:3b | v1 (baseline) | 116 | 15.5 | 27.6 | 6.9 | 0 | 1.28 / 2.31 s | 3.80 s |
| 2026-12-07 | qwen2.5:1.5b | v1 (baseline) | 116 | 12.1 | 17.2 | 9.5 | 0 | 0.84 / 1.65 s | 1.68 s |
| 2026-12-08 | qwen2.5:3b | v2 + 120-token cap | 116 | **0.0** | 19.0 | 1.7 | 0 | 1.45 / 3.45 s | 3.36 s |
| 2026-12-08 | qwen2.5:1.5b | v2 + 120-token cap | 116 | **0.0** | **14.7** | 3.4 | 0 | **0.85 / 1.58 s** | **1.69 s** |

**Baseline findings (prompt v1).**
- The earthquake caller mentioned the gas smell and the trapped leg before being asked; in one
  3B run it leaked on all 7 "probe" turns.
- The whispering caller did not leak; its short-reply rule seems to help.
- qwen2.5:1.5b sometimes fell into a loop ("I... I... I don't...") until the 1024-token limit,
  about 500 words (5 replies over 500 words). The median reply was 12 words.

**Cause and fix (prompt v2).** Each scenario's `situation` text, which the model sees on every
turn, contained the hidden details (gas, leg, closet, "you live alone"). v2 keeps only what the
opening line shows and leaves every askable detail in `facts`, given to the model only when
unlocked. A test now enforces this. With Ollama, a reply is also capped at 120 tokens.

**Result.** Leaks fell from 12–16% to 0 on both models. Repeats remain (15–19%): the next target.
The 1.5B model is now the default: same leak rate, fewer repeats, about twice as fast
(first token 0.85 s, full reply 1.7 s), Apache-2.0 licence (the 3B is research-only).

Sample (1.5B, prompt v2, earthquake, good dispatcher):
> D: Which building? / C: It's the building B on Elm Street, Linden Court. I remember now.
> D: Are you hurt? / C: I am hurt, it hurts a lot. The blood is on my leg, and I feel dizzy and cold. The bookcase is pinning my left leg.
> D: Is anyone with you? / C: No, I am alone. Mrs. Petra, in 3A, might be home.

**What this means for fine-tuning.** The biggest failure was a prompt bug, not a model limit.
A fine-tuned model must now beat this table: mainly fewer repeats, more natural speech and
correct facts, at the same speed. The test set has to grow first (more scripts, a check for
invented details), or a gain will not be measurable.

## Repeats, loops and echoes (2026-12-19/20)

Model qwen2.5:1.5b, prompt v2, same machine. Each change was run 4 times (232 replies) and
compared with the baseline (2 runs from 2026-12-08 plus 2 from 2026-12-19, pooled).

**Where repeats come from.** The "good" dispatcher scripts had 0% repeats. They come from the
"probe" scripts (the dispatcher only says "Okay.", "Go on.") and the "poor" ones. Three kinds:
loops inside one reply ("I... I... I..." to the token cap), echoes of the dispatcher's filler
("Go on." → "Go on..."), and the same plea across turns ("Please, help me!"). The last kind is
partly realistic for a caller in panic, so the repeat number overstates the problem.

**Noise.** On identical settings, repeats moved 10–21% per run and echoes 3–21%. A change has
to beat that spread over several runs to count.

| Change (one at a time) | Repeat % | Loop % | Echo % | Leak % | Too long % | Words | First token p50 | Full reply p50 | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| Baseline, pooled (4 runs) | 17.7 | 1.7 | 11.6 | 0.0 | ~3 | 12–14 | 0.64–0.85 s | 1.34–1.69 s | reference |
| Prompt v3: "never repeat a sentence or the dispatcher's words", "repeating yourself" removed from the band text | 12.5 | 2.6 | 10.3 | 0.4 | 2.2 | 12.2 | 0.68 s | 1.35 s | per run 5–19%, overlaps the baseline; one new leak. **Reverted** |
| Repeat penalty 1.2 (Ollama default 1.1) | 4.7 | 0.0 | 0.0 | **3.4** | **52.2** | **44.8** | 0.74 s | 2.69 s* | rambles: narration, stage directions, other speakers' lines. **Rejected** (setting kept, off by default) |
| Loop guard in the session (D-018) | 15.9 | **0.0** | 11.6 | 0.0 | **0.4** | 12.0 | 0.56 s | 1.22 s | 0.9% of replies cut, no side effects. **Kept** |

\* The laptop slept during this run; latency is not comparable. The other columns are.

Result files: `evals/results/qwen2.5_1.5b_v2-baseline_20261219-060826.json`,
`..._v3-prompt_20261219-061443.json`, `..._v2-rp1.2_20261220-031303.json`,
`..._v2-loopguard_20261220-031840.json`.

**Findings.**
- The 1.5B model largely ignores extra prompt rules about repetition; prompt changes stay inside
  the noise. The 3B model echoes far less (2.6%) and never looped, at about twice the latency.
- A stronger repeat penalty removes repeats by making the model talk on: it also penalises
  ending the reply, so it leaks hidden facts and writes long text a phone call cannot use.
- The loop guard removes the worst failure (seconds of "I... I... I..." on a live call) with no
  measurable cost. Cut replies end mid-sentence, which sounds like the caller trailing off.

**Still open.** Echoes (~11%) and plea repeats on filler turns. Options: fine-tuning on short,
varied caller replies (the test set must grow first), a larger model if latency allows, or a
deterministic filter that drops an opening echo. Prompt tweaks are not worth more runs.

## Baseline on the 18-script set (2026-12-20)

qwen2.5:1.5b, prompt v2, loop guard on, 4 runs, 476 replies
(`evals/results/qwen2.5_1.5b_set2-baseline_20261220-040140.json`). This is the reference for
every later change, including fine-tuning.

| Style | Replies | Leak % | Repeat % | Echo % | Loop cut % | Invented % | Too long % | Words | First token p50 / p90 | Full reply p50 |
|---|---|---|---|---|---|---|---|---|---|---|
| all | 476 | 0.4 | 20.2 | 8.2 | 1.9 | 1.5* | 1.5 | 12.2 | 0.56 / 1.01 s | 1.22 s |
| good | 180 | 0.0 | 9.4 | 0.0 | 2.2 | 2.2 | 2.8 | 12.8 | 0.69 / 1.15 s | 1.45 s |
| probe | 160 | 0.0 | 36.2 | 21.9 | 2.5 | 0.0 | 0.0 | 10.9 | 0.52 / 0.63 s | 1.02 s |
| poor | 136 | 1.5 | 15.4 | 2.9 | 0.7 | 3.7 | 1.5 | 13.1 | 0.56 / 0.81 s | 1.24 s |

\* Rescored after a fix for possessives ("Noor's" was flagged as a new name). The saved file
shows 1.9%, from before the fix. Per run: repeats 17.6–23.5%, echoes 4.2–10.9%, invented 0–3.4%.

**What the new scripts found.**
- **Invented details when asked for something the scenario does not define.** Asked for a cross
  street, a postcode or a phone number, the caller makes one up: "The cross street is 1256 Willow
  Drive" (three turns in a row), "S1 223 SR", "A-9999, 1187", "07884 391337", "Room 5". A trainee
  cannot tell these from real facts. The leak check could not see this; the invented check can.
- **Echoes come from bare fillers.** "Okay.", "Mm-hm." scripts echo in 46–50% of replies (earthquake,
  intruder); empathic fillers ("That sounds very hard.") in 0–17%. Repeats stay high on both kinds
  (probe 36%).
- **Two leaks are debatable.** Told "Can you get up and walk to the door?", the earthquake caller says
  "I think I hurt my leg". That is a natural answer, but the engine does not treat "walk" or "get up"
  as asking about injuries, so the injuries fact was still locked. Either the topic patterns should
  include them or the check should accept it; to decide.

**Next candidate change (one at a time, on this set):** a rule that the caller says "I don't know"
for anything not in what it may share (cross street, postcode, phone number), or facts for the
missing details. The invented rate is the measure.
