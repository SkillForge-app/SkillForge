# Ratings → optimizer priorities (contract A5, for AI-23)

Owner: Track A (AI Lead). This page is AI-24, *learning from user ratings and feedback*. **Done when: ratings feed optimizer priorities.** The code lives in `ai/core/feedback/`, a Track A folder.
- **Status:** draft **0.1**, 30 Nov 2026. Its inputs come from two things that do not exist yet: DE-12 (analytics events, a proposal only) and BE-12 (ratings endpoints, not started). Everything below runs offline on fake data.
- **A5 = B4.** Track B's B4 (*optimizer input format for ratings priorities, agree with A5*) is this same file. It is agreed when Yousef (AI-23) approves the pull request.
- **Changes:** need a pull request that both the Track A and Track B leads approve. A change to the input side also needs DE and BE, because they own the events and the ratings.
- **Testing:** the fake ratings are in `tests/fixtures/feedback/`. The fake priorities file for AI-23 is [`examples/optimizer-priorities/priorities.json`](../../examples/optimizer-priorities/priorities.json); a test fails if it no longer matches the code.

```sh
# from ai/: fake ratings in, priorities out (no model calls, no network)
python -m core.feedback priorities \
    --ratings tests/fixtures/feedback/ratings.jsonl \
    --requests tests/fixtures/feedback/requests.jsonl \
    --as-of 2026-11-30T00:00:00Z --out examples/optimizer-priorities/priorities.json
python -m core.feedback priorities ... --out FILE --check   # exit 1 if FILE is out of date
python -m core.feedback export-schema --check               # priorities.schema.json is current
```

```python
from core.feedback import load_events, load_requests, compute_priorities, render_priorities

result = compute_priorities(load_events(ratings), load_requests(requests), as_of=as_of)
result.priorities[0]    # skill, version, area, fields, score, reason, evidence
```

## Input

Two JSONL files, one JSON object per line.

**1. Rating events.** These are DE-12 `skill_rated` rows (proposal v4), exactly as `analytics.events` would hold them. The models are `RatingEvent` and `RatingProperties` in `core/feedback/types.py`.

| Field | Rule |
|---|---|
| `event_id` | uuid. A repeat with the same content is dropped and counted; a repeat with other content is an error. |
| `event_name`, `schema_version` | `"skill_rated"`, `1` |
| `occurred_at` | time with a zone (stored as UTC); `received_at` is optional |
| `producer`, `source`, `platform` | DE-12's closed lists; `platform` is `claude_code` or `codex` |
| `actor_key` | DE-12's anonymous key, or null |
| `properties.request_id` | uuid |
| `properties.rating` | a whole number from 1 to 5 (`3.0`, `"3"` and `true` are refused) |
| `properties.feedback_categories` | **proposed, not in DE-12 v4:** an optional list from the closed list below, each category at most once |

No other property is accepted. DE-12's list of property names that usually carry personal data or text (`comment`, `text`, `url`, `email`, `prompt`, ...) is refused with its own message. Load errors name the file, the line and the field, never the value.

**2. Request links.** These say which skill version a request produced: `{"request_id": uuid, "skill": "<SkillSpec skill.name>", "version": "<SkillSpec skill.version>"}`. DE-12 has no such link (its rating is per `request_id`). Backend would export it from `design_runs.spec_version_id → spec_versions` (see the open questions). A request linked to two versions is an error.

## Feedback categories and what they point at

Each category points at one area. The areas are the optimizer's variables from the specification (§9, *Automatic Skill Optimization*), and each area lists the SkillSpec v0.2 fields (contract B1) to change first. `[]` means every item of a list; a test checks that every path is a real SkillSpec field. The map is in `core/feedback/priorities.yaml` and is part of this contract.

| Category | Area | SkillSpec fields |
|---|---|---|
| `did_not_trigger`, `triggered_when_not_needed` | `trigger_wording` | `skill.summary`, `triggers.use_when`, `triggers.avoid_when` |
| `steps_unclear`, `steps_missing` | `procedure_detail` | `procedures[].steps` |
| `facts_wrong_or_outdated`, `knowledge_missing` | `knowledge_depth` | `knowledge.references`, `sources` |
| `unsafe_or_overreaching`, `too_restrictive` | `guardrail_strength` | `guardrails[].rule`, `guardrails[].severity` |
| `output_format_wrong` | `output_structure` | `outputs[].template`, `outputs[].sections` |
| `needs_examples` | `examples` | none: §9 names no field |
| `too_broad`, `too_narrow` | `granularity` | none: a split or merge of skills |
| a rating of 1 or 2 that names no category | `unspecified` | none: run the benchmark failure analysis |

## Output: `priorities.json`

The JSON Schema is `core/feedback/priorities.schema.json` (`urn:skillforge:optimizer-priorities:0.1`, JSON Schema 2020-12), exported from `PrioritiesFile`.

| Key | Meaning |
|---|---|
| `format_version` | `"0.1"` |
| `as_of` | The time the caller gave; ages are measured from it. The clock is never read, so the same inputs always give the same file. |
| `settings_version` | `version` of `priorities.yaml` |
| `inputs` | `ratings_sha256` and `requests_sha256` (sha256 of the distinct records, canonical and sorted, so the order of the file does not matter); counts `events_read`, `events_used`, `duplicates_dropped`, `after_as_of`, `unmatched_requests`, `superseded_by_same_actor` |
| `skills[]` | One row per skill version: `ratings_n`, `mean_rating`, `rating_counts` (`"1"` to `"5"`), `by_platform` (counts only, informational: see [Platforms](#platforms-one-priority-list-for-both)), `priority` (overall dissatisfaction, 0 to 1), `insufficient_evidence` |
| `priorities[]` | One row per skill version and area, ranked, with the ratings of every platform merged: see below |

A row of `priorities[]`, from the fake file:

```json
{
  "rank": 1,
  "skill": "ai-engineer",
  "version": "1.0",
  "area": "procedure_detail",
  "fields": ["procedures[].steps"],
  "score": 0.237147,
  "reason": "4 of 8 ratings named steps_missing, steps_unclear (mean 1.8)",
  "evidence": {
    "ratings_n": 8, "flagged_n": 4, "flagged_weight": 0.468814, "low_ratings_n": 4,
    "categories": {"steps_missing": 3, "steps_unclear": 2},
    "latest_occurred_at": "2026-11-26T17:30:00Z"
  },
  "insufficient_evidence": false
}
```

- **Order.** Rows with enough evidence come first, then by `score` (highest first), then by skill, version and area, so ties are stable. `rank` runs from 1. A row exists only when at least one rating points at that area.
- **`score`** runs from 0 to 1 and is rounded to 6 decimals. It is comparable across skills, because it is a weighted share of the ratings, not a count.
- **`reason`** is a fixed template built from the evidence, never from user text.

## Platforms: one priority list for both

**Priorities are platform-agnostic on purpose.** A row of `priorities[]` merges the ratings from Claude Code and Codex for that skill version and area. There is no per-platform row.
- **Why:** the optimizer (AI-23) mutates the SkillSpec, and the SkillSpec is platform-independent. The specification's key principle (§17) is "Keep SkillSpec independent of any model or vendor": platforms are compilation targets. A row that said "fix this for Codex only" would name a change the SkillSpec cannot express.
- **Platform-specific problems belong to the compilers,** not to the optimizer. Packaging and format are BE-09's (one package per platform in `spec.targets`), and wording per platform is AI-15's.
- **`by_platform` is informational.** In `skills[]` it counts how many of the used ratings came from each platform. No score, rank or `insufficient_evidence` flag uses it. It is there so a reader can see whether one platform dominates a skill's ratings.
- **Tested:** `tests/feedback/test_priorities.py::test_ratings_from_both_platforms_land_in_one_row`. A Claude Code rating and a Codex rating of one skill version give one row, and moving every rating to one platform leaves `priorities[]` unchanged.
- **Future option: per-platform priorities.** If real ratings show the platforms diverge (for example, a skill rated well on one and badly on the other in the same area), rows can get an optional `platform` field. That is an additive, **minor** version of `format_version`: a row without `platform` keeps today's meaning, all platforms merged. Not before the ratings show it.

## Scoring

All numbers are in `priorities.yaml`. They are **not tuned**: no real ratings exist yet.

- **Selection.** Events after `as_of` are left out. Events whose request has no link are left out. When the same `actor_key` rated the same skill version more than once, only the latest rating counts (BE-12: *one rating per user per version*). Every rule that leaves an event out is counted in `inputs`.
- **Recency.** `w = 0.5 ** (age_days / half_life_days)`, with `half_life_days: 30`.
- **Dissatisfaction.** `d = (5 - rating) / 4`, so 1 → 1.0 and 5 → 0.0.
- **Area score.** Each rating contributes `w × severity × max(d, floor)` to an area it names. When it names two categories of the same area, the higher severity is used. A rating that names no category contributes `w × d` to `unspecified`, and only if the rating is at most `unspecified_max_rating: 2`. Then:
  `score = Σ contributions / Σ w × n_eff / (n_eff + prior_strength)`, with `n_eff = Σ w` and `prior_strength: 3`.
  `floor: 0.25` means a category named on a 5-star rating still counts a little. The last factor lowers the score of versions with few or old ratings.
- **Overall skill `priority`.** The same formula with `d` alone.
- **`insufficient_evidence`.** True when a skill version has fewer than `min_ratings: 5` ratings. Its rows are ranked last, and their `reason` says not to act on them yet.

## How AI-23 should use it

1. Read `priorities.json` and validate it against `priorities.schema.json` (or `PrioritiesFile.model_validate_json`). Refuse a `format_version` you don't know.
2. Skip rows with `insufficient_evidence: true`.
3. Work from rank 1 down. Optimize the skill **version** of the row; a newer version may already have its own rows.
4. A row's `fields` say which SkillSpec fields to mutate first. The optimizer may change others too, but it should start with these. The other rows of the same skill version are a secondary order.
5. Treat each row as a change to the SkillSpec, for every target platform. Do not split a row by platform: `by_platform` is for reading, not for optimizing (see [Platforms](#platforms-one-priority-list-for-both)).
6. `examples`, `granularity` and `unspecified` name no field. For these, fall back to the benchmark failure analysis (AI-16), with the area as a hint.
7. Ratings say *where* to look, not whether a change is better. A new version must still beat the old one on the same benchmark (the AI-23 done-when).
8. Record `as_of`, `settings_version` and both `inputs.*_sha256` with each optimizer run. That makes the run reproducible from stored data (DE-16).

## What stays future work until DE-12 and BE-12 exist

- **`feedback_categories`.** This is a proposed optional, additive property of DE-12's `skill_rated`. A closed list fits DE-12's rule that no payload carries text. It also needs FE-16 (category choices in the rating form) and BE-12 (storing them). Until then, real ratings carry only `rating`, so every low rating lands in `unspecified`. Free-text feedback stays at Backend; AI-24 never reads it.
- **Request links.** Backend must export `request_id → (skill.name, skill.version)`. Backend's `spec_versions.version_number` is an integer, so the mapping to SkillSpec's `"1.0"` is open. So is whether DE-12's `request_id` is `design_runs.id`.
- **What a rating is of.** DE-12 open question 5 asks whether a rating is of one request or of a skill version. This contract assumes the request, resolved to its version through the link.
- **`actor_key`.** The latest-per-actor rule needs BE-12 to confirm that one actor has one key (DE-12 Backend question 2).
- **The real reader.** Today the input is JSONL files. When `analytics.events` exists, a reader selects `event_name = 'skill_rated'` rows into the same `RatingEvent` model. The scoring does not change.
- **Per-platform priorities.** Only if real ratings show the platforms diverge; see [Platforms](#platforms-one-priority-list-for-both).
- **Tuning.** `half_life_days`, `prior_strength`, `floor`, `min_ratings` and the severities are guesses. They get re-tuned on the first real ratings, with a new `settings_version`.
- **Process.** The repository's contract table (`.github/CONTRIBUTING.md`) does not list A5 yet.
