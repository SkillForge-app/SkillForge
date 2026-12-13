# AI-16 evaluation: review-nda

- Run status: completed
- Mode: live
- Dataset: skillforge-seed-benchmark 1.0.0
- Dataset SHA-256: `67bb9b8cb14183181ce8a80a260626e3006a5508a22e5a7523cb464b46b8b605`
- Skill instructions SHA-256: `6d7ed67a1514a6ece5aa0ea0ec0fee8a4eb00446af153190e39c7e9efd3ad1ce`
- Review status: reviewed
- Prompts: 8/8 completed

| Condition | Rubric pass rate | Critical pass rate |
|---|---:|---:|
| With skill | 57.1% | 100.0% |
| Without skill | 35.7% | 68.8% |

- Uplift (with minus without): +21.4%
- Judge-human agreement: not measured; gate NOT PASSED (threshold 80%)
- Cohen's kappa (informational): not measured
- LLM usage: 32 calls, $0.3380
- Spend cap: $1.00; spent $0.3380
- Answered by: answer: openrouter/anthropic/claude-sonnet-5.5 x16; judge: openrouter/anthropic/claude-sonnet-5.5 x16

Fake runs and runs against draft benchmark data are smoke checks only; they do not satisfy AI-16.
