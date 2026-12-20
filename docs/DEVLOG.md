# Development log

Newest first. Each entry: what was done, what was verified, what is open.

## 2026-12-06: Day 1, intake to working skeleton

**Intake**
- Read the hackathon overview and the Official Rules (pasted by hand; Devpost blocks automated reads).
  Key facts recorded in docs/PROJECT_PLAN.md: deadline 2027-01-25 17:00 PT, judging until
  2027-02-16, equal-weight criteria with Technological Implementation as tie-break, one track per
  project, ConversationRelay unavailable on trial accounts, one $25 promo code that expires on Jan 25.
- Read the ConversationRelay docs (TwiML attributes, WebSocket messages, voices, interruptions).
- Chose the idea (D-001), Track 2 (D-002), the stack (D-003, D-004).

**Built (v0.1.0)**
- Conda env `dispatch-drill` (Python 3.12) with pinned dependencies (`environment.yml`, `pyproject.toml`).
- Simulation engine: scenario schema and loader, deterministic state and distress rules,
  heuristic plus background LLM analyzer, character prompts with director notes, audio-tag filter.
- LLM client on the Anthropic SDK 2.17: streaming, structured outputs, prompt caching,
  server-side refusal fallbacks, per-model low-latency thinking settings; offline fake backend.
- CallSession: streamed replies, barge-in handling, unprompted speech from a clock (timeline events,
  silence nudges), hang-ups, time limit, ending by phrase or `*`.
- FastAPI app: signed webhooks, menu, ConversationRelay TwiML, HMAC-authenticated relay socket,
  concurrency and daily limits, after-call evaluation, SQLite storage without full numbers, SMS,
  landing and debrief pages (inline SVG distress chart).
- Evaluator: metrics, LLM judge with verified evidence quotes, heuristic fallback.
- Three original scenarios: flood (parent and children), earthquake (hard-of-hearing older man),
  intruder (whisper-only caller).
- Scripts: text-mode drill, fake Twilio client, TTFT benchmark.
- Docs: README, architecture, decisions, scenario authoring, testing, week-1 tests, this log; LICENSE (MIT), NOTICE.

**Verified**
- 57 automated tests pass (three consecutive runs).
- Offline text drill and a real-server WebSocket smoke test pass (details in docs/TESTING.md).

**Bugs found and fixed today**
- `apply_turn` compared a topic name against the list of Fact objects (always true); fixed before the first run.
- An invalid scenario regex raised `re.error` instead of a validation error; now a clear `ValueError`.
- Background debrief task could be cancelled when the test client's event loop closed; tests now keep the client open.
- Topic false positive: "take the kids to the roof" counted as asking about people; topics now count only in questions.
- "What number are you calling from?" was not detected as a callback question; patterns widened.
- NOTICE listed the `anthropic` library as MIT; package metadata says Apache-2.0; corrected.

**Open**
- Week-1 tests T1–T7 (need the upgraded Twilio account, a number and a tunnel).
- Choose the character model after T2.
- Review the checklist against a published call-processing standard (D-009).
- ~~Not yet committed to git~~: committed as v0.1.0 (50 small commits) and pushed on 2026-12-06.

## 2026-12-07: Day 2, other LLM backends

**Done**
- Anthropic key is now read from `.env` and passed to the SDK explicitly (the SDK only reads the process environment).
- Added backends: Gemini (`google-genai`), Ollama (native `/api/chat` over httpx) and a scripted offline LLM, chosen by `LLM_BACKEND` through `app/engine/factory.py`.
- New scripts: `check_llm.py` (one streamed and one JSON reply), `bench_threads.py` (Ollama thread benchmark); `bench_ttft.py` and `sim_cli.py` take any backend.
- `EVALUATOR_MODE` setting (`llm` or `heuristic`).
- Tests: 65 passing (new: backend selection, Ollama streaming and JSON parsing with a mocked server, API key handling).

**Problems and fixes**
- Gemini: 403, free tier not available for the project without billing. Left in the code, not used.
- `qwen3:4b`: reasoning leaked into speech; switched to `qwen2.5:3b`.
- `localhost` added ~2 s per request on Windows; now `127.0.0.1`.
- Hybrid analyzer on Ollama queued in front of the caller (first token up to 15.7 s); forced heuristic.
- 3B judge timed out at 60 s, then took 81 s with poor evidence; forced the rule-based judge for Ollama.
- A Gemini key was pasted into `.env.example` (tracked); moved to `.env` before any commit.

**Measured** (details in D-015 and TESTING.md): first token 0.24–2.3 s per live turn; ~15 tok/s regardless of thread count (4–14).

**Open**
- Quality of the 3B caller: repetition and volunteering hidden facts. Try a shorter director note and stronger rules, or a larger model if latency allows.
- Twilio upgrade (promo code pending), then week-1 tests T1–T7.

## 2026-12-08: Day 3, caller evaluation

**Done**
- Caller test set (`evals/caller_eval.json`, 9 scripts) and runner (`scripts/eval_caller.py`): leaks of hidden facts, repeats, length, format, latency. Method and results in docs/EVALUATION.md.
- Baseline: 12–16% of replies leaked hidden facts. Cause: hidden details in each scenario's `situation` text. Moved them to `facts` only (prompt v2) and added a test that guards it. Leaks now 0 on both models.
- qwen2.5:1.5b looped up to ~500 words in rare replies: replies capped at 120 tokens for Ollama.
- Local default switched to qwen2.5:1.5b (D-016): same leaks, fewer repeats, about twice as fast, Apache-2.0.
- Tests: 71 passing.

**Open**
- Repeats (15%) are the next target; grow the test set (more scripts, invented-detail check) before any fine-tuning.
- Twilio credit: Devpost identity verification (Didit) pending on his side.

## 2026-12-19: Day 4, Twilio account and debrief without SMS

**Done**
- Twilio account upgraded: type Full, status active, the $25 hackathon promo credit is on the account (checked through the API).
- Real Account SID and Auth Token in `.env` (git-ignored). First attempt used an API Key Secret by mistake (401); the Auth Token is under Settings > API keys & tokens in the new Console layout.
- Number purchase through the API refused: HTTP 401, code 20003, "Primary compliance profile is not approved". Twilio requires an approved Trust Hub Primary Customer Profile (KYC) before any number can be bought. Profile submitted; waiting for approval. Nothing bought, nothing charged.
- SMS stays off: texting US phones from a local number needs A2P 10DLC registration (fees, days to weeks of review).
- Without SMS the debrief link was only in the server log. Fixed with a 6-digit debrief code per call, read out twice at the end of the call; the website maps code + last four digits of the caller's number to the debrief (D-017). Failed lookups are rate-limited. Commits v0.2.19 to v0.2.26, pushed.
- Tests: 82 passing (11 new in `test_debrief_lookup.py`).

**Open**
- Trust Hub approval, then buy a US local number (voice + SMS), set the voice webhook, first real call, then T1 to T7.
- Not yet heard on a real call: whether the spoken code is clear enough to write down.
- Repeats in caller replies (15%).

## 2026-12-20: Day 4 (continued), caller repeats

**Done**
- The caller evaluation has two new checks, `loop` (one reply repeating itself) and `echo` (opening with the dispatcher's filler), plus a loop-cut count and a `--tag` label for runs.
- Noise measured: on identical settings repeats move 10–21% per run, echoes 3–21%. Changes are now judged on 4 runs each.
- Prompt v3 (rules against repeating): inside the noise, one new leak. Reverted.
- Repeat penalty 1.2: replies grew to 45 words, 52% too long, 3.4% leaks. Rejected; `OLLAMA_REPEAT_PENALTY` stays at 0 (Ollama default).
- Loop guard (D-018): a live reply stops when a 3-word phrase would be said a third time. Loops heard 1.7% → 0, too long ~3% → 0.4%, no change in leaks or latency. Kept.
- Tests: 87 passing.

**Open**
- Echoes (~11%) and plea repeats on filler turns. Prompt tweaks are not worth more runs; next options are fine-tuning (after growing the test set), the 3B model if latency allows, or an opening-echo filter.
- Trust Hub approval, then the number and T1 to T7.

## 2026-12-20: Day 4 (continued), bigger test set, hosting options

**Done**
- Caller test set grown from 9 to 18 scripts: per scenario a second good (other order and wording), probe (empathic fillers) and poor (help before location, jargon, repeated question, unsafe advice) script.
- New check `invented`: names and numbers that appear nowhere in the scenario or the dispatcher's words. On old replies it found wrong house numbers and a made-up son; two false-positive sources fixed (persona age, possessives).
- New baseline on the 18-script set (476 replies): leaks 0.4%, repeats 20.2%, echoes 8.2%, invented 1.5%, first token 0.56 s median. New failure found: asked for a cross street, postcode or phone number the scenario does not define, the caller invents one.
- Hosting without a card, checked against current sources: Oracle Free Tier needs a credit/debit card; Hugging Face free CPU Spaces sleep after 48 h and were reportedly restricted in 2026; DigitalOcean's student credit ended; Groq's free tier was cut. Recommended: Azure for Students ($100, no card, university email) with a small Linux VM; laptop as backup. Waiting for him to sign up.
- Tests: 88 passing.

**Open**
- Next caller change: "I don't know" for undefined details, measured by the invented rate.
- Decide the "walk to the door" case (topic pattern or accepted answer).
- Trust Hub approval; Azure sign-up.
