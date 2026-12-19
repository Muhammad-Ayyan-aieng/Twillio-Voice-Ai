# Dispatcher Training Simulator: Project Plan (draft v0.1, 2026-12-06)

Status: idea locked (option 3). Official Rules read 2026-12-06 (pasted by hand).
**Update 2026-12-06:** v0.1.0 skeleton built and tested offline (57 tests pass; see docs/TESTING.md and docs/DEVLOG.md). Next: week-1 tests T1–T7 (docs/WEEK1_TESTS.md).

## 1. Challenge brief (from the official overview page)

| Item | Fact |
|---|---|
| Event | Twilio Voice AI Hackathon (Devpost) |
| Deadline | 2027-01-25 17:00 PT = **2027-01-26 01:00 UTC** (about 7 weeks from today) |
| Winners announced | 2027-02-19 |
| Tracks | T1 Voice AI Agent (1st $7,500, 2nd $3,000); T2 Voice-First NPC (1st $7,500, 2nd $3,000); 6 honorable mentions of $1,500 |
| Required stack | Conversation Relay or Agent Connect (recommended), Media Streams or Elastic SIP |
| Deliverables | working agent; text description; **public repo with OSS licence shown at the top**; YouTube video **under 3 min** with a live call in the first 10–15 s; a phone number judges can dial; optional architecture write-up |
| Judging | Stage 1 pass/fail (fits the theme, uses the required APIs). Stage 2: five **equally weighted** criteria. **Tie-break order: Technological Implementation, then Design, Impact, Innovation, Presentation** |
| Judging period | 2027-02-04 to 2027-02-16 17:00 PT. The project must stay **free and working until judging ends** |

### What the Official Rules settle
- **Eligibility:** individuals at the age of majority, teams, organisations. Excluded: Brazil, Quebec, Russia, Crimea, Cuba, Iran, North Korea and other comprehensively OFAC-sanctioned places. Pakistan and Turkey are **not** on that list. (He is over 18. He could enter as an individual or as Aether Nova. Individual is simplest for prize payment.)
- **One track per project, and each project wins at most one prize.** Honorable mentions are open to all tracks. A second, substantially different submission is allowed.
- **Twilio trial accounts do NOT include Conversation Relay** → we must upgrade the account (payment method needed). There is **one $25 promo code** per entrant. Request it from the hackathon form; **it expires 2027-01-25 17:00 PT**; requests close Jan 22, first come first served, and nothing is processed **Dec 23–Jan 4**. → Request it this week.
- **Cost gap:** the promo code expires Jan 25, but the number must work until Feb 16. **About 3 weeks of hosting, number and per-call costs are paid by us** (estimate in T7).
- **Judges may skip calling** and judge only from the video and description. Judging may also use **automated AI analysis**. → The video and description must stand alone and map clearly onto each criterion.
- **Video:** under 3 min, public on YouTube, shows the project working, **no third-party trademarks or copyrighted music or sounds** without permission. → Ambient audio must be CC0 or self-made, with sources logged in NOTICE.
- **Repo:** public, all source and assets, run instructions, licence file detected in the About section. → MIT or Apache-2.0.
- **New work:** started 2026-12-06 in a fresh repo, so the git history proves the dates.
- **English** for all materials. **IP:** stays ours; Twilio gets a broad promotional licence to the video and description. Assistance by third parties (including AI tools) is allowed as long as the work is ours.
- **Resources tab** (starter kits) still unread: paste it later if useful. It isn't blocking.

## 2. Track decision
**Recommendation: Track 2 (Voice-First NPC).** A project enters one track and can win only one prize. The rules define T2 as "a distinct persona that reacts to the caller's speech", which is exactly our core mechanic, and T2 is likely less crowded than T1. The training purpose and the scored debrief bring T1-level impact, and that becomes our edge inside T2. Honorable mentions remain a fallback across all tracks.

Because ties go to **Technological Implementation**, real-time handling (barge-in, latency, unprompted escalation, reconnects) gets top engineering priority.

## 3. Product in one paragraph
A trainee dispatcher calls one number and picks a scenario. An AI caller in crisis comes on the line. The character has hidden state (distress, injuries, facts it knows, a situation timeline). It reacts to how the trainee speaks: it calms down when the trainee is clear and steady, and it panics, talks over them or goes silent when they aren't. The situation also changes on its own ("the water is at the window"). When the call ends, an evaluator scores the transcript against a call-taking checklist, citing quotes as evidence, and sends a debrief by SMS with a link to a debrief page.

**The core journey that must work live:** dial, choose a scenario, have a 60–120 s realistic call with at least one interruption and one escalation, hang up, get the SMS debrief within about 30 s.

## 4. Architecture (MVP)
```
Phone ──PSTN──> Twilio number ──webhook──> FastAPI /voice  (returns TwiML)
                                              <Connect action=/call-ended>
                                                <ConversationRelay url=wss://.../relay
                                                   ttsProvider=ElevenLabs voice=<per scenario>
                                                   transcriptionProvider=Deepgram interruptible=any>
                                                  <Parameter name="scenario" .../>
Twilio ConversationRelay <──WebSocket──> FastAPI /relay
   setup / prompt / interrupt / dtmf  ──>  Session
                                          ├─ ScenarioState (distress 0–10, facts revealed, timeline clock)
                                          ├─ TurnAnalyzer (async, structured output: did trainee ask location?
                                          │    reassure? give instruction? -> state delta)
                                          ├─ CharacterLLM (streaming text tokens, with ElevenLabs v4 audio
                                          │    tags such as [whispering] or [crying], driven by state)
                                          └─ EventClock (pushes unprompted escalation lines on a timer)
   <── text tokens (last=false…true), play (ambient audio), end
/call-ended ──> Evaluator (deterministic checks + LLM judge with quoted evidence)
            ──> SQLite (calls, transcripts, scores) ──> Twilio SMS debrief + /debrief/{id} page
```

Key design choices:
- **The state machine owns the drama, not the LLM.** Distress level and the timeline are code. The LLM only turns state into dialogue. This makes behaviour repeatable, testable and explainable to judges, which is our technical-depth story.
- **Speech never waits on analysis.** The TurnAnalyzer runs in parallel, and its state delta affects the *next* turn, which keeps latency low.
- **Interruptions in both directions:** the trainee can barge in (ConversationRelay `interrupt` with `utteranceUntilInterrupt`, which we log so the character "heard" only what was actually said). The character can talk unprompted through EventClock pushes. That this works is inferred from the docs, not stated, so it is week-1 test T3.
- **Scenario selection** by DTMF menu at the start, so judges need one number.
- **LLM:** Claude via the Anthropic Python SDK. The default is `claude-opus-5-5` at low effort with streaming. Time to first token is critical on a phone call, so week 1 measures TTFT for Opus 5.5 (also fast mode), Sonnet 5.5 and Haiku 5.5 on the character prompt. Which model to use is your call after seeing the numbers. Evaluator: `claude-opus-5-5` (not latency-bound).
- **Stack:** Python 3.12, FastAPI, uvicorn, websockets, SQLite, pinned deps, deployed on one small always-on host (Fly.io, Render or a VPS) with TLS for `wss://`.

## 5. Scenarios (MVP 3, all English first)
1. **Flood: panicking parent.** Location vague ("near the big mosque"). Escalates as the water rises. Calms down if the trainee gives clear instructions (go to the roof, don't enter the water).
2. **Earthquake: injured older survivor, trapped.** Confused and slow, hard of hearing, voice fading. The trainee must keep them talking and get the address and their injuries.
3. **Whisper caller: intruder or hiding.** Only whispers, can't answer open questions, can answer yes or no or tap keys (DTMF). This exercises our DTMF and audio-tag handling, and it's the memorable demo moment.

Stretch: Turkish versions (tr-TR has default voices). Urdu and Arabic are **not confirmed** as supported by ConversationRelay, so they are only a stretch goal after testing.

## 6. Debrief scoring (must-have: it is what makes this training, not entertainment)
- Checklist items (draft, to be grounded in published call-taking guidance such as APCO/NENA standards. **Not yet verified; cite real sources before claiming alignment**): location confirmed first, callback number, nature of the emergency, number of people and injuries, scene safety, clear pre-arrival instructions, staying calm and in control, time to location.
- Deterministic metrics: time to first location question, interruptions by the trainee, peak and final distress, call length.
- An LLM judge produces per-item pass, partial or fail **with a transcript quote as evidence**. Scores are heuristic, not calibrated. Say so in the UI.
- Output: SMS summary (score, top strength, top fix) plus a debrief page with a timeline graph of distress.

## 7. Scope split
**Must-have:** phone, ConversationRelay, character with state, barge-in, one escalation event, three scenarios, evaluator, SMS debrief, a reliable judge number.
**Differentiating:** distress timeline on the debrief page, whisper/DTMF caller, ambient audio (water, sirens), "try again: harder" difficulty levels.
**Optional:** Turkish, trainer dashboard with cohort stats, outbound "surprise drill" calls.

## 8. Roadmap (7 weeks, ending 2027-01-25)
| Week | Dates | Goal |
|---|---|---|
| 1 | Dec 7–13 | **Register on Devpost and request the $25 promo code (before the Dec 23 freeze)**; upgrade the Twilio account, accept the AI addendum, buy a number; **feasibility tests T1–T7**; hello-world call end to end |
| 2 | Dec 14–20 | Session plus state machine; scenario 1 end to end; transcript logging |
| 3 | Dec 21–27 | Evaluator, SMS debrief, debrief page; scenario 2 |
| 4 | Dec 28–Jan 3 | Scenario 3 (whisper/DTMF); EventClock; ambient audio |
| 5 | Jan 4–10 | Reliability: reconnects, timeouts, fallbacks, load test with 5 parallel calls; latency tuning |
| 6 | Jan 11–17 | Call testers (playtests), fix design issues; README, licence, architecture write-up |
| 7 | Jan 18–25 | Video script and recording, backup recording, description; **submit by Jan 24** (one day buffer) |
| after | Jan 25–Feb 16 | Keep the number and server live (self-funded); uptime monitor; no breaking changes to the submitted version |

## 9. Week-1 feasibility tests (riskiest assumptions first)
| # | Question | Pass criterion |
|---|---|---|
| T1 | Voice latency end to end (trainee stops talking until character starts) | median under 1.5 s, p90 under 2.5 s over 20 turns |
| T2 | LLM time to first token: Opus 5.5 (low effort, and fast mode) vs Sonnet 5.5 vs Haiku 5.5 on the character prompt | numbers recorded; you pick the model |
| T3 | Can the server speak **unprompted** (text with no prior prompt) mid-call? | the escalation line plays while the trainee is silent |
| T4 | ElevenLabs v4 audio tags (`[whispering]`, `[crying]`, `[panicked]`) audibly work over the phone | 3 testers can tell the whisper and panic voices apart |
| T5 | `play` of ambient audio: does it mix under TTS, or get cut off? | documented behaviour; fallback is ambient audio only in pauses |
| T6 | Barge-in: `utteranceUntilInterrupt` is accurate enough to truncate the LLM history | correct in 9 of 10 trials |
| T7 | Cost per 2-minute call (Twilio voice, ConversationRelay, LLM, SMS) and cost to keep the number and host live until **Feb 16** after the promo code expires | budget fits; per-call spend cap and rate limit in place |

## 10. Risks
- **Judges never call** (allowed by the rules) → the video carries the score: live call in the first 15 s, debrief shown, a criterion-by-criterion description.
- **Abuse or cost blow-up on a public number** → maximum call length (about 4 min), per-number rate limit, Twilio usage alerts, a daily LLM spend cap.
- **Promo code not granted** (first come, first served) → budget about $30–60 of our own money; confirm after T7. *Status 2026-12-19: granted, $25 on the account.*
- **Trust Hub profile (KYC) not approved in time** → no number can be bought, so no phone line and no T1–T7. Submitted 2026-12-19; follow up with Twilio support if there is no answer within a few days. Meanwhile, work that needs no number (caller quality, protocol tests with the fake Twilio client).
- **No SMS** (A2P 10DLC registration not worth it for the hackathon) → debrief code spoken at the end of the call, lookup on the website (D-017).
- **Copyrighted audio in the video or app** → only CC0 or self-recorded sounds, listed in NOTICE.
- **Judges call while the server is down** → always-on host, health check, uptime monitor, a fallback TwiML message when `/relay` fails.
- **Latency makes the panic feel fake** → streaming tokens, short sentences, filler lines are okay in character ("oh god, oh god…").
- **Safety and ethics:** clearly labelled as training. Never presented as a real emergency line. Callers are told at the start that it's a simulation. No real 911/112 numbers, no real people.
- **The evaluator could be wrong** → evidence quotes, deterministic checks, and a disclaimer that the score is heuristic.
- **Secrets in the public repo** → `.env` git-ignored, secret scan before going public.
- **Language support** → English first. Other languages only after testing.
