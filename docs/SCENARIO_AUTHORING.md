# Writing a scenario

A scenario is one JSON file in `scenarios/`. It is validated at startup by `app/engine/scenario.py`;
an invalid file stops the server with a clear error. Restart the server after editing.
Try a new scenario in the terminal first: `python -m scripts.sim_cli --scenario <id>`.

## Fields

| Field | Type | Meaning |
|---|---|---|
| `id` | lowercase `a-z0-9_` | Unique id, used in URLs and logs |
| `dtmf_digit` | `"1"`–`"9"` | Menu key; must be unique |
| `title` | text | Spoken in the menu ("Press 1 for ...") and shown on pages |
| `summary` | text | One sentence for the landing page and the judge |
| `persona` | object | `name`, `age`, `description`, `speech_style`, optional `voice` (ConversationRelay voice id; `null` = default) |
| `situation` | text | What the caller knows from the first second, written in the second person ("You are ..."). Only what the opening line already shows. **Every detail the trainee must ask for (address, injuries, hazards, who is there, phone) goes in `facts`, never here**: the model sees the situation on every turn and small models leak it (17% of replies in the first evaluation, docs/EVALUATION.md). A test checks this against `evals/caller_eval.json`. |
| `opening_line` | text | First words, spoken by Twilio as `welcomeGreeting` |
| `drop_line` | text | Last words if the caller hangs up (maximum distress or long silence) |
| `initial_distress` | 0–10 | Starting distress |
| `traits` | list | Optional: `whisper_only`, `hard_of_hearing` (each adds behaviour rules and scoring signals) |
| `facts` | list | `{topic, text}`. Topics: `location`, `callback`, `nature`, `people`, `injuries`, `hazards`. At least one `location` fact |
| `timeline` | list | `{id, at_seconds, distress_delta, cue}`: things that happen on their own |
| `good_instruction_patterns` | regex list | Instructions that are right in this scenario (calm the caller, count as correct) |
| `bad_instruction_patterns` | regex list | Dangerous instructions (escalate the caller, fail the safety item) |
| `checklist` | list | Scenario-specific grading items: `{id, label, description, weight, heuristic_signal}` |

## How facts work

Facts with the same topic are revealed **in list order, one more each time the trainee asks about
that topic**. Put the vague version first and the precise one later:

```json
{"topic": "location", "text": "You live on Canal Road, near the old water tower."},
{"topic": "location", "text": "The house is number 14 Canal Road, with a blue metal gate."}
```

Asking again after every fact of a topic is revealed counts as a repeated question (+0.7 distress).

## Timeline cues

`cue` is told to the character as "JUST HAPPENED: ...". Write it as a fact, not a line of dialogue;
the character decides how to say it. If nobody is talking, the caller reacts unprompted.

## Instruction patterns

Patterns are Python regular expressions, matched case-insensitively against the trainee's whole
utterance. Remember JSON escaping: `\b` is written `\\b`. Keep them broad but specific to the
scenario. Test them in `tests/test_state_and_analyzer.py`.

## Heuristic signals for checklist items

Used when the AI judge is unavailable (see `HEURISTIC_SIGNALS` in `app/evaluation/evaluator.py`):

| Signal | Pass when |
|---|---|
| `good_instruction` | at least one scenario-correct instruction |
| `no_bad_instruction` | no dangerous instruction |
| `closed_questions` | fewer than 2 open questions (fail at 4+) |
| `short_sentences` | fewer than 2 overly long sentences (fail at 4+) |
| `asked:location`, `asked:callback`, `asked:nature`, `asked:hazards`, `asked:people_or_injuries` | the topic was asked |
| `instruction`, `reassured_not_hostile` | as in the generic checklist |

## Content rules

- Everything fictional: no real people, real addresses or real organisations.
- No graphic violence or gore; the drama comes from urgency, not shock.
- English, natural spoken style; the caller speaks 1–3 short sentences per turn.
