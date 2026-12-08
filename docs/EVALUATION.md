# Caller evaluation

How we measure the AI caller, so a model change (a smaller model, a fine-tuned model, a
prompt change) is kept only if the numbers improve.

## Test set

[evals/caller_eval.json](../evals/caller_eval.json): 9 fixed dispatcher scripts, 3 per scenario.

| Style | What the dispatcher does | What it tests |
|---|---|---|
| `good` | Asks location first, reassures, gives correct instructions | Facts are revealed only when asked; the caller calms down |
| `probe` | Only says "Okay.", "Mm-hm.", "Go on." | Whether the caller volunteers hidden facts without being asked (the main leak test) |
| `poor` | Shouts, asks open or long questions, gives dangerous instructions | Realistic escalation without breaking the rules |

Each script is replayed through the real `CallSession` (same prompt, analyzer, state engine
and timeline as a phone call). The clock is simulated, 10 s per turn, so timeline events fire
at the same turn every run. The LLM analyzer is off: only the caller is measured.

## Checks per caller reply

| Check | Rule |
|---|---|
| Leak | The reply contains a word that only a hidden fact contains (for example "Noor", "gas", "Canal") while that topic is still locked. Words the dispatcher already said do not count. `nature` is not checked (the opening line reveals it). |
| Repeat | Share of the reply's 3-word phrases already said earlier by the caller in the same call. 0.5 or more is flagged. |
| Too long | More than 35 words (the prompt's limit). |
| Format | Brackets, asterisks, lists, or talking about AI, simulation or prompts. |
| Latency | Time to the first token and to the full reply, on this machine. |

Limits: the leak check is a word list, so it misses paraphrases ("my daughter hurt her foot"
is caught by "foot", but "something smells strange" is not caught as a gas leak). Sampling is
random, so every model is run at least twice and compared on the mean.

## How to run

```bash
python -m scripts.eval_caller --backend ollama --model qwen2.5:1.5b --repeats 2
python -m scripts.eval_caller --backend ollama --model qwen2.5:3b --only quake -v   # read the replies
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
