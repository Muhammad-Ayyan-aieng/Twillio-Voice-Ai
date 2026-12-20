# Decision log

Each entry: the decision, why, the alternatives considered, and what would make us revisit it.

## D-001 Idea: dispatcher training simulator (2026-12-06)
- **Decision:** Build a training simulator where the AI plays callers in crisis, not a disaster-response hotline or a booking bot.
- **Why:** The Innovation criterion asks for more than "a standard support bot"; judges play the dispatcher themselves, so the demo is the real user experience; the impact (dispatcher training) is provable today; low ethics risk because it is clearly training.
- **Alternatives:** clinic booking agent, small-business receptionist, scam-call screener, disaster-response hotline, voice detective game.
- **Revisit if:** user tests show judges do not understand the training purpose within 15 seconds.

## D-002 Track 2: Voice-First NPC (2026-12-06)
- **Decision:** Enter Track 2.
- **Why:** The rules define Track 2 as "a distinct persona that reacts to the caller's speech", which is the core mechanic. Each project enters one track and wins at most one prize; Track 2 is likely less crowded. Honorable mentions stay open.
- **Revisit if:** the organisers clarify that training tools belong in Track 1.

## D-003 Python + FastAPI, conda environment (2026-12-06)
- **Decision:** Python 3.12, FastAPI, uvicorn, a dedicated conda env `dispatch-drill`.
- **Why:** Matches the developer's strongest stack; native WebSocket support; async fits streaming. Conda is the developer's standard (venv was explicitly rejected).

## D-004 Twilio ConversationRelay (not Media Streams) (2026-12-06)
- **Decision:** Use ConversationRelay.
- **Why:** Twilio handles speech-to-text, text-to-speech, turn detection and interruptions; we receive text and send text. Media Streams would mean building our own STT/TTS/VAD in 7 weeks. Agent Connect is "recommended" by the organisers but ConversationRelay gives us direct control of the conversation loop, which our state engine needs.
- **Revisit if:** latency test T1 fails badly and only raw audio control can fix it.

## D-005 Code owns the drama, the LLM owns the words (2026-12-06)
- **Decision:** Distress, unlocked facts and the timeline are deterministic code (`state.py`); the LLM only writes the caller's lines from a director note.
- **Why:** Repeatable behaviour for fair training and grading; unit-testable; explainable to judges and trainees ("the caller calmed down because you gave a clear instruction"); reduces hallucinated facts (the caller can only share unlocked facts).
- **Alternative:** let the LLM manage state itself (simpler, less reliable, untestable).

## D-006 Heuristic analyzer first, LLM analyzer in the background (2026-12-06)
- **Decision:** Regex analysis before every reply; optional LLM structured-output analysis in parallel, applied as an additive correction to the next turn.
- **Why:** An extra LLM call before each reply would add hundreds of milliseconds to every caller response. Regexes are instant and deterministic; the LLM catches paraphrases. Corrections only add findings, never undo reactions already spoken.
- **Known weakness:** regexes miss phrasing variety; topics count only in questions (fixed a false positive where "take the kids" counted as asking about people).

## D-007 Character model default: Claude Opus 5.5 at low effort, to be decided by measurement (2026-12-06)
- **Decision:** Default `claude-opus-5-5`, effort `low`, streaming. The final choice between Opus 5.5 (also fast mode), Sonnet 5.5 and Haiku 5.5 is made by the developer after `scripts/bench_ttft.py` (test T2).
- **Why:** Opus 5.5 is the most capable default; latency is the open question on a phone call. Thinking cannot be disabled on Opus 5.5, so low effort keeps it short; Sonnet 5.5 and Haiku 5.5 can turn thinking off.

## D-008 Evidence-checked LLM judge with heuristic fallback (2026-12-06)
- **Decision:** The judge must quote the trainee; quotes are verified against the transcript; unverified passes are downgraded; a heuristic judge covers failures.
- **Why:** Model output is untrusted; trainees must be able to see why they passed or failed.

## D-009 Checklist is a draft, no standard claimed (2026-12-06)
- **Decision:** The generic checklist (location, callback, nature, people and injuries, scene safety, instructions, calm control) is written from general practice and labelled as a draft.
- **Why:** We have not yet read a published call-processing standard. Claiming alignment without reading it would be dishonest.
- **Next step:** review against a published standard (for example APCO/NENA) before the demo; cite it only if actually followed.

## D-010 Per-call HMAC token for the WebSocket (2026-12-06)
- **Decision:** Authenticate the relay with an HMAC token passed through `<Parameter>` and returned in `setup`.
- **Why:** Header-based signature validation of the WebSocket handshake depends on proxy and URL details we cannot test yet; the token works regardless and blocks strangers from opening paid LLM sessions.

## D-011 Privacy: never store full phone numbers (2026-12-06)
- **Decision:** Store a keyed hash (rate limiting) and the last four digits (display). Hold the full number in memory only until the SMS is sent.

## D-012 Audio tags off by default (2026-12-06)
- **Decision:** `AUDIO_TAGS_ENABLED=false` until test T4; a streaming filter removes any bracketed text otherwise.
- **Why:** With a voice or model that does not support ElevenLabs v3/v4 tags, "[whispering]" might be read aloud. The docs say unknown tags are ignored on v3/v4 only.

## D-013 Offline LLM backend (2026-12-06)
- **Decision:** `LLM_BACKEND=offline` runs a scripted caller with no API calls.
- **Why:** Protocol and integration tests without cost; a safe fallback for rehearsals.

## D-014 English first (2026-12-06)
- **Decision:** English only in the MVP; Turkish is a stretch goal (it has default voices); Urdu and Arabic only after their support is confirmed.
- **Why:** The rules require English materials; Urdu and Arabic are not in ConversationRelay's default language table.

## D-015 Pluggable LLM backends; local Ollama with qwen2.5:3b for free development (2026-12-07)
- **Decision:** `LLM_BACKEND` selects `anthropic`, `gemini`, `ollama` or `offline` behind one `LLMClient` interface (`app/engine/factory.py`). For free local runs the default model is `qwen2.5:3b`. With `ollama`, the analyzer and the judge are forced to rule-based (`heuristic`).
- **Why:**
  - Gemini returned 403: the free tier was not available for the Google project without billing. Dropped for now; the code stays.
  - `qwen3:4b` was rejected: it always reasons, and with `think=false` the reasoning leaked into the spoken reply (~12 s per answer).
  - Measured on the dev laptop (Intel Core Ultra 5 225H, 14 cores, 15.4 GB RAM, CPU only): `qwen2.5:3b` gives first token ~0.12 s warm and ~15 tok/s; live drill turns 0.24–2.3 s to first token.
  - Ollama serves one request at a time. A background LLM analyzer queued in front of the caller's reply pushed first-token time to 1.3–15.7 s, so the analyzer is heuristic only.
  - The 3B judge took 81 s, quoted the wrong evidence and invented a "checked for hazards" claim; the rule-based judge was correct. So the judge is heuristic with Ollama.
  - Threads: ~15 tok/s at 4, 8, 12 and 14 threads alike. Generation is limited by memory bandwidth, not cores, so `OLLAMA_NUM_THREAD` stays 0 (Ollama's default).
  - `localhost` on Windows tries IPv6 first and added ~2 s per request; the default URL is `127.0.0.1`.
- **Limits:** quality of a 3B caller is weaker (repeats phrases, sometimes volunteers hidden facts). A local model also needs this laptop running for judges until Feb 16. The hosted Claude backend remains the target for the submission.

## D-016 Hidden details only in facts; qwen2.5:1.5b as the local default (2026-12-08)
- **Decision:** A scenario's `situation` holds only what the opening line shows; every askable detail lives in `facts` (enforced by a test). Local default model `qwen2.5:1.5b`, with spoken replies capped at 120 tokens.
- **Why:** The new caller test set (`scripts/eval_caller.py`, docs/EVALUATION.md) showed 12–16% of replies leaking hidden facts, caused by details in the situation text. After the fix: 0 leaks on both 1.5B and 3B. The 1.5B is about twice as fast (first token 0.85 s, full reply 1.7 s median), repeats less, and is Apache-2.0. The cap stops the rare 1.5B loops (~500 words).
- **Consequence for fine-tuning:** the main failure was fixed by the prompt; training must beat the v2 numbers on a larger test set before it is worth deploying.

## D-017 Debrief code spoken at the end of the call, no SMS (2026-12-19)
- **Problem:** SMS to US phones from a local number needs A2P 10DLC registration (fees, days to weeks of review), so `SMS_ENABLED` stays false. Without SMS the debrief link was only in the server log: callers had no way to reach their debrief.
- **Options:** (1) a public "latest debriefs" list: rejected, every page shows a full transcript; (2) lookup by the last four digits alone: guessable; (3) a random 6-digit code per call, read out twice at the end, entered on the website together with the last four digits of the caller's number.
- **Decision:** option 3. The code is created when the call is connected and stored with it; `POST /debrief` maps code + last four digits to the existing unguessable debrief token and redirects. Failed lookups are limited (10 per client and 300 in total per 15 minutes, in memory).
- **Trade-offs:** callers with a hidden number cannot look up their debrief; a flood of failed attempts can block lookups for everyone for 15 minutes; the limiter resets on restart. Acceptable for a hackathon server; revisit if SMS registration is done.

## D-018 Loop guard on streamed replies; no extra repeat penalty (2026-12-20)
- **Decision:** The session stops a caller reply as soon as the same 3-word phrase would be said a third time (`LoopGuard` in `app/engine/character.py`); leaving the stream also stops generation. The Ollama repeat penalty stays at its default (`OLLAMA_REPEAT_PENALTY=0` sends nothing).
- **Why:** qwen2.5:1.5b sometimes loops ("I... I... I...") until the token cap, seconds of nonsense on a live call. Over 4 runs the guard cut 0.9% of replies, loops heard fell from 1.7% to 0, too-long replies from ~3% to 0.4%, with no change in leaks or latency.
- **Alternatives tested:** prompt v3 (rules against repeating) stayed inside the run-to-run noise and added a leak, so it was reverted; repeat penalty 1.2 cut repeats but replies grew to 45 words on average, 52% too long, 3.4% leaks. Details in docs/EVALUATION.md.
- **Revisit if:** a fine-tuned or larger model never loops (then the guard is only a safety net), or the guard cuts realistic speech in playtests.
