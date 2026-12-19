# AI-17 trigger profiles

Input files for AI-17 (trigger accuracy, E18). Shape:
`evaluation/trigger/profiles.schema.json` (on the AI-17 branch). No model call made these files.

| File | sha256 (bytes) | What |
|---|---|---|
| `e15-descriptions.json` | `09675472d917d6258499ede7d377f04b39b1b2ba175a60441d8fa740d44831d8` | A byte-for-byte copy of `descriptions.json` from E15's seed run |
| `seed-1.0.0.json` | `3569eb6e10f9c413c52286db04029146aa14f82a8df2ba526a05b3b04be9840b` | The 19 seed 1.0.0 skill/target pairs, built from the file above |

Both files are `-text` in `ai/.gitattributes`: AI-17 records the profiles file's byte hash, so a
CRLF checkout must not change it.

## Provenance

- **Source run:** E15 `E15:architect-seed-2026-11-29`: `python -m evaluation.architect run --set
  seed --writers --live` on 2026-11-29 (run folder `20261129T230704Z`), at commit ab90f19.
  The run used Sonnet 5.5, `architect/generate-cited` v1, `architect/repair-cited` v1,
  `writers/references` v1 and `writers/triggers` v1, with `SKILLFORGE_RETRIEVER=fake` (passages.yaml
  1.1.0). Every skill's clear request `<skill>/req-1` of seed 1.0.0 went through the same path.
- **Tie to the tracked run:** the run folder's raw `predictions.jsonl` has sha256
  `b5427d28007827d8c55479410a77dcc34da5f6c29fb45ffbb4f615936a78aad3`, which is E15's
  `tracked_run.source_sha256` in `evaluation/experiments.yaml`. Its `descriptions.json` had
  sha256 `09675472…31d8` before and after the copy (checked 2026-12-05).
- **No new run.** E15 was run before AI-17 existed, so its descriptions could not have been tuned
  to the trigger prompts. A second run would have been a second draw.
- **No leakage.** The seed path reads `requests.jsonl` only, and the trigger writer sees the spec's
  name, title, summary, `use_when` and `avoid_when`. No file the run feeds the model shares a word
  6-gram with the 140 prompts in `prompts.jsonl`, and none contains a prompt verbatim. The
  descriptions themselves share no 6-gram with them either.

## How `seed-1.0.0.json` was built

`dataset`, `version` and `dataset_sha256` come from `benchmarks/seed/releases/1.0.0/manifest.json`.
There is one entry per (skill, target) listed in `skills.jsonl`, in that file's order, with the
text copied unchanged from `by_target`. None of the 19 is a `draft_description` fallback.
AI-17's `load_profiles` (c06194e) accepts the file.

- **Left out:** `explain-medical-results` / `codex`. The Architect's spec targeted claude and codex,
  but the release lists only `claude` for this skill, and AI-17 requires exactly the release's
  pairs. Its text is the same as the claude entry anyway.
- **Limitation:** claude and codex get identical text for every skill. The trigger writer makes
  one call per spec and uses it for every target (`core/agents/writers/triggers.py`), so AI-17's
  per-target split does not compare different descriptions.
