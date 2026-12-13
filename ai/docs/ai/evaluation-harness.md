# Evaluation harness (AI-16)

The harness uses an immutable AI-04 release. For each `test` prompt it generates one answer
with the compiler-generated skill instructions and one without them, then grades both answers
against the skill's rubric. The `should_not_trigger` set is evaluated separately by AI-17.
See [AI-17 trigger accuracy](ai-17-trigger-accuracy.md) for the trigger-classifier run and its
target-specific AI-14 description inputs.

## Run a benchmark

Compile the SkillSpec with BE-09 and save the target's instruction artifact (for example
`CLAUDE.md` or `AGENTS.md`). Then run:

```powershell
cd ai
.\.venv\Scripts\python.exe -m evaluation.harness run `
  --release .\evaluation\benchmarks\seed\releases\1.0.0 `
  --skill ai-engineer `
  --instructions C:\path\to\compiled\CLAUDE.md `
  --max-cost 2.00 `
  --live
```

`--live` is required for real provider calls, and a live run also requires `--max-cost` (see
[Spend cap](#spend-cap)). The command reports its planned answer/judge call count and the cap
before making calls. Live runs require a reviewed skill record in the release, a configured
provider key, and a new output directory. Reports record the dataset name, version and
`dataset_sha256`, the compiled-instruction SHA-256, prompt versions, model roles, per-arm rubric
scores, LLM usage, the spend cap with the actual spend, and the model that answered each call.
Do not edit or replace an existing report directory.

For code-level smoke tests, inject a fake gateway in tests. Fake model output is not evaluation
evidence and cannot satisfy AI-16.

The machine-readable report and JSONL record contract, including statuses and error codes, is
defined in [AI-16 report contract](ai-16-report-contract.md) and
[its JSON Schema](../../evaluation/harness/report.schema.json).

## Calibrate the judge

Human labels are stored separately from the immutable benchmark because adding them is a later
minor dataset release. The harness accepts JSONL records with this shape:

```json
{
  "prompt_id": "ai-engineer/test-1",
  "prompt": "The exact benchmark prompt",
  "condition": "with_skill",
  "answer": "The exact answer reviewed by a person",
  "rubric_scores": {"ai-engineer/rubric-1": true},
  "reviewer": "reviewer-id"
}
```

Each record ties a review to an exact answer and includes one or more rubric decisions. The
prompt must match the pinned release, and rubric IDs must exist in that release. Run:

```powershell
.\.venv\Scripts\python.exe -m evaluation.harness calibrate `
  --release .\evaluation\benchmarks\seed\releases\1.0.0 `
  --skill ai-engineer `
  --labels .\human-labels.jsonl `
  --max-cost 1.00 `
  --live
```

Agreement is calculated per rubric decision: each scored criterion for each labeled answer is one
decision, not one whole answer or benchmark sample. The 80% gate is raw exact agreement across
those individual decisions. Missing labels, failed judge calls, or raw agreement below 80% do not
pass. Calibration calls the judge on the exact human-reviewed answers; it does not regenerate
them.

The calibration report also includes Cohen's kappa as a chance-corrected statistic. It is
informational only and does not affect the 80% gate; it is `null` when expected chance agreement is
1 and the statistic is undefined. It is computed over successful judge decisions; failed calls
still make the calibration fail. Judge inputs contain the request, exact answer, and rubric only:
they do not include the `with_skill`/`without_skill` condition or the original skill instructions.

See [AI-16 human-labeling instructions](ai-16-human-labeling.md) before preparing labels.

## Spend cap

`run` and `calibrate` take `--max-cost <USD>`, a hard cap on the run's model spend, like
`evaluation.trigger`'s. A live run refuses to start without it (exit 2, nothing written); a fake
run may omit it. The cap is enforced in `evaluation/harness/ledger.py`:

- Before each model call, the call is not made when the spend so far plus the projected cost of
  the calls in flight and this one would pass the cap. A call's projected cost is the most
  expensive call of the run so far (all its attempts: retries, repairs and fallbacks).
- Once a call is refused, every later call is refused too: the run stops cleanly. The calls made
  are kept and scored, and the rest fail with `budget_exceeded`. The benchmark status is then
  `completed_with_errors` or `failed`; a calibration fails with reason "stopped at the spend cap".
- While a call runs, the gateway's skill budget (same cap) is checked before every retry or
  fallback attempt.
- A call whose cost is unknown (an unpriced model) stops a capped run: the cap can no longer be
  held.

Limits: the first calls of a run have nothing to project from, and a call can cost more than any
before it, so the spend can pass the cap by at most the calls in flight at that moment. With
`--concurrency N` a benchmark has up to 2N calls in flight (both arms of each prompt run
together); use `--concurrency 1` for the tightest bound.

Both reports record `spend`: `max_cost_usd`, `spent_usd` (every attempt of every call),
`stopped_at_cap` and `stop_reason`. The Markdown report prints it as "Spend cap".

## Which model answered

`models` (benchmark) and `judge_model` (calibration) are the configured models. A role can fall
back to another model (for `default` and `judge`: Opus, then direct Sonnet) when the configured
one is down, so the reports also record the model that actually answered:

- `models_answered`: successful calls per model, by `answer` and `judge`;
- each prediction arm's `answered_by`: `{"answer": {"model", "fallback"}, "judge": {...}}`, where
  `fallback` is the model's position in the role's chain (0: the configured model);
- each calibration decision's `judge_model` and `judge_fallback` (null when the call failed).

A run with any `fallback` above 0 was not answered by the configured model alone; say so when
reporting its results.

## Model limitation

The answer and judge roles currently use the same configured model,
`openrouter/anthropic/claude-sonnet-5.5`. This can create self-preference and correlated errors.
Consider using a different model for judging in a later change; the current AI-16 gate does not
claim independence between the answer and judge models.

## Current limitation

The checked-in workspace contains the reviewed seed release `1.0.0` and one live baseline run
(E20, review-nda, 13 Dec 2026; see [experiments](experiments.md)), but no human-label release. The
AI-16 calibration gate remains pending until humans label answers. No labels should be inferred from
fake runs or generated by an LLM.

## Tracked runs

A live run's `predictions.jsonl` holds answers and rationales, so it stays in the git-ignored
`evaluation/harness/runs/`. To register a run, commit its report as
`evaluation/harness/reports/<name>.json` (with a `run` field naming the run folder) and `.md`, and an
id-only copy of its predictions made by `evaluation/reproduce/track.py` `convert()` under
`evaluation/harness/reports/runs/<run>/`: each line keeps the prompt id and each arm's rubric
decisions as rubric ids, never text. `python -m evaluation.reproduce check` re-scores it with
`compute_metrics` and checks that the `.md` is what the `.json` renders to.
