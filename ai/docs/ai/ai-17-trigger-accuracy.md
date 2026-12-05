# AI-17 trigger accuracy

AI-17 measures whether a target-specific AI-14 trigger description selects the right seed
requests. It classifies each `test` prompt as a positive (load this skill) and each
`should_not_trigger` prompt as a negative. The LLM sees one candidate description and one request;
it never receives the expected label. Results are reported per seed skill and target platform.

## Description input

The immutable seed release contains ten skills and 140 prompts, but only some skills have a
SkillSpec. Supply the actual AI-14 description for every target listed by every skill; do not
substitute the seed summary or invent trigger text. The JSON file is tied to the release:

```json
{
  "dataset": "skillforge-seed-benchmark",
  "version": "1.0.0",
  "dataset_sha256": "67bb9b8cb14183181ce8a80a260626e3006a5508a22e5a7523cb464b46b8b605",
  "profiles": [
    {
      "skill": "ai-engineer",
      "target": "claude",
      "description": "The exact Claude trigger description produced by AI-14."
    },
    {
      "skill": "ai-engineer",
      "target": "codex",
      "description": "The exact Codex trigger description produced by AI-14."
    }
  ]
}
```

The profiles file must contain exactly one entry per skill/target pair. Descriptions may not exceed
the target's configured description limit. The evaluator records the file hash and each description
hash, so a report can be tied to the exact input. See
[profiles.schema.json](../../evaluation/trigger/profiles.schema.json) for the input shape.

## Run

```powershell
cd ai
.\.venv\Scripts\python.exe -m evaluation.trigger check-data --profiles .\evaluation\trigger\profiles\seed-1.0.0.json
.\.venv\Scripts\python.exe -m evaluation.trigger run --profiles .\evaluation\trigger\profiles\seed-1.0.0.json --live --max-cost 1.00 --concurrency 1 --out .\evaluation\trigger\reports\e18-ai17-trigger-accuracy
```

The default release is the immutable seed `1.0.0`. `check-data` verifies its manifest and profile
coverage. `run` prints the planned call count before any provider call. Real calls require
`--live` and a configured provider. `--max-cost` defaults to USD 1.00 and stops new model calls
once recorded spend reaches the cap. Keep concurrency at 1: a request already in flight can finish
after the cap is reached, so one call may take the total slightly over the limit. Fake runs are
smoke tests only, not evaluation evidence.
Outputs (`report.json`, `report.md`, `predictions.jsonl`) are written to a timestamped,
git-ignored `evaluation/trigger/runs/` folder unless `--out` is specified; existing output folders
are never overwritten. For a tracked E18 run, pass a new path under
`evaluation/trigger/reports/` with `--out`.

## Metrics and interpretation

Each skill/target and the overall report contain true/false positives and negatives, accuracy,
precision, recall, specificity, near-miss false-positive rate, completed count, and stable error
counts. Failed classifier calls are not treated as negative decisions and are excluded from
confusion-matrix denominators. The report status distinguishes `completed`,
`completed_with_errors`, and `failed`.

No pass/fail threshold is defined for AI-17. This report is a measurement, not a quality gate.
The classifier prompt version and model, benchmark version and hash, profiles hash, per-description
hashes, and usage are recorded. Prediction records contain prompt IDs and labels only, not prompt
text, descriptions, or model rationale.

This evaluates an LLM's decision from the supplied trigger description; it does not claim to
reproduce Claude/Codex native skill-selection internals.
