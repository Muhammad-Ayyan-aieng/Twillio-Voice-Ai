# Dispatch Drill

**A voice-first training simulator for emergency dispatchers.** Trainees call a real phone
number and take a call from an AI caller in crisis: a parent trapped by flood water, an injured
older man after an earthquake, a woman who can only whisper because an intruder is in her house.
The caller reacts in real time to how well the trainee handles the call: they calm down, panic,
talk over the trainee or hang up. After the call, the trainee gets a scored debrief by SMS, with a
link to a page showing the checklist, evidence quotes, the distress curve and the transcript.

Built for the Twilio Voice AI Hackathon, **Track 2: The Voice-First NPC**, on
**Twilio ConversationRelay** with **Claude** (Anthropic) as the AI backend.

> Training simulation only. It is not an emergency line and must never be presented as one.

---

## Why this exists

Dispatchers learn call-taking through classroom role-play with instructors or colleagues, which
is limited by staff time and rarely reproduces real panic. Dispatch Drill lets a trainee practise
any time, from any phone, against callers who behave consistently, escalate realistically and are
graded against the same checklist every time.

## What happens on a call

1. The trainee dials the number and hears a disclaimer and a menu (press 1, 2 or 3).
2. Twilio connects the call to ConversationRelay, which opens a WebSocket to our server.
3. The caller speaks first. Every trainee utterance is transcribed by Twilio and sent to us.
4. Our engine analyses the utterance (did they ask for the location? reassure? give a safe
   instruction? shout?), updates the caller's hidden state and asks Claude for the caller's next
   line, streamed back token by token so speech starts quickly.
5. The situation changes on its own: water rises, an aftershock hits, footsteps on the stairs.
   The caller speaks unprompted when that happens, or when the trainee goes silent.
6. The trainee can interrupt the caller at any time (barge-in). The caller "remembers" only the
   words that were actually spoken before the interruption.
7. When the call ends, an evaluator grades the call against a checklist, verifies every evidence
   quote against the transcript, and sends the debrief by SMS.

## Key design ideas

| Idea | Why it matters |
|---|---|
| **Code owns the drama, the LLM owns the words.** Distress (0–10), which facts the caller may reveal, and the timeline are deterministic code. Claude only turns that state into speech. | Repeatable, testable behaviour; every reaction can be explained in the debrief. |
| **Facts are unlocked by good questions.** The caller never volunteers the address; asking about the location unlocks a vague answer, asking again unlocks the precise one. | Rewards real call-taking technique, like a real panicked caller. |
| **Speech never waits for analysis.** A regex analyzer runs in microseconds before each reply; an optional LLM analyzer runs in the background and corrects the state for the next turn. | Low latency without losing understanding. |
| **Two-way interruptions.** Trainee barge-in is handled through ConversationRelay `interrupt` events; the caller interrupts the silence on their own through a clock. | Natural turn-taking, the core of the judging criteria. |
| **Evidence-checked grading.** The LLM judge must quote the trainee; a "pass" whose quote is not in the transcript is downgraded. A heuristic judge takes over if the LLM fails. | Model output is never trusted blindly. |
| **Privacy by design.** Full phone numbers are never stored (keyed hash + last 4 digits); debrief pages use unguessable links. | A public number collects real people's numbers. |

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/DECISIONS.md](docs/DECISIONS.md).

---

## Quick start (local, no phone needed)

Requirements: Anaconda or Miniconda. The project uses its own conda environment.

```bash
conda env create -f environment.yml
conda activate dispatch-drill
cp .env.example .env        # then edit .env

# Run the tests (offline, free)
python -m pytest -q

# Practise in the terminal with a free scripted caller
python -m scripts.sim_cli --scenario flood_parent --offline

# Practise in the terminal with real Claude (billed)
ant auth login              # or set ANTHROPIC_API_KEY in .env
python -m scripts.sim_cli --scenario whisper_intruder

# Or with a free local model (no key): install Ollama, then
ollama pull qwen2.5:1.5b    # and set LLM_BACKEND=ollama in .env
python -m scripts.check_llm --backend ollama     # one test reply, prints latency
python -m scripts.sim_cli --scenario flood_parent
```

## Running the phone line

1. **Twilio account.** ConversationRelay is not available on trial accounts: upgrade the account
   (the hackathon offers a $25 promo code, see the Devpost rules) and accept the Predictive and
   Generative AI/ML Features Addendum in the Console. Buy a phone number with voice (and SMS).
2. **Public HTTPS URL.** Twilio must reach your server. In development use a tunnel, for example
   `cloudflared tunnel --url http://localhost:8000` or `ngrok http 8000`. Put the HTTPS URL in
   `PUBLIC_BASE_URL` in `.env`.
3. **Configure `.env`.** Set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`,
   `APP_SECRET` (a long random string) and `SMS_ENABLED=true` if you want SMS debriefs.
4. **Start the server.**
   ```bash
   uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000
   ```
5. **Point the number at the server.** In the Twilio Console, under the phone number's voice
   configuration, set "A call comes in" to **Webhook**, `POST`, `https://<your-url>/voice`.
6. **Call the number.** At the end of the call you hear a 6-digit debrief code. Enter it on the
   website with the last 4 digits of your phone to see the scored debrief (SMS is off by default:
   texting US phones needs A2P 10DLC registration, see docs/DECISIONS.md D-017).

Test the WebSocket protocol without a phone (and without API cost):

```bash
LLM_BACKEND=offline uvicorn app.main:create_app --factory --port 8000
python -m scripts.fake_twilio_client --scenario quake_elder
```

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/voice` | Twilio voice webhook: disclaimer and scenario menu (signature-checked) |
| POST | `/voice/select` | Menu choice; returns `<Connect><ConversationRelay>` TwiML |
| WS | `/relay` | ConversationRelay WebSocket (per-call HMAC token required) |
| POST | `/call-ended` | `<Connect action>` callback: closing message with the spoken debrief code, then hang-up |
| GET | `/debrief` | Debrief lookup form (code heard at the end of the call + last 4 digits of the phone) |
| POST | `/debrief` | Debrief lookup: redirects to the debrief page (failed attempts are rate-limited) |
| GET | `/debrief/{token}` | Debrief page (HTML) |
| GET | `/api/debrief/{token}` | Debrief data (JSON) |
| GET | `/health` | Health check for uptime monitoring |
| GET | `/` | Landing page with the phone number and scenarios |

## Configuration

All settings are environment variables; see [.env.example](.env.example) for the full,
commented list. The most important ones:

| Variable | Default | Meaning |
|---|---|---|
| `LLM_BACKEND` | `anthropic` | `ollama` = free local model (qwen2.5:1.5b; analyzer and judge switch to rule-based); `gemini` = Google Gemini; `offline` = scripted caller (tests, protocol checks) |
| `EVALUATOR_MODE` | `llm` | `heuristic` = rule-based judge only, no LLM call after the call |
| `CHARACTER_MODEL` / `CHARACTER_EFFORT` | `claude-opus-5-5` / `low` | Model for the live caller voice; choose after the TTFT benchmark |
| `ANALYZER_MODE` | `hybrid` | `heuristic` = regex only; `hybrid` = plus background LLM corrections |
| `EVALUATOR_MODEL` | `claude-opus-5-5` | Model for the after-call judge |
| `AUDIO_TAGS_ENABLED` | `false` | Let the caller use ElevenLabs v3/v4 tags like `[whispering]` (enable after test T4) |
| `MAX_CALL_SECONDS` | `240` | Hard limit per call (cost control) |
| `MAX_CONCURRENT_CALLS` | `5` | Extra callers hear "all lines busy" |
| `MAX_CALLS_PER_NUMBER_PER_DAY` | `20` | Abuse control on a public number |

## Project layout

```
app/
  main.py            FastAPI app: webhooks, WebSocket, pages, after-call pipeline
  config.py          Settings (environment variables)
  twiml.py           TwiML builders (menu, ConversationRelay, closing message)
  security.py        Twilio signature check, per-call token, number hashing
  storage.py         SQLite (calls, debriefs), privacy-preserving
  notify.py          SMS debrief
  web.py             Landing and debrief pages (HTML + inline SVG, no JS)
  records.py         Call record passed from the session to evaluation and storage
  relay/
    protocol.py      ConversationRelay message helpers
    session.py       One live call: replies, interruptions, clock, events, ending
  engine/
    scenario.py      Scenario schema and loader
    state.py         Hidden caller state and the distress rules table
    analyzer.py      Heuristic and LLM turn analysis
    character.py     Character prompts, director notes, audio-tag filter
    llm.py           LLM interface; Anthropic and offline implementations
  evaluation/
    checklist.py     Generic call-taking checklist (draft)
    evaluator.py     Metrics, LLM judge with evidence checks, heuristic judge
scenarios/           One JSON file per drill (see docs/SCENARIO_AUTHORING.md)
scripts/             sim_cli (text drill), fake_twilio_client, bench_ttft (week-1 test T2)
tests/               Offline test suite (fake LLM, fake clock)
docs/                Plan, architecture, decisions, testing, week-1 tests, dev log
```

## Documentation

- [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md): hackathon brief, rules, roadmap, risks
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, data flow, timing, security
- [docs/DECISIONS.md](docs/DECISIONS.md): every design decision with reasons and alternatives
- [docs/SCENARIO_AUTHORING.md](docs/SCENARIO_AUTHORING.md): how to write a new drill
- [docs/TESTING.md](docs/TESTING.md): what is tested, how, and what is not yet tested
- [docs/WEEK1_TESTS.md](docs/WEEK1_TESTS.md): feasibility tests T1–T7 with procedures
- [docs/DEVLOG.md](docs/DEVLOG.md): dated log of what was built and why

## Status and limitations (honest)

- **Not yet tested on a real phone call.** Everything up to the WebSocket is tested offline and
  with a local fake Twilio client; the live call depends on week-1 tests T1–T7.
- Latency, voice quality, whisper and emotion tags are unmeasured until T1, T2 and T4.
- The checklist is a draft from general call-handling practice and has **not** been validated
  against a published standard (for example APCO/NENA). Scores are heuristic training feedback.
- English only for now. Urdu and Arabic are not confirmed as supported by ConversationRelay.

## License

MIT, see [LICENSE](LICENSE). Third-party services and libraries are listed in [NOTICE](NOTICE).
