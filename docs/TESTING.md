# Testing

## How to run

```bash
conda activate dispatch-drill
python -m pytest -q
```

All automated tests are offline and free: the LLM is a scripted fake (`tests/conftest.py: FakeLLM`),
time is a fake clock, the database is in-memory SQLite.

## Results log

| Date | What ran | Result |
|---|---|---|
| 2026-12-06 | Full suite, 57 tests, Python 3.12 (conda env `dispatch-drill`), Windows 11 | **57 passed**, three consecutive runs, no flakes |
| 2026-12-06 | `scripts/sim_cli.py --offline` with piped input (flood scenario) | Ran end to end: state changes, facts unlocked, heuristic debrief printed. Found and fixed a false positive (instructions mentioning "kids" counted as asking about people) |
| 2026-12-06 | Real uvicorn server (`LLM_BACKEND=offline`, port 8765) + `scripts/fake_twilio_client.py` over a real WebSocket | `/health` 200; signed setup accepted; two prompts streamed back with `last` flags; interrupt handled; `*` produced `end` with `reason=trainee_ended`; server closed the socket; debrief stored (heuristic, score 29) |
| 2026-12-07 | Full suite, 65 tests (adds `test_backends.py`, `test_llm_config.py`) | **65 passed** |
| 2026-12-07 | `scripts/bench_threads.py`, Ollama `qwen2.5:3b`, CPU only (Core Ultra 5 225H, 14 cores) | First token ~0.12 s warm; ~15 tok/s at 4, 8, 12 and 14 threads (no gain from more threads); cold load ~4.6 s; `localhost` instead of `127.0.0.1` added ~2 s |
| 2026-12-07 | `scripts/sim_cli.py`, flood scenario, Ollama `qwen2.5:3b`, heuristic analyzer | First token 0.24–2.3 s per turn (grows with context); facts unlocked by questions; distress fell 7 → 2. Quality issues: repeated phrases, kids' location volunteered before asked |
| 2026-12-07 | Same, with the LLM analyzer (hybrid) | First token 1.3–15.7 s: analyzer requests queue in front of the reply on one local Ollama. Rejected |
| 2026-12-07 | AI judge on a fixed transcript, Ollama `qwen2.5:3b` | 81 s, score 82; wrong evidence quote for location, scene safety marked not applicable, 3 passes downgraded for missing quotes. Rule-based judge now used with Ollama |
| 2026-12-08 | Full suite, 71 tests (adds `test_eval_caller.py`) | **71 passed** |
| 2026-12-08 | `scripts/eval_caller.py`, 9 scripts × 2 runs, qwen2.5:1.5b and 3b, before and after prompt v2 | Leaks 12–16% → 0 on both; 1.5B first token 0.85 s, full reply 1.7 s (median). Full table in docs/EVALUATION.md |
| 2026-12-19 | Full suite, 82 tests (adds `test_debrief_lookup.py`) | **82 passed** |
| 2026-12-19 | Twilio REST API with the real account (read-only checks, then one purchase attempt) | Account type Full, active, balance 25.00 USD, no numbers owned. Purchase refused: 401 code 20003, Trust Hub profile not approved |
| 2026-12-20 | Full suite, 87 tests (loop guard, repeat-penalty option, loop and echo checks) | **87 passed** |
| 2026-12-19/20 | `scripts/eval_caller.py`, qwen2.5:1.5b, 4 runs per change: baseline, prompt v3, repeat penalty 1.2, loop guard | Loop guard kept (loops 1.7% → 0, too long ~3% → 0.4%); prompt v3 inside the noise; penalty 1.2 rejected (52% too long, 3.4% leaks). Table in docs/EVALUATION.md |
| 2026-12-20 | Full suite, 88 tests (invented-details check, 18-script test set structure) | **88 passed** |
| 2026-12-20 | `scripts/eval_caller.py`, 18-script set, qwen2.5:1.5b, prompt v2 + loop guard, 4 runs (476 replies) | New baseline: leaks 0.4%, repeats 20.2%, echoes 8.2%, invented 1.5%, first token 0.56 s p50. Found invented cross streets, postcodes and phone numbers |

## What the tests cover

| File | Tests | Covers |
|---|---|---|
| `test_scenarios.py` | 5 | All scenario files load; required content; invalid regex and missing location rejected; unique digits |
| `test_state_and_analyzer.py` | 14 | Topic detection (questions only), good/bad instructions, reassurance, hostility, end phrase; progressive fact reveal; repeated questions; calming vs escalation; clamping and hang-up timer; trait rules; timeline; LLM corrections only add and do not count as turns; bands |
| `test_character.py` | 10 | Loop guard stops a third repeat across chunks and allows normal panic; Audio-tag filter across chunk boundaries, allowed tags, unclosed brackets; fixed lines; stable (cacheable) system prompt; director note content; trainee cannot forge a director note; silent turns; thinking settings per model |
| `test_session.py` | 13 | A looping reply is cut, ends with `last`, counted in `loop_cuts`; Streaming with `last` flag and latency recording; partial prompts; barge-in mid-stream keeps only heard words; barge-in after streaming truncates history; strict role alternation under overlapping prompts; unprompted speech on timeline events; silence nudges then hang-up; time limit; ending by phrase or `*`; LLM failure fallback line; hybrid analyzer called; final record |
| `test_evaluator.py` | 8 | Metrics; help promised before location flagged; tolerant quote matching; weighted score; heuristic judge; unverified pass downgraded; missing items fall back; LLM failure falls back |
| `test_backends.py` | 6 | Per-backend defaults (Ollama forces heuristic analyzer and judge, 127.0.0.1); Gemini model swap; factory picks the right client; Ollama NDJSON streaming and JSON replies against a mocked server; repeat penalty sent only on spoken replies, never on JSON; truncated JSON raises |
| `test_eval_caller.py` | 9 | Leak check (locked topics only, dispatcher's words ignored); repeat share; loop inside one reply; echo of a short dispatcher line; invented names and numbers (sentence starts, stoplist, persona age, whole numbers, possessives); 18 unique scripts, two per style per scenario; format check; every script's scenario and patterns exist; situation text holds no hidden facts; full offline run of the harness |
| `test_llm_config.py` | 2 | Anthropic key from settings reaches the SDK; key is read from `.env` and never appears in repr |
| `test_api.py` | 10 | Health; landing page; menu with disclaimer; ConversationRelay TwiML (wss URL, token, action); invalid digit; Twilio signature enforcement (403 without, 200 with a real signature); daily limit; closing message; forged relay token rejected; full call over the WebSocket to a stored debrief page, with no full phone number in the database |
| `test_debrief_lookup.py` | 11 | Stable unique 6-digit code per call; lookup pending then ready; wrong number; migration of an older database; failure limiter (per client, total, window); closing message speaks the code twice; `/call-ended` speaks the call's code; lookup form on the landing page; redirect to the debrief; malformed input not counted; rate limit returns 429 |

## Not tested yet (needs Twilio, a phone, or API spend)

- A real phone call through Twilio (week-1 tests T1, T3–T6).
- Real Claude responses: character quality, latency (T2), LLM analyzer and judge quality.
- Twilio signature validation behind a real tunnel (URL and proxy details).
- SMS delivery, especially to non-US numbers (SMS is off, see D-017).
- Whether the debrief code read out by Twilio's voice is clear enough to write down.
- Long calls, five parallel calls (planned load test, week 5).
- Real users: whether trainees find the callers believable and the scores fair (playtests, week 6).

## Evaluation plan for quality (to build in weeks 2–3)

- A fixed set of scripted trainee transcripts per scenario (good, average, poor handling), run
  through the evaluator; check scores rank good > average > poor, and repeat runs to measure noise.
- Analyzer accuracy: a labelled set of about 100 trainee utterances; measure precision and recall
  of the heuristic and hybrid analyzers per label.
