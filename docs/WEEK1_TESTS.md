# Week-1 feasibility tests (T1–T7)

Run these before building more features. Record results in the table at the bottom and in
docs/DEVLOG.md. Prerequisites: upgraded Twilio account, AI addendum accepted, a phone number,
a tunnel (`cloudflared tunnel --url http://localhost:8000`), `.env` filled in.

## T1 Voice latency end to end
- **Question:** How long between the trainee finishing a sentence and the caller starting to speak?
- **How:** Make a call, say 20 short questions. Server logs record `turn_latencies_ms` (prompt received
  to first token sent) in each call record. Separately, record the call audio on the phone (or use
  Twilio call recording in the Console) and measure the gap by ear or waveform for 10 turns.
- **Pass:** median gap under 1.5 s, p90 under 2.5 s.
- **If it fails:** faster model (T2), shorter system prompt, `speechModel=flux` or `turnMinSilence`
  tuning, filler syllables in the character's first token.

## T2 LLM time to first token
- **How:** `python -m scripts.bench_ttft --runs 10` (default: Opus 5.5, Sonnet 5.5, Haiku 5.5 at low
  effort). Optionally test Opus 5.5 fast mode separately (needs a code flag; not built yet).
- **Output:** table plus `data/bench/ttft-*.json`. Also read the example replies for quality.
- **Decision:** the developer chooses `CHARACTER_MODEL` from these numbers.

## T3 Unprompted speech
- **Question:** Can the server send `text` tokens without a preceding `prompt`?
- **How:** Call the flood scenario and stay silent after the opening line. After about 10 s the caller
  should say a nudge ("hello, are you there?"); at 45 s the water event should be voiced.
- **Pass:** both are heard on the phone.

## T4 Emotion and whisper voices
- **How:** Set `AUDIO_TAGS_ENABLED=true` and an ElevenLabs v3/v4 voice (`TTS_VOICE=<voice_id>-v4` or
  per scenario). Call the whisper scenario and the flood scenario.
- **Pass:** three listeners can tell the whispering and panicking voices apart, and no tag is read aloud.
- **If it fails:** keep tags off; choose distinct voices per scenario and rely on wording.

## T5 Ambient audio
- **Question:** Does a `play` message (looped rain or water sound) mix under TTS or cut it off?
- **How:** Not built yet: add a test-only `play` at session start with a CC0 sound URL, then speak.
- **Outcome:** document the behaviour; fallback is ambient sound only in pauses, or none.

## T6 Barge-in accuracy
- **How:** 10 times, interrupt the caller mid-sentence. Compare `utteranceUntilInterrupt` (logged in
  the transcript as an interrupted caller line) with what you actually heard.
- **Pass:** 9 of 10 match within a word or two.

## T7 Cost
- **How:** After 10 test calls, read Twilio usage (Console > Monitor > Usage) and the Anthropic Console
  usage. Compute cost per 2-minute call. Multiply by expected judge calls plus hosting from
  2027-01-25 to 2027-02-16 (the promo code expires on Jan 25).
- **Pass:** total fits the budget; set Twilio usage triggers and keep the limits in `.env`.

## Results

| Test | Date | Result | Notes |
|---|---|---|---|
| T1 | | | |
| T2 | | | |
| T3 | | | |
| T4 | | | |
| T5 | | | |
| T6 | | | |
| T7 | | | |
