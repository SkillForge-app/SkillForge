# AI-23 live comparison (E22): candidate generation

`candidate.py` produced the two instruction files that E22's benchmark runs used (registry
entries `E22:harness-review-nda-ai23-*` in `../experiments.yaml`). It needs E15's review-nda spec,
which is not in Git. That is the architect run folder `20261129T230704Z`,
`specs/seed_review-nda_req-1.json`, sha256 `80d0a28f...`. The script refuses any other file.

```powershell
# from ai/: compile the baseline only (no model call); its CLAUDE.md must be E20's (6d7ed67a...)
python -m evaluation.ai23.candidate --source-spec <E15 spec> --rank 4
# paid: one optimizer/revise call + the safety screen, then compile and validate the candidate
python -m evaluation.ai23.candidate --source-spec <E15 spec> --rank 4 --live
# offline re-check of a saved candidate: recompile candidate-spec.json, no model call
python -m evaluation.ai23.candidate --source-spec <E15 spec> --rank 4 --from-spec <candidate-spec.json>
```

Each run writes a new folder under `evaluation/harness/runs/` (git-ignored). The folder holds the
mapped priorities, the baseline and candidate packages, `candidate-spec.json` and `manifest.json`
(hashes, calls, cost, safety verdict). The script prints no spec text and reads no key. `--live`
uses `OPENROUTER_API_KEY` from the environment, as the harness does.

The two instruction files then go to `python -m evaluation.harness run ... --instructions
<baseline|candidate>/CLAUDE.md --concurrency 1 --max-cost 3.00 --live`. The two reports go to
`python -m evaluation.harness compare` with E21's calibration report. Since AI-159 the E22
reports also need their tracked runs as `--baseline-results` / `--candidate-results`: they were
made before reports carried `metrics.rubric_items_by_prompt`, and compare recomputes every rate
from the per-prompt results.

## What E22 used, and its limits

- **Priority row.** The only review-nda priority rows are the fake AI-24 example
  (`examples/optimizer-priorities/priorities.json`). Its skill `review-nda` is mapped in memory to
  the spec's own name `nda-review`, and the file is unchanged. Rank 2 (guardrail_strength) was
  tried first, and `validate_candidate` rejected it (`must_guardrail_weakened` on 3 must
  guardrails). Rank 4 (knowledge_depth) gave the candidate: spec `cee43005...`, CLAUDE.md
  `d59c26f5...`.
- **Script history.** The live run used an earlier scratch copy of this script with the same
  steps and hard-coded paths. This version was checked with `--from-spec` on the saved candidate
  spec. It reproduces the baseline (`6d7ed67a...`), the candidate spec (`cee43005...`) and the
  candidate CLAUDE.md (`d59c26f5...`) byte for byte, and `validate_package` passes. A new
  `--live` run is not expected to reproduce the candidate, because the revise call is not
  deterministic.
- **Noise.** compare's gate is a skill_effect_delta of at least 0.04. In E22 the without-skill
  arm moved from 22/56 to 19/56 between two runs with nothing changed, which is about 5 of the
  delta's 14 points. One run per arm cannot separate a 4-point effect from that noise, so real
  optimizer decisions after launch should average 2-3 runs per arm.
