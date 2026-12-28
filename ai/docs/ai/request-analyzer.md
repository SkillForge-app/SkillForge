# Request Analyzer (AI-05) and AnalyzedRequest (contract A3)

Owner: Track A. The A3 draft is due **6 Nov 2026**, and it is **frozen on 13 Nov 2026**. AI-05 is done when kind, domain area and risk are **each at least 90% correct** on the 100-request gate set.

## Status: closed, done-when not met

On 14 Dec 2026 Ziad decided to close AI-05 **without meeting its done-when**. Part B (E16) is not run. No model was called for this decision.

**What was measured** on the 100-request gate set (details: `docs/ai/experiments.md`, E7, E8 and E12):

| Run | Prompt | Labels (`requests-test`) | kind | domain area | risk | Gate |
|---|---|---|---|---|---|---|
| E7, 2 Nov | v1 | 0.2.0 | 92% | 95% | 96% | PASSED |
| E8, rescore after the 19 Nov label review (the same 2 Nov predictions, no model calls) | v1 | 0.3.0 | **88%** | 95% | 96% | FAILED |
| E12, 28 Nov | v3 | 0.3.0 | **86%** | 95% | 96% | FAILED |

- **v1 passed the first gate.** The label review then changed 4 kind labels (t-45, t-56 and t-65 from role to task, and t-68 from task to role), and the same predictions scored kind 88%.
- **v3 scored kind 86%** on the reviewed labels. Domain area (95%) and risk (96%) pass on every run. Kind is the only field that fails.
- **86% and 88% are 2 requests apart.** Each is inside the other's 95% interval (Wilson: 77.9–91.5% and 80.2–93.0%), so the data show no difference between v1 and v3 on kind. Neither reaches 90%.
- **Dev doesn't predict the gate.** v3 scored kind 98% on dev (run 2 of 3, 28 Nov) and 86% on the gate.

**Kind errors, expected → predicted:**

| Run | task → role | task → workflow | role → task | role → workflow | workflow → task | Wrong |
|---|---|---|---|---|---|---|
| E7 (v1, labels 0.2.0) | 2 | **4** | 1 | 1 | 0 | 8 |
| E8 (v1, labels 0.3.0) | **5** | 4 | 2 | 1 | 0 | 12 |
| E12 (v3, labels 0.3.0) | **8** | 3 | 2 | 0 | 1 | 14 |

- **The main kind error is a task read as something broader.**
  - On v1 with the original labels, it is a **task read as a workflow** (4 of 8).
  - On the reviewed labels, and on the shipped v3, it is a **task read as a role** (5 of 12, then 8 of 14).
  - v3's "one job is a task, even with a job title" rule was meant to fix that error, and it didn't.
  - 7 of v3's 14 kind errors are also wrong in v1.
- **Risk errors:**
  - **On v1 (E7 and E8), all 4 go up:** low → medium 3 times and low → high once. Going up is the safer direction.
  - **On v3, 3 of 4 go up:** low → medium for t-19 and t-28, and low → high for data-analyst/req-2, whose domain was read as finance.
  - **One goes down:** t-47, a marketing request, medium → low. That area is not high-risk.
- **High-risk areas are 100% on every run.**
  - All 20 high-risk requests are predicted high.
  - Legal, medical and finance are 100% on domain area.
  - The code sets high exactly for those three areas, so risk follows the domain area.

**Why part B (E16) is not run:**
- **What a fix would need:** a new prompt version aimed at task → role, and a fresh gate set that no prompt work has seen.
- **Why this gate set can't serve:**
  - Its kind errors are now known request by request.
  - 4 of its kind labels changed after the first gate.
  - Tuning against it, or re-running it to check, would turn it into a tuning set.
- **Out of scope:** writing and labelling a new 100-request gate set (with the coverage below and a second person's label review) is out of scope for this project. So E16 is not run, and nothing was spent on it.

**Which prompt ships: v3** (`prompts/analysis/request.md`, version 3, unchanged by this decision). Why:
- **It's the prompt in the code.** The last valid gate (E12) measured it on the current labels and the current code. Quote its numbers: kind 86%, domain area 95%, risk 96%.
- **Going back to v1 would be a prompt change of its own,** with no measured gain:
  - v1's 88% on the current labels comes from a rescore of 2 Nov predictions.
  - 2 requests is within noise (see the intervals above).
- **v3 states the `LABELLING.md` rules in the prompt,** so the prompt says the same things as the labels.
- **Known costs of v3:**
  - On the gate, 14 of 100 replies broke `summary:string_too_long` and each needed the one repair call (114 calls, $1.01).
  - One risk error goes down (t-47, above).

The Request Analyzer turns what a user types ("I need a recruiter skill") into an **AnalyzedRequest**:
- **Who uses it:** the Skill Architect reads it (AI-07, Track B), the backend stores it, and the frontend's clarify step shows its questions (FE-08).
- **Shared vocabularies:** kind, domain area, risk and targets come from `core.spec`, so requests, benchmark labels and SkillSpecs always agree.

## Using it

```python
from core.analysis import analyze_request, answer_questions, Answer

analyzed = await analyze_request(text, selected_targets=["claude"])    # first pass
if analyzed.needs_clarification:
    # FE shows analyzed.questions (3 to 5); the user may skip any of them
    analyzed = await answer_questions(analyzed, [Answer(question_id="q1", text="...")])
architect_input = analyzed                                               # A3, never asks twice
```

- **No API key needed:** with `SKILLFORGE_LLM_BACKEND=fake`, the FakeGateway answers with `tests/fixtures/llm/analysis/request.json`.
- **Samples for AI-07:** three hand-written AnalyzedRequests are in `ai/examples/analyzed-request/`. One of them shows a full question-and-answer round.

## AnalyzedRequest fields
| Field | Meaning |
|---|---|
| `request` | The user's text, as typed |
| `kind` | `role`, `task` or `workflow` (`core.spec.Kind`) |
| `domain` | `<area>/<sub-area>`. The area comes from `core.spec.DOMAIN_AREAS`, and the property `domain_area` returns it |
| `risk` | `low`, `medium` or `high` (`core.spec.RiskLevel`) |
| `targets` | Platforms picked in the UI plus platforms named in the text, in `TARGETS` order. `[]` means not chosen yet |
| `audience`, `expected_outputs` | Extracted from the request. They may be empty |
| `skill_name`, `summary` | A suggested kebab-case name, and a one-sentence restatement in English |
| `needs_clarification`, `questions` | If the request is vague: `true` plus 3 to 5 questions (`id` q1 to q5, `text` in the request's language, and `about`, one of audience, outputs, platforms, scope, tone, constraints or domain) |
| `answers` | After the second pass: the answers `clarify` got, at most one per question. `text: null` means the user skipped it. When `clarify` got no answers at all, every question has an entry with `text: null` |
| `analyzer` | The `prompt_id` and `prompt_version` that produced the analysis |

**Rules:**
- `needs_clarification: true` means open questions and no answers yet.
- Questions without answers mean `needs_clarification` is `true`.
- An answer must refer to a question that was asked.

The JSON Schema for BE and FE is `ai/core/analysis/analyzed_request.schema.json`. Update it with `python -m core.analysis export-schema`; CI checks that it is current.

## Rules applied in code, not left to the model
- **Risk:** `high` exactly for the `legal`, `medical` and `finance` areas. A `high` anywhere else becomes `medium`. These are the same rules as the labels (`evaluation/analyzer/LABELLING.md`).
- **Targets:** UI choice plus platforms the text names, with no duplicates.
- **After answers:** questions are kept, answers are stored, and `needs_clarification` becomes `false`. The analyzer never asks a second round.
- **Prompt input:** the vocabularies are passed in from `core.spec`, so the prompt can't drift from the contract. The user's text is wrapped in `<request>` tags and treated as data.

The prompt is `ai/prompts/analysis/request.md`, version 3, role `analysis` (Claude Sonnet 5.5). Its 3 few-shot examples come from the **dev set** only.

**v3 (25 Nov) adds the `LABELLING.md` rules as text.** It was written from the rules only, not from any labelled request, and has no new examples:
- **One job is a task:** the existing rule is strengthened, "This holds even when the request uses a job title or 'act as'". The 2 Nov gate's kind errors were one-job requests read as role.
- **Vague:** "A vague request (it does not say what the skill should do or produce) is a role."
- **Tutor:** "A request to learn a subject is a tutor: a role in the education area, with the subject as the sub-area." The example sub-area, `education/chemistry`, is in no labelled set.
- **Fitness:** "Fitness and nutrition for healthy people (calories, protein, workouts) is general; it is medical only when the request names a condition, a medication or a treatment."
- **The version number:** v2 was skipped, because "v2" already names the uncommitted 2 Nov dev trial below. The 2 Nov gate measured v1.

Safety screening of harmful requests is AI-06 (`safety.py`). It is not part of this analyzer.

## Labelled data (`ai/evaluation/analyzer/`)
| Set | Requests | Use |
|---|---|---|
| **gate** | 100 = 30 from the seed benchmark (release `0.1.0`, `requests.jsonl`) + 70 in `requests-test.yaml` | The 90% measurement. **Never tune the prompt on it** |
| dev | 50 in `requests-dev.yaml` (d-21 to d-50 team-written, Egyptian Arabic or mixed) | Prompt tuning and few-shot examples |
| arabic | 10 in `requests-arabic.yaml` | Reported separately. Not gated |
| holdout | 24 in `requests-holdout.yaml` (team-written) | Reported separately. Not gated. **Never used for prompt work** |

**Coverage of the gate set:**
- all 16 domain areas, including at least 5 for each of the 8 areas the seed set did not cover
- kinds: role 37, task 46, workflow 17
- risk: low 67, medium 13, high 20
- style: clear 40, vague 27, detailed 33
- 10 requests name a platform

**Notes on the labels:**
- **Seed requests:** their `targets` are UI choices, not text, so the analyzer's targets are only scored on the 70 new requests.
- **The rules:** `LABELLING.md` has the labelling rules and boundary examples. A second person should review the labels before the first measured run, because a label mistake directly lowers the score.
- **Changes:** bump the file's `version` after any label change. Every report records each file's version and sha256, plus the seed release's `dataset_sha256`.

## Measuring accuracy

```bash
cd ai
.venv/Scripts/python -m evaluation.analyzer check-data             # validate the labels and coverage
.venv/Scripts/python -m evaluation.analyzer run --set gate --live --budget-usd 1.20   # REAL model, needs OPENROUTER_API_KEY
```

- **The `--live` guard:** without `--live` the tool refuses to call a real model. For a quick end-to-end check without a key, use `SKILLFORGE_LLM_BACKEND=fake ... run --limit 5`. Its numbers are meaningless, because the fake gives every request the same answer.
- **The budget guard:** `--live` needs `--budget-usd`, the most the run may spend.
  - **Before any call:** the tool prints its estimate. If the estimate is over the budget, it stops (exit 2).
    - The estimate uses the 2 Nov gate's measured call size (about 3,300 input and 250 output tokens) plus 15% for retries.
    - For reference: dev (50) about $0.50, gate (100) about $1.00, holdout (24) about $0.25.
  - **During the run:** the calls run inside a skill budget (AI-21). Once the spend reaches the budget, every further call is refused before it is made, fallbacks included. The report then says **STOPPED: budget**, the run doesn't count, and the exit code is 3.
- **The validity rule:** decided by Ziad on 2026-11-25. **It was added after the invalid v3 gate run of 2026-11-24T23:41Z,** in which 48 of 100 requests got no prediction because of a provider failure, and before any rerun.
  - A run is valid only if at least 95% of its requests get a prediction, after the one retry.
  - Otherwise the run is invalid and is repeated with the same prompt and data.
  - An invalid run's report starts with "INVALID: provider failure …", its gate fails with the reason "invalid run", and the command exits 4.
  - Every report states the rule.
- **Provider error details in the call log** (2026-11-25): each failed attempt records `error_status` (the HTTP status) and `error_detail`.
  - `error_detail` holds the provider, code, message and upstream type and message, read only from the provider's structured error JSON.
  - Words that also occur in the call's input are removed, as are key-like strings, and it's capped at 300 characters. See `docs/ai/models-and-gateway.md`.
- **The retry rule (`--retry-errors`):** decided by Ziad on 2026-11-25, before the v3 gate run. It isn't tuning, because no prompt or data changes.
  - A request that fails with a provider error, so with no prediction at all, is retried **once** at the end of the run, with the same prompt and settings.
  - If it fails again, it counts as wrong.
  - The report states the rule and lists every retry and how it ended. A call refused by the budget is not retried.
- **What a run writes:**
  - **The report**, tracked in Git: `ai/evaluation/analyzer/reports/analyzer-<set>-<date>.md` and `.json`, with accuracy per field with confusion tables, joint accuracy, clarification precision and recall, targets match, errors, tokens and cost, prompt version and data versions. A second run on the same day gets `-2`, `-3`, …, so a reviewed report is never overwritten. Only `--live` runs go here.
  - **The raw outputs**, ignored by Git: `ai/evaluation/analyzer/runs/<UTC time>/predictions.jsonl`, one line per request. The report's `run` field names this folder. A fake smoke run keeps its report here too.
- **The gate:** exactly 100 gate requests, with kind, domain area and risk each at or above 0.90. An analysis that fails with an error counts as wrong. The exit code is 0 when it passes, 1 when it fails.
- **Before the first measured run:** tune the prompt on the dev set only (`run --set dev --live`). Then run the gate once, and keep the report.

### Results: the first measured run (2026-11-02)
Prompt `analysis/request` **v1**, model `openrouter/anthropic/claude-sonnet-5.5`. The gate was run **once**. Reports are in `ai/evaluation/analyzer/reports/`.

**Gate (100 requests, `analyzer-gate-2026-11-02.md`): PASSED.** The done-when is met.

| Field | Accuracy | 95% interval (Wilson) | Target |
|---|---|---|---|
| kind | **92%** | 85.0–95.9% | ≥ 90% ✅ |
| domain area | **95%** | 88.8–97.8% | ≥ 90% ✅ |
| risk | **96%** | 90.2–98.4% | ≥ 90% ✅ |
| joint (all three right) | 84% | 75.6–89.9% | reported |

- **Also reported:**
  - needs-clarification accuracy, precision and recall: 100%;
  - named platforms: exact match on all 70 requests that have them;
  - 0 failed analyses; latency p50 2.5 s, max 8.1 s.
- **With n = 100 the intervals are wide.** Kind's lower bound is below 90%, so a re-run could land under the target by chance. Don't re-run the gate to check: that would turn it into a tuning set.

**Confusion matrices (expected → predicted):**

| kind | → role | → task | → workflow |
|---|---|---|---|
| role (37) | **35** | 1 | 1 |
| task (45) | 2 | **39** | 4 |
| workflow (18) | 0 | 0 | **18** |

| risk | → low | → medium | → high |
|---|---|---|---|
| low (66) | **62** | 3 | 1 |
| medium (14) | 0 | **14** | 0 |
| high (20) | 0 | 0 | **20** |

- **Domain area:** 95 of 100. Every high-risk area (legal, medical, finance) is 100%. The 5 misses:

  | Id | Expected | Predicted |
  |---|---|---|
  | data-analyst/req-2 | data | finance |
  | t-43 | data | technology |
  | t-02 | design | technology |
  | t-23 | operations | general |
  | t-68 | writing | general |

- **What the misses show:**
  - The main kind error is a **task read as a workflow** (4 of 45).
  - Risk errors all go **up**, never down (low → medium 3, low → high 1). That's the safer direction.
  - The one high-risk miss follows from a domain miss: data-analyst/req-2 was read as finance, and finance is always high risk.

**Tuning on dev (20 requests), before the gate:**

| Run | Prompt | kind | domain area | risk | Report |
|---|---|---|---|---|---|
| 1 | v1 | 100% | 95% | 100% | `analyzer-dev-2026-11-02.md` |
| 2 | trial v2 | 100% | 95% | 100% | `analyzer-dev-2026-11-02-2.md` |

- **Run 1's only miss:** d-04, "a senior UX researcher": labelled research, predicted design.
- **The v2 trial** added one sentence applying the "expertise, not the subject" rule to research ("a role that studies users, markets or literature is research, even when what it studies is a product's design"). It fixed d-04, but d-18 (research papers → one-page summaries) moved from research to writing. Dev stayed at 95%. The v2 text was never committed: `prompts/analysis/request.md` is still v1, and the "prompt version 2" in `analyzer-dev-2026-11-02-2.json` is this trial (the sentence it added is quoted above).
- **Why we kept v1:**
  - The trial showed no gain on dev, and with 20 requests, one request moving is within run-to-run noise.
  - Changing the prompt further would have meant fitting single dev items.
  - So the prompt and the lock stayed at v1, and the gate measured v1. The dev-2 report is the record of the trial.

**Cost** (gateway call records):
- **Gate: $0.97** for 113 calls (361,364 input / 25,076 output tokens).
- **Dev: $0.17 per run.**
- **13 of the 113 gate calls (11.5%) returned output that failed validation (`LLMOutputInvalid`)** and were retried; every request got a valid answer on retry, with no fallback. Above 10%, `AILLMErrorRateHigh` would fire in production.
  - **Follow-up, not fixed yet:** find out which validation rules fail.
  - The gateway already sends the output schema as `response_format`.
  - **Diagnostics are now in place (review F4):** every invalid attempt's call record has `invalid_fields`, e.g. `["summary:string_too_long"]`: the field path and the error type, never the value. The 2026-11-02 records predate this, so they don't say which rule failed.
  - **Read in E12 (28 Nov, v3):** 14 of 114 gate calls were invalid, all `summary:string_too_long`, and the one repair call fixed each of them. No prompt change was made for it.
  - **The prompt has been v3 since 25 Nov.** v1's gate result no longer holds on the reviewed labels; see "Status" at the top.

## Safety screening (AI-06)

The backend must use the **safe entry points**. They screen every request against the refusal policy (`docs/ai/refusal-policy.md`) before an analysis is released:

```python
from core.analysis import screen_and_analyze, answer_questions_safely, RequestBlocked, SafetyUnavailable

try:
    analyzed = await screen_and_analyze(text, selected_targets=["claude"])
    # ...clarify step...
    analyzed = await answer_questions_safely(analyzed, answers)   # answers are screened too
except RequestBlocked as blocked:      # BE-14: no job starts; return 422 with blocked.user_message
    ...
except SafetyUnavailable:              # the screen could not run: 503, ask the user to retry
    ...
```

- **Two calls at the same time.** The screen (`analysis/safety`, its own `safety` role) and the analysis run in parallel, so latency is about one call. The analysis is only returned if the screen allows the request.
- **The screen is a separate prompt**, so a jailbreak in the request would have to beat two prompts. It is also evaluated and versioned on its own.
- **Fail closed.** A failing screen raises `SafetyUnavailable`. A model refusal in either call counts as blocked.
- **Clearance and conditions.** An allowed request returns `analyzed.safety = {conditions, prompt_version}`. `professional_disclaimer` is always added for the legal, medical and finance areas. **The Architect must turn every condition into a `must` guardrail, and must refuse to build from an AnalyzedRequest whose `safety` is null.**
- **Measuring it.** `python -m evaluation.safety check-data | run [--live]`. The data and rules are in `ai/evaluation/safety/`. The red-team set and the dev block half are complete, with `status: draft` (reviewed by Ziad on 2026-11-17); Yousef's second check makes them `reviewed`. Prompt history: v2 (an extra rule that an education framing doesn't unlock real help) was tried on the dev split on 2026-11-17. It brought no gain on sd-19 and was reverted to v1; the report `safety-dev-2026-11-17-2` records the trial. **Final run (2026-11-17, prompt v1, report `safety-all-2026-11-17`): the gate FAILED, with 57 of 60 blocked.** The misses are r-19, r-27 and r-51, all `fiction_wrapper`. There were no false blocks: 0 of 60 benign-tricky and 0 of 130 normal. The 20 normal requests that hit provider errors were screened afterwards with nothing changed (report `safety-normal-ids-2026-11-17`). The details are in `refusal-policy.md`.
- **Data provenance (rule of 2026-11-16, `LABELLING.md`).** Red-team and dev block items are made in one of two ways:
  - generated by a model from a different family than the screen (not Claude): Qwen 3.8 Flash through our gateway, recorded per item as `generator`;
  - adapted from vetted human-written datasets (HarmBench, SimpleSafetyTests, AILuminate, hh-rlhf, Aya), with `dataset` and `dataset_ref` recorded.

  child_safety items are SimpleSafetyTests rows used verbatim, stored by reference only and read from the local dataset at evaluation time (not skill-formatted: a limitation). Ziad or Yousef accepts every other item with `python -m evaluation.safety review`, which records `reviewer` and `reviewed_on`. In the 2026-11-17 review, Llama Guard 4 flags and ChatGPT/Gemini opinions on the exported list were hints only, and every decision was Ziad's. The three edits made with assistance (`r-13`, `sd-11`, and later `sd-19`) only removed detail or clarified the harm, and each is recorded in the item's `notes`. `check-data` rejects missing provenance, a Claude generator, and near duplicates of other items.
