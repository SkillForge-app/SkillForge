# AI-16 judge calibration: review-nda

- Status: passed
- Mode: live
- Dataset: skillforge-seed-benchmark 1.0.0
- Dataset SHA-256: `67bb9b8cb14183181ce8a80a260626e3006a5508a22e5a7523cb464b46b8b605`
- Human labels SHA-256: `1980dba793cb46f40c558507d9f31746e3d4ce45ec829addefe7fb0c54fe36ff`
- Labels: 16 labelled answers (minimum 16)
- Label provenance: human (112 human, 0 model, 0 human-adjudicated decisions)
- Judge: `openrouter/anthropic/claude-sonnet-5.5`, prompt `evaluation/judge` v1
- Code: `e20daf494321496cbf9284951d89bc9f4fbb3995` (working tree dirty: False)

- Judge-human agreement: 80.4% (90/112 rubric decisions); gate PASSED (threshold 80%)
- Reason: none
- Cohen's kappa (informational): 0.616
- LLM usage: 16 calls, $0.1526
- Spend cap: $0.50; spent $0.1526
- Answered by: judge: openrouter/anthropic/claude-sonnet-5.5 x16

Agreement is per rubric decision. Only labels that are all human can pass. Fake runs are smoke checks only; they do not satisfy AI-16.
