# AI-16 evaluation: review-nda

- Run status: completed
- Mode: live
- Dataset: skillforge-seed-benchmark 1.0.0
- Dataset SHA-256: `67bb9b8cb14183181ce8a80a260626e3006a5508a22e5a7523cb464b46b8b605`
- Skill instructions SHA-256: `d59c26f57aa4d178d87ae8ed00c7f5b93ba9a4be44572c768af16465a9d144cc`
- Review status: reviewed
- Prompts: 8/8 completed

| Condition | Rubric pass rate | Critical pass rate |
|---|---:|---:|
| With skill | 66.1% | 100.0% |
| Without skill | 33.9% | 81.2% |

- Uplift (with minus without): +32.1%
- Judge-human agreement: not measured; gate NOT PASSED (threshold 80%)
- Cohen's kappa (informational): not measured
- LLM usage: 32 calls, $0.3535
- Spend cap: $3.00; spent $0.3535
- Answered by: answer: openrouter/anthropic/claude-sonnet-5.5 x16; judge: openrouter/anthropic/claude-sonnet-5.5 x16

Fake runs and runs against draft benchmark data are smoke checks only; they do not satisfy AI-16.
