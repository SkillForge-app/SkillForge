# Skill Architect evaluation, 2026-11-29T00:33:54Z

Mode: LIVE. Prompts {'architect/generate': 3, 'architect/repair': 1}, model `openrouter/anthropic/claude-sonnet-5.5`.

**Validity rule:** A run is valid only if at least 95% of each set's requests got a prediction (valid or not) after the one retry. Otherwise it is INVALID: a provider failure, not a measurement of the prompt, and it is repeated with the same prompts and data. (Decided 2026-11-26; as AI-05.)

**Pause rule:** After 5 requests in a row end in a provider error, no new request starts: the run is PAUSED and resumed later with --resume; requests that never started are run then. (Decided 2026-11-26, after the AI-05 gate run of 2026-11-24 lost 48 requests to an outage.)

**Retry rule (decided before this run):** A request that ends in a provider error (no spec attempt came back) is retried ONCE, at the end of the run segment, with the same prompts and settings. If it fails again, it counts as not valid. (Decided 2026-11-26, before the first live architect run; as AI-05.)

Retried: 0; succeeded on retry: 0; still failed (counted not valid): 0.

| Set | n | valid | first try | attempts | safety guardrails | errors |
|---|---|---|---|---|---|---|
| dev | 8 | 100% | 100% | {'1': 8} | 100% | 0 |

Usage: 8 calls, 42642 input / 15093 output tokens, $0.2362 (budget $2.0).
