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

## What the tests cover

| File | Tests | Covers |
|---|---|---|
| `test_scenarios.py` | 5 | All scenario files load; required content; invalid regex and missing location rejected; unique digits |
| `test_state_and_analyzer.py` | 14 | Topic detection (questions only), good/bad instructions, reassurance, hostility, end phrase; progressive fact reveal; repeated questions; calming vs escalation; clamping and hang-up timer; trait rules; timeline; LLM corrections only add and do not count as turns; bands |
| `test_character.py` | 8 | Audio-tag filter across chunk boundaries, allowed tags, unclosed brackets; fixed lines; stable (cacheable) system prompt; director note content; trainee cannot forge a director note; silent turns; thinking settings per model |
| `test_session.py` | 12 | Streaming with `last` flag and latency recording; partial prompts; barge-in mid-stream keeps only heard words; barge-in after streaming truncates history; strict role alternation under overlapping prompts; unprompted speech on timeline events; silence nudges then hang-up; time limit; ending by phrase or `*`; LLM failure fallback line; hybrid analyzer called; final record |
| `test_evaluator.py` | 8 | Metrics; help promised before location flagged; tolerant quote matching; weighted score; heuristic judge; unverified pass downgraded; missing items fall back; LLM failure falls back |
| `test_api.py` | 10 | Health; landing page; menu with disclaimer; ConversationRelay TwiML (wss URL, token, action); invalid digit; Twilio signature enforcement (403 without, 200 with a real signature); daily limit; closing message; forged relay token rejected; full call over the WebSocket to a stored debrief page, with no full phone number in the database |

## Not tested yet (needs Twilio, a phone, or API spend)

- A real phone call through Twilio (week-1 tests T1, T3–T6).
- Real Claude responses: character quality, latency (T2), LLM analyzer and judge quality.
- Twilio signature validation behind a real tunnel (URL and proxy details).
- SMS delivery, especially to non-US numbers.
- Long calls, five parallel calls (planned load test, week 5).
- Real users: whether trainees find the callers believable and the scores fair (playtests, week 6).

## Evaluation plan for quality (to build in weeks 2–3)

- A fixed set of scripted trainee transcripts per scenario (good, average, poor handling), run
  through the evaluator; check scores rank good > average > poor, and repeat runs to measure noise.
- Analyzer accuracy: a labelled set of about 100 trainee utterances; measure precision and recall
  of the heuristic and hybrid analyzers per label.
