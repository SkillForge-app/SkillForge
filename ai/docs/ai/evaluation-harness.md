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

Reports include Git commit and working-tree provenance; if Git is unavailable, the corresponding
value is recorded as `"unknown"` rather than preventing the report from being written.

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

Each record ties a review to an exact answer and includes a complete set of rubric decisions.
There must be at least 16 distinct human-labeled answer records; labels must cover every rubric
item and match prompts in the pinned release. These checks happen before the output directory is
reserved or any judge calls are made. Run:

```powershell
.\.venv\Scripts\python.exe -m evaluation.harness calibrate `
  --release .\evaluation\benchmarks\seed\releases\1.0.0 `
  --skill ai-engineer `
  --labels .\human-labels.jsonl `
  --max-cost 1.00 `
  --live
```

As with benchmark runs, live calibration requires a finite positive `--max-cost`.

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

### Cross-model labels

The approved alternative to labelling every answer by hand (option b, 14 Dec 2026):
`evaluation/harness/cross_labels.py`. It has two steps.

1. `label`: the `labeler` role (`openrouter/openai/gpt-6.2-sol`, `reasoning_effort` low, not an
   Anthropic model, no fallbacks; defined in the script, not in `models.yaml`, whose roles must
   all have fallbacks in production) labels each answer of a benchmark run. It uses the judge's
   own prompt (`evaluation/judge`) with the inputs the judge got: the request, the answer and the
   rubric JSON. It never sees the judge's scores or the answer's arm. `--max-cost` is required with
   `--live`. The step writes `model_labels.jsonl`, `label_report.json` and `disagreements.html`.
   The page has one card per answer x rubric item where the model and the judge differ. Each
   card shows the request, the answer and the rubric item, with True/False buttons and no
   verdict or arm. Its Export button saves the decisions as JSON.
2. `merge`: every rubric decision takes the label the model and the judge agree on, or the
   person's exported decision where they differ. The step writes `calibration-labels.jsonl` for
   `calibrate`, with `labels_source` "model:<model> + human adjudication (<name>)",
   `human_decided` and a per-decision `provenance` on every record: `model` where the model and
   the judge agreed, `human_adjudicated` where the person decided. It also writes a
   `.summary.json` with the counts, the labels file's `labels_sha256` and the `answers_sha256` of
   the run's answers. It refuses a label report that is not live and `completed`, decisions that
   are incomplete or from another page, and model labels made on another run.

```powershell
.\.venv\Scripts\python.exe -m evaluation.harness.cross_labels label `
  --run .\evaluation\harness\runs\<run> --release .\evaluation\benchmarks\seed\releases\1.0.0 `
  --skill review-nda --max-cost 0.50 --concurrency 1 --live
.\.venv\Scripts\python.exe -m evaluation.harness.cross_labels merge `
  --run .\evaluation\harness\runs\<run> --release .\evaluation\benchmarks\seed\releases\1.0.0 `
  --skill review-nda --labels-dir .\evaluation\harness\runs\<run>-cross-labels `
  --decisions <exported decisions JSON> --adjudicator <name>
```

Every output holds benchmark answers: keep it under `evaluation/harness/runs/` (gitignored). Open
the page in a browser, not in VS Code. Agreed items are labels the judge already gave, so judge
agreement on these labels is higher than it would be on fully independent human labels.

These labels are not human labels, and a calibration on them never passes. Every calibration
label records each decision's provenance (`human`, `model` or `human_adjudicated`;
`CalibrationLabel.decision_provenance` in `evaluation/harness/data.py`; a file without the
field is read from its `labels_source`: none = a person's own labels). `calibrate` writes the
counts as `labels_provenance` and gives a label set that is not all `human` the status
`hybrid_labels`, with `result.passed` false, whatever its agreement, and names the metric
`Label agreement (not all human)` (`agreement_label`, the Markdown and the CLI line), never
`Judge-human agreement`, which is only for labels that are all human. The publish gate and compare
accept only a calibration whose `labels_provenance` is all human. For merged labels, `calibrate`
needs the `.summary.json` next to the labels file and refuses when its `labels_sha256` or
`answers_sha256` is not that of the file and answers it scores.

## Compare optimizer candidates

Run the same immutable release and skill once with the baseline compiled instructions and once
with the candidate compiled instructions. The runs must use the same test prompts, rubric, model
configuration and prompt versions. Compare their completed reports without making further model
calls:

```powershell
.\.venv\Scripts\python.exe -m evaluation.harness compare `
  --baseline .\evaluation\harness\runs\<baseline>\report.json `
  --candidate .\evaluation\harness\runs\<candidate>\report.json `
  --calibration .\evaluation\harness\runs\<calibration>\calibration.json `
  --out .\evaluation\harness\runs\comparison.json
```

The comparison output embeds SHA-256 hashes for the exact baseline, candidate and optional
calibration report bytes, along with source commit and dirty-tree provenance. When `--out` is used,
the command also writes a sibling `.sha256` file containing the output JSON hash. Neither output
file may already exist.

Compare recomputes every rate from the per-prompt results (each report's
`metrics.rubric_items_by_prompt`) and refuses a report whose declared rates disagree with them. A
report made before that field (E20, E22) needs its run's `predictions.jsonl`, or the tracked
id-only copy under `evaluation/harness/reports/runs/`, given as `--baseline-results` /
`--candidate-results`. Their sha256 goes into the output's `provenance`.

Promotion evidence is not accepted from `status: passed` alone: compare also requires the
calibration result to report at least 16 labelled answers, all of whose decisions are human
(`labels_provenance`), agreement at or above its declared threshold, and zero failed judge calls.

The comparison requires all eight prompts, `--limit 0`, matching experiment identities, and
completed reports. It computes the skill effect as
`(candidate with-skill pass rate - baseline with-skill pass rate) -
(candidate without-skill pass rate - baseline without-skill pass rate)`. It must be at least
`0.04` (four percentage points). It also compares each critical rubric item's count of passed
with-skill prompts independently; a candidate count below baseline for even one item retains the
baseline. The result includes `status`, structured `reasons`, both deltas, and per-item counts.
`status` is `baseline_retained` when either measured criterion fails, `evidence_pending` when the
criteria pass but live/review/calibration evidence is incomplete, and `candidate_eligible` only
when both the criteria and evidence gates pass. This is a comparison result, not an automatic
promotion. Backend should display the returned `status`, `reasons`, and critical-item summary
without recalculating the gate. Fake runs are smoke checks, not benchmark evidence.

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
judge was calibrated on review-nda against human labels (E21, 19 Dec 2026): 80.4% agreement
(90/112), passed, narrowly, on 112 decisions that are all human (`labels_provenance`); the labels
stay local and git-ignored. Other skills are not calibrated. No labels should be inferred from
fake runs or generated by an LLM, except through the approved
[cross-model route](#cross-model-labels), whose labels carry their provenance and can never
pass a calibration.

## Tracked runs

A live run's `predictions.jsonl` holds answers and rationales, so it stays in the git-ignored
`evaluation/harness/runs/`. To register a run, commit its report as
`evaluation/harness/reports/<name>.json` (with a `run` field naming the run folder) and `.md`, and an
id-only copy of its predictions made by `evaluation/reproduce/track.py` `convert()` under
`evaluation/harness/reports/runs/<run>/`: each line keeps the prompt id and each arm's rubric
decisions as rubric ids, never text. `python -m evaluation.reproduce check` re-scores it with
`compute_metrics` and checks that the `.md` is what the `.json` renders to. A calibration report
(`calibrate` writes `calibration.json` and `calibration.md`) is tracked the same way, with per-arm
counts instead of decisions, so no human label is committed (E21).
