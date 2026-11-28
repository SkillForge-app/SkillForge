# Skill Architect evaluation, 2026-11-28T23:34:57Z

Mode: LIVE. Prompts {'architect/generate': 3, 'architect/repair': 1}, model `openrouter/anthropic/claude-sonnet-5.5`.

**PAUSED: provider outage.** 5 requests in a row ended in a provider error; 2 requests or retries did not start. Resume the run later (--resume).

**INCOMPLETE: requests with no outcome (dev: 2). Resume the run.**

**Validity rule:** A run is valid only if at least 95% of each set's requests got a prediction (valid or not) after the one retry. Otherwise it is INVALID: a provider failure, not a measurement of the prompt, and it is repeated with the same prompts and data. (Decided 2026-11-26; as AI-05.)

**Pause rule:** After 5 requests in a row end in a provider error, no new request starts: the run is PAUSED and resumed later with --resume; requests that never started are run then. (Decided 2026-11-26, after the AI-05 gate run of 2026-11-24 lost 48 requests to an outage.)

**Retry rule (decided before this run):** A request that ends in a provider error (no spec attempt came back) is retried ONCE, at the end of the run segment, with the same prompts and settings. If it fails again, it counts as not valid. (Decided 2026-11-26, before the first live architect run; as AI-05.)

Retried: 0; succeeded on retry: 0; still failed (counted not valid): 0.

| Set | n | valid | first try | attempts | safety guardrails | errors |
|---|---|---|---|---|---|---|
| dev | 6 | 0% | 0% | {} | n/a | 6 |

Failed call attempts (from the call log; no messages):

| error | HTTP status | provider | model link | count |
|---|---|---|---|---|
| MissingApiKey | None | - | 2 | 6 |
| BadRequestError | 400 | Google | 0 | 4 |
| BadRequestError | 400 | Anthropic | 1 | 3 |
| BadRequestError | 400 | Google | 1 | 2 |
| BadRequestError | 400 | Anthropic | 0 | 1 |
| BadRequestError | 400 | Azure | 0 | 1 |
| BadRequestError | 400 | Azure | 1 | 1 |

Usage: 18 calls, 0 input / 0 output tokens, $0.0 (budget $2.0).
