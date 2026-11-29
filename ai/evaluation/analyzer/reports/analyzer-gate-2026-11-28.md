# Request Analyzer evaluation, 2026-11-28T23:52:13Z

Mode: LIVE. Prompt analysis/request v3, model `openrouter/anthropic/claude-sonnet-5.5`.

**Validity rule:** A run is valid only if at least 95% of its requests get a prediction (after the one retry). Otherwise the run is invalid and is repeated with the same prompt and data. (Rule added 2026-11-25, after the invalid gate run of 2026-11-24T23:41Z.)

**Retry rule (decided before this run):** A request that fails with a provider error (no prediction at all) is retried ONCE at the end of the run, with the same prompt and settings. If it fails again, it counts as wrong.

Retried: 0; succeeded on retry: 0; still failed (counted wrong): 0.

**Gate (each field >= 90% on 100 requests): FAILED**
- kind accuracy 0.86 < 0.90

| Set | n | kind | domain area | risk | joint | clarify acc. | errors |
|---|---|---|---|---|---|---|---|
| gate | 100 | 86% | 95% | 96% | 78% | 99% | 0 |

Usage: 114 calls, 383016 input / 24657 output tokens, $1.0126 (budget $1.05).

Data: skillforge-seed-benchmark 0.1.0 (f0a92ff2f445), analyzer-requests-test 0.3.0 (be020af71e5b), analyzer-requests-dev 0.3.0 (d5517bfb19a5), analyzer-requests-arabic 0.2.0 (903fdc5ee5bf), analyzer-requests-holdout 0.1.0 (922bfe8cc027)
