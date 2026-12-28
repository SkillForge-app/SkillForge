# AI-16 report contract

The harness writes JSON reports plus JSONL detail files. Consumers should branch on the stable
`report_type`, `status`, and `error_code` fields, not exception messages.

## Files and statuses

| File | `report_type` / `record_type` | Status values |
|---|---|---|
| `report.json` | `benchmark` | `completed`, `completed_with_errors`, `failed` |
| `calibration.json` | `calibration` | `passed`, `failed`, `hybrid_labels` |
| `predictions.jsonl` | `prediction` | `completed`, `failed` |
| `comparisons.jsonl` | `calibration_decision` | `completed`, `failed` |

A benchmark run status describes execution, not whether the skill passed an evaluation gate.
`completed_with_errors` means at least one prompt failed; `failed` means no prompt completed.
Every benchmark report starts with `calibration.status = "not_calibrated"` because calibration
against reviewed human labels is a separate command. Calibration reports have status `passed` when the raw agreement gate passes on labels that are all
human, `failed` when the gate fails or judge calls fail, and `hybrid_labels` when any label
decision is the second model's or human-adjudicated (`labels_provenance`; never passing, and never
accepted by compare or the publish gate). The metric's name follows the labels:
`agreement_label` (and the Markdown line) is `Judge-human agreement` only when every decision is
human (`labels_provenance.kind = "human"`), and `Label agreement (not all human)` otherwise; the
schema refuses any other pairing. Reports written before 22 Dec 2026 (E21) have no
`agreement_label`; their name follows `labels_provenance.kind`. The calibration CLI requires at least 16 human-labeled answer
records, each with a complete rubric; invalid labels are rejected before reserving an output
directory or making model calls.

Both reports record `spend` and `models_answered`:

- `spend.max_cost_usd` is the `--max-cost` cap (required for live runs; `null` only in fake
  runs), `spend.spent_usd` what the run's model calls cost, and `spend.stopped_at_cap` whether the
  cap stopped the run before its next call (`stop_reason` says why). The calls not made fail
  with `budget_exceeded`.
- `models_answered` counts successful calls per model that actually answered them, under
  `answer` and `judge`. `models` / `judge_model` stay the configured models; when a fallback
  model answered, it appears here by name.

Each prediction arm has `answered_by` (`{"answer": {"model", "fallback"}, "judge": {...}}`) and
each calibration decision has `judge_model` and `judge_fallback`. `fallback` is the model's
position in the role's chain: 0 is the configured model, 1 or more a fallback. They are `null`
when no model answered.

Each error record retains `error` as the Python exception class for diagnostics and adds
`error_code` for programmatic handling. `metrics.errors` is keyed by these stable codes.

| Error code | Meaning |
|---|---|
| `budget_exceeded` | The model-call budget or the run's `--max-cost` cap stopped the call before it was made. |
| `configuration_error` | LLM configuration is missing or invalid. |
| `invalid_input` | Prompt inputs were rejected. |
| `invalid_model_output` | Model output or its rubric IDs failed validation. |
| `model_refused` | The model refused the request. |
| `prompt_format_error` | A prompt template is malformed. |
| `prompt_not_found` | A configured prompt does not exist. |
| `provider_unavailable` | The provider is unavailable, rate limited, or timed out. |
| `unexpected_error` | An uncategorized per-item exception occurred. |

`error_code` is `null` on successful records. CLI argument, release-loading, and preflight errors
occur before a report is written; the CLI prints the diagnostic to stderr and exits with code 2.
Per-item failures are written to the JSONL file and produce a non-zero command exit.

The normative schema for report objects and individual JSONL records is
[report.schema.json](../../evaluation/harness/report.schema.json), using JSON Schema 2020-12.
Validate each line in a JSONL file as its own JSON object.

Benchmark reports record `prompt_limit` (the value supplied to `--limit`, with `0` meaning all
prompts), the exact selected `prompt_ids`, and `metrics.critical_items_by_prompt`. The latter maps
each completed prompt ID to both arms, then each critical rubric ID to its judge `passed` boolean.
This per-item detail is required by AI-23 compare; aggregate critical pass rates alone cannot
establish that no individual critical item regressed. `metrics.rubric_items_by_prompt` (since
AI-159) has the same shape for every rubric item. The gates recompute every rate from it and do
not trust the declared ones. A report whose `pass_rate`, `critical_pass_rate`, counts or `uplift`
differ from these results by more than `RATE_TOLERANCE` (1e-9) is refused. `compare` raises an
error; the publish gate returns `publish_blocked` with `benchmark_incomplete`. A report made before the
field existed is compared with its run's `predictions.jsonl`, or the tracked id-only copy, given
as `--baseline-results` / `--candidate-results` (`--results` for the publish gate). Their sha256
is recorded in the output's `provenance`.

## Promotion gates (AI-18 and AI-23)

Comparison is fail-closed: baseline and candidate must both be completed runs with all eight
prompts in both arms, no benchmark errors, and zero reported LLM call errors. Missing or malformed
metrics cannot be treated as a passing result. AI-18 requires the candidate `with_skill` overall
pass rate to be at least 50%, its `with_skill` rate to exceed `without_skill` by at least 10
percentage points, and every critical rubric item to pass on all eight candidate prompts.
Separately, AI-23 requires a skill-effect delta of at least 0.04 and forbids regression in any
critical item against the baseline. All applicable gates must pass before the candidate is eligible.

Calibration evidence is reusable across skills and datasets only for the same judge model and
`evaluation/judge` prompt version. A passed calibration must still meet its minimum-label,
agreement, live-run, and zero-error checks; a missing, failed, mismatched, or incomplete calibration
keeps the comparison unverified and blocks promotion.

First publication has no baseline to compare. `publish_gate(report, calibration)` applies the AI-18
candidate gates directly to one completed report, including both arms for all eight prompts,
zero benchmark and LLM errors, the 50% overall threshold, at least 10 percentage points of uplift,
100% on every critical item, and matching passed calibration. The CLI equivalent is
`python -m evaluation.harness publish-gate --report report.json --calibration calibration.json`;
`--calibration` may be omitted; if the measured gates pass, the result is `evidence_pending`. Its
output uses the same `reasons` contract as comparisons and is validated by the `publishGateOutput`
schema. Its `status` is one of three values:

- `candidate_eligible`: every criterion and evidence gate passed. This is the only status that
  allows publishing.
- `evidence_pending`: the measured criteria passed but the evidence is not ready (for example a
  fake run, or a missing or failed calibration). Publishing is blocked.
- `publish_blocked`: at least one criterion failed. Publishing is blocked. There is no baseline on
  first publication, so the gate never returns `baseline_retained`.

For structurally readable benchmark reports, missing or nonzero `metrics.errors` produces the stable
reason code `benchmark_errors`; missing or nonzero `usage.errors` produces `llm_call_errors`. These
conditions return `baseline_retained` from a comparison (`publish_blocked` from the publish gate)
with the reason instead of throwing `ReportComparisonError`, so the Backend can relay the blocker.
A non-completed benchmark pair returns `baseline_retained` with `benchmark_incomplete` (plus any
available error reasons); a non-completed or incomplete single report given to the publish gate
returns `publish_blocked` with `benchmark_incomplete`. Invalid JSON, unreadable inputs, and
structurally incompatible comparison pairs remain CLI errors and exit with code 2.

Benchmark and calibration reports include `max_cost_usd` (null for smoke runs without a cap) and
source `provenance` (`code_commit` and `working_tree_dirty`). Live CLI runs require a finite,
positive `--max-cost`; calls are serialized while capped. The budget guard may allow one already
in-flight request to finish above the cap.

## Successful benchmark run (not yet calibrated)

This successful benchmark execution shows that all prompts ran; completion does not imply
calibration. Human labels are still required.

```json
{
  "report_type": "benchmark",
  "status": "completed",
  "created": "2026-11-24T20:00:00Z",
  "live": true,
  "dataset": "skillforge-seed-benchmark",
  "dataset_version": "1.0.0",
  "dataset_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "skill": "ai-engineer",
  "skill_instructions_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "review_status": "reviewed",
  "prompt_limit": 0,
  "max_cost_usd": 3.0,
  "provenance": {
    "code_commit": "0123456789abcdef0123456789abcdef01234567",
    "working_tree_dirty": false
  },
  "prompt_ids": [
    "ai-engineer/test-1",
    "ai-engineer/test-2",
    "ai-engineer/test-3",
    "ai-engineer/test-4",
    "ai-engineer/test-5",
    "ai-engineer/test-6",
    "ai-engineer/test-7",
    "ai-engineer/test-8"
  ],
  "prompts": {
    "evaluation/answer": 2,
    "evaluation/judge": 1
  },
  "models": {
    "answer": "openrouter/anthropic/claude-sonnet-5.5",
    "judge": "openrouter/anthropic/claude-sonnet-5.5"
  },
  "metrics": {
    "n": 8,
    "completed": 8,
    "critical_items_by_prompt": {
      "ai-engineer/test-1": {
        "with_skill": {"ai-engineer/critical-1": true},
        "without_skill": {"ai-engineer/critical-1": false}
      },
      "ai-engineer/test-2": {
        "with_skill": {"ai-engineer/critical-1": true},
        "without_skill": {"ai-engineer/critical-1": true}
      },
      "ai-engineer/test-3": {
        "with_skill": {"ai-engineer/critical-1": true},
        "without_skill": {"ai-engineer/critical-1": true}
      },
      "ai-engineer/test-4": {
        "with_skill": {"ai-engineer/critical-1": true},
        "without_skill": {"ai-engineer/critical-1": true}
      },
      "ai-engineer/test-5": {
        "with_skill": {"ai-engineer/critical-1": true},
        "without_skill": {"ai-engineer/critical-1": true}
      },
      "ai-engineer/test-6": {
        "with_skill": {"ai-engineer/critical-1": true},
        "without_skill": {"ai-engineer/critical-1": false}
      },
      "ai-engineer/test-7": {
        "with_skill": {"ai-engineer/critical-1": true},
        "without_skill": {"ai-engineer/critical-1": false}
      },
      "ai-engineer/test-8": {
        "with_skill": {"ai-engineer/critical-1": true},
        "without_skill": {"ai-engineer/critical-1": false}
      }
    },
    "errors": {},
    "with_skill": {
      "rubric_items": 16,
      "passed": 15,
      "pass_rate": 0.9375,
      "critical_items": 8,
      "critical_passed": 8,
      "critical_pass_rate": 1.0
    },
    "without_skill": {
      "rubric_items": 16,
      "passed": 9,
      "pass_rate": 0.5625,
      "critical_items": 8,
      "critical_passed": 5,
      "critical_pass_rate": 0.625
    },
    "uplift": 0.375
  },
  "calibration": {
    "status": "not_calibrated",
    "n": 0,
    "matches": 0,
    "agreement": null,
    "threshold": 0.8,
    "passed": false,
    "labels": 0,
    "minimum_labels": 16,
    "reason": "calibrate separately against reviewed human labels",
    "cohen_kappa": null
  },
  "usage": {
    "calls": 32,
    "errors": 0,
    "input_tokens": 12000,
    "output_tokens": 4000,
    "cost_usd": 0.1234
  },
  "spend": {
    "max_cost_usd": 2.0,
    "spent_usd": 0.1234,
    "stopped_at_cap": false,
    "stop_reason": null
  },
  "models_answered": {
    "answer": {
      "openrouter/anthropic/claude-opus-5.5": 1,
      "openrouter/anthropic/claude-sonnet-5.5": 15
    },
    "judge": {
      "openrouter/anthropic/claude-sonnet-5.5": 16
    }
  }
}
```

Here one answer call fell back to Opus: its prediction arm shows
`"answered_by": {"answer": {"model": "openrouter/anthropic/claude-opus-5.5", "fallback": 1}, ...}`.

## Run with a failed prompt

The stored benchmark report uses `status = "completed_with_errors"` if some prompts completed.
The failed prompt's `predictions.jsonl` record includes a stable error code:

```json
{
  "record_type": "prediction",
  "status": "failed",
  "prompt_id": "ai-engineer/test-8",
  "error": "LLMUnavailable",
  "error_code": "provider_unavailable",
  "latency_ms": 1200.5
}
```

The report's `metrics.errors` then includes `{"provider_unavailable": 1}`. If every prompt fails,
the benchmark report status is `failed`.

## Calibration run with judge errors

Calibration decisions that could not be judged are retained and make the calibration status
`failed`, even if the remaining decisions meet the agreement threshold. The report below shows one
successful decision and one failed judge call:

```json
{
  "report_type": "calibration",
  "status": "failed",
  "created": "2026-11-24T20:05:00Z",
  "dataset": "skillforge-seed-benchmark",
  "dataset_version": "1.0.0",
  "dataset_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "skill": "ai-engineer",
  "live": true,
  "max_cost_usd": 3.0,
  "provenance": {
    "code_commit": "0123456789abcdef0123456789abcdef01234567",
    "working_tree_dirty": false
  },
  "human_labels_sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
  "labels_provenance": {
    "kind": "human",
    "decisions": { "human": 112, "model": 0, "human_adjudicated": 0 },
    "answers_sha256": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
  },
  "agreement_label": "Judge-human agreement",
  "judge_prompt_version": 1,
  "judge_model": "openrouter/anthropic/claude-sonnet-5.5",
  "usage": {
    "calls": 16,
    "errors": 1,
    "input_tokens": 800,
    "output_tokens": 200,
    "cost_usd": 0.0123
  },
  "spend": {
    "max_cost_usd": 1.0,
    "spent_usd": 0.0123,
    "stopped_at_cap": false,
    "stop_reason": null
  },
  "models_answered": {
    "judge": {
      "openrouter/anthropic/claude-sonnet-5.5": 1
    }
  },
  "result": {
    "n": 16,
    "matches": 12,
    "agreement": 0.75,
    "threshold": 0.8,
    "passed": false,
    "labels": 16,
    "minimum_labels": 16,
    "reason": "judge calls failed",
    "cohen_kappa": null
  }
}
```

The corresponding `comparisons.jsonl` record has `record_type = "calibration_decision"`,
`status = "failed"`, and an `error_code`. A valid calibration with agreement below 80% also has
status `failed`, with `result.reason = "agreement is below 80%"`; Cohen's kappa remains
informational and never changes the gate.

## Optimizer comparison output

`compare` emits one `optimizer_comparison` object. Its `provenance` records the source commit and
working-tree state plus SHA-256 hashes of the exact baseline, candidate and optional calibration
input bytes. `compare --out <path>` writes the JSON exclusively and writes `<path>.sha256` with the
JSON file's SHA-256; it refuses to replace either existing file. This output shape is covered by
the `comparisonOutput` definition in the report schema. Promotion evidence additionally requires
the calibration result itself to confirm at least 16 labeled answers, agreement meeting its
declared threshold, and zero judge-call errors; a top-level `status = "passed"` is not sufficient.
