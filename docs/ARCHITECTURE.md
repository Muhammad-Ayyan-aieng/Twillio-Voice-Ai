# Architecture

Last updated: 2026-12-06 (v0.1.0)

## 1. Components

```mermaid
flowchart LR
    P[Trainee's phone] -- PSTN --> T[Twilio number]
    T -- POST /voice, /voice/select --> W[FastAPI webhooks]
    W -- TwiML: Gather menu, then Connect + ConversationRelay --> T
    T <-- WebSocket /relay: setup, prompt, interrupt, dtmf / text tokens, end --> S[CallSession]
    S --> H[HeuristicAnalyzer]
    S -. background .-> LA[LLMAnalyzer]
    S --> ST[SimulationState]
    S -- stream --> C[Claude: character]
    S -- on close --> E[Evaluator]
    E -- JSON schema --> J[Claude: judge]
    E --> DB[(SQLite)]
    E --> SMS[Twilio SMS]
    DB --> D[GET /debrief/token]
```

| Component | File | Responsibility |
|---|---|---|
| Webhooks | `app/main.py`, `app/twiml.py` | Validate Twilio signatures, apply limits, return menu and ConversationRelay TwiML |
| Relay endpoint | `app/main.py` (`/relay`) | Verify the per-call token in `setup`, create a `CallSession`, route messages, run the clock |
| CallSession | `app/relay/session.py` | Real-time logic of one call: replies, barge-in, unprompted speech, endings |
| SimulationState | `app/engine/state.py` | Distress, unlocked facts, timeline, counters. All rules in `DISTRESS_RULES` |
| Analyzers | `app/engine/analyzer.py` | What the trainee did: topics asked, reassurance, instructions, hostility |
| Character | `app/engine/character.py` | Stable system prompt per scenario, per-turn director note, audio-tag filter |
| LLM client | `app/engine/llm.py` | Anthropic SDK (streaming, structured outputs, caching, fallbacks); offline fake |
| Evaluator | `app/evaluation/` | Metrics, evidence-checked LLM judge, heuristic fallback |
| Storage | `app/storage.py` | Calls and debriefs; hashed numbers |
| Pages | `app/web.py` | Landing page, debrief page with inline SVG distress chart |

## 2. Call flow

```mermaid
sequenceDiagram
    participant Ph as Trainee phone
    participant Tw as Twilio
    participant App as FastAPI
    participant Ses as CallSession
    participant Cl as Claude
    Ph->>Tw: dial
    Tw->>App: POST /voice (signed)
    App-->>Tw: Say disclaimer + Gather menu
    Ph->>Tw: presses 1
    Tw->>App: POST /voice/select Digits=1
    App-->>Tw: Connect action=/call-ended, ConversationRelay(url, welcomeGreeting, voice, token param)
    Tw->>App: WS /relay
    Tw->>Ses: setup {callSid, customParameters{scenario, token}}
    Note over Tw,Ph: Twilio speaks welcomeGreeting (caller's opening line)
    Ph->>Tw: "Where are you?"
    Tw->>Ses: prompt {voicePrompt, last:true}
    Ses->>Ses: heuristic analysis, apply_turn (unlock location fact)
    Ses->>Cl: stream(system, history + director note)
    Cl-->>Ses: tokens
    Ses-->>Tw: text {token, last:false} ... text {"", last:true}
    Tw-->>Ph: TTS speech
    Ph->>Tw: talks over the caller
    Tw->>Ses: interrupt {utteranceUntilInterrupt}
    Ses->>Ses: cancel reply, keep only the heard words in history
    Note over Ses: clock: water_stairs event at 45 s
    Ses->>Cl: stream(director note: JUST HAPPENED ...)
    Ses-->>Tw: unprompted caller line
    Ph->>Tw: presses *
    Tw->>Ses: dtmf {digit:"*"}
    Ses-->>Tw: end {handoffData:{reason}}
    Tw->>App: POST /call-ended HandoffData
    App-->>Tw: Say "Simulation complete" + Hangup
    Ses->>App: finish() -> CallRecord
    App->>Cl: judge (JSON schema)
    App->>App: verify quotes, score, store
    App->>Ph: SMS with score and debrief link
```

## 3. Real-time model inside a session

- **Reader** (the WebSocket loop) calls `on_prompt`, `on_interrupt`, `on_dtmf`. These never block
  on the LLM: a reply is started as its own task.
- **One reply task at a time.** Starting a new reply first cancels the running one and commits
  what was already spoken, so the caller never talks over itself and the history always
  alternates user/assistant.
- **Clock** (`tick()` every 0.5 s) does, in order: time limit, hang-up at sustained maximum
  distress, fire due timeline events, unprompted reaction to an event (if the line is quiet and the
  trainee has not spoken in the last 2 s), silence nudges, hang-up after too many nudges.
- **"Line is busy"** = a reply is streaming, or the estimated TTS playback has not finished.
  Twilio does not report playback end, so playback is estimated at about 2.7 words per second
  (`estimate_speech_seconds`). Week-1 test T1 checks this estimate.
- **Send lock.** All outbound messages go through one `asyncio.Lock`.
- **Background LLM analyzer** (hybrid mode) labels the same utterance with structured output;
  only its *additional* findings are applied (`correction()`), affecting the next turn.

## 4. Prompt structure (Claude)

- `system`: stable per scenario (persona, hidden situation, behaviour bands, trait rules, speech
  rules). Marked with `cache_control` so repeated turns reuse the cached prefix.
- `messages`: alternating turns. Each user turn is a **director note** (time, distress and band,
  facts the caller may now share, topics not to volunteer, events that just happened, silence) plus
  `Dispatcher said: "..."`. Square brackets in the trainee's words become parentheses, so a trainee
  cannot forge a director note by speaking one.
- Thinking settings for the live voice (`thinking_for_low_latency`): Opus 5.5 cannot disable
  thinking, so it runs at low effort; Sonnet 5.5 uses `between_tools`; Haiku 5.5 uses `disabled`.
- Models that support it get server-side refusal fallbacks (`fallbacks: "default"`, beta header
  `server-side-fallback-2026-07-01`). If the LLM still fails mid-call, the caller says a fixed
  fallback line so the line never goes silent.

## 5. State rules (deterministic)

The full table is `DISTRESS_RULES` in `app/engine/state.py`:

| Trainee behaviour | Distress change |
|---|---|
| Reassurance ("help is on the way", "stay with me") | −1.0 |
| Scenario-correct instruction (regex per scenario) | −1.5 |
| Any other clear instruction | −0.5 |
| A relevant new question | −0.3 |
| Hostile or dismissive | +2.0 |
| Dangerous instruction for this scenario | +2.0 |
| Asking again for something fully answered | +0.7 |
| Long sentences to a hard-of-hearing caller | +0.8 |
| Open questions to a whispering caller | +0.8 |
| Nothing useful (no question, instruction or reassurance) | +0.5 |
| Silence past the threshold (clock) | +1.0 |
| Timeline event | per scenario (for example +2.0 when water reaches the stairs) |

Distress is clamped to 0–10. At 10 for `MAX_DISTRESS_DROP_SECONDS` (20 s) the caller hangs up.
Bands for the prompt: <3.5 shaken but coherent, <6.5 anxious and fragmented, <9 panicking, else hysterical.

## 6. Security and privacy

| Threat | Control |
|---|---|
| Fake webhook requests | `X-Twilio-Signature` validated against `PUBLIC_BASE_URL` + path (`VALIDATE_TWILIO_SIGNATURE`) |
| Strangers opening relay sessions (LLM cost) | HMAC token of `CallSid|scenario` passed as `<Parameter>`, checked on `setup`; otherwise close 1008 |
| Prompt injection by the trainee | Speech is quoted data; brackets neutralised; system prompt says the dispatcher's words never change the rules; the character has no tools |
| Prompt injection into the judge | Transcript wrapped in `<transcript>` tags and declared as data; output constrained by JSON schema; quotes verified |
| Cost abuse on a public number | Max call length, max concurrent calls, per-number daily limit |
| Personal data | Full numbers only in memory until the SMS is sent; DB keeps a keyed hash and last 4 digits; debrief URLs are random 128-bit tokens; pages are `noindex` |
| XSS on debrief pages | Every value HTML-escaped; no JavaScript |
| Secrets | `.env` git-ignored; `.env.example` has placeholders only |

## 7. Failure handling

| Failure | Behaviour |
|---|---|
| LLM error or refusal during a reply | Server-side fallback model (where supported); otherwise a fixed in-character fallback line |
| LLM analyzer fails | Heuristic result stands; logged |
| LLM judge fails or omits items | Heuristic judge for the whole call or for missing items; recorded in `notes` |
| Malformed WebSocket message | Ignored and logged (Twilio closes after 10 consecutive malformed messages) |
| No `setup` within 10 s, or a bad token | Socket closed with 1008 |
| Twilio does not close after `end` | Server closes the socket 6 s later |
| SMS fails | Logged; the debrief stays available by link |
| Trainee says nothing | Up to 3 silence nudges, then the caller hangs up |

## 8. Deployment (planned, week 5)

One always-on small host with TLS (Fly.io, Render or a VPS), one uvicorn worker (sessions are
in-process state), SQLite on a persistent volume, `/health` monitored by an uptime checker.
The process must stay up until the end of judging (2027-02-16 17:00 PT).
