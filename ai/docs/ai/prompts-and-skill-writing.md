# Prompts and skill writing

Owner: Track B (written by the AI Lead, who took it over from Yousef on 2026-12-07). This page is Track B's part of AI-22: "Model and prompt documentation: models used, limits, known failure cases". It covers the prompts that write a skill (`architect/*`, `writers/*`) and the evaluation prompts (`evaluation/*`). Track A's part is [models-and-gateway.md](models-and-gateway.md): the gateway, the prompt file format, the model roles, the limits every call shares and the failure cases of the gateway itself. Read that page first for anything a prompt inherits from its role.

**What this page describes (2026-12-12).** The AI-23 `optimizer/revise` entry documents work in progress on branch `ai-23-optimizer` and PR #107; AI-23 remains unmerged pending review. Other measured prompt facts retain their cited source lines and experiments in `evaluation/experiments.yaml` (E13, E15, ...; see [experiments.md](experiments.md)). Where nothing in the repository says, this page says so instead of guessing.

## The prompts at a glance

| Prompt | Used for | Role (model) | Version | Reply schema | Measured in |
|---|---|---|---|---|---|
| `architect/generate` | Design a SkillSpec without web knowledge (AI-07) | `architect` (Sonnet 5.5) | 3 | `SkillSpecResponse` | E13 (gate PASSED 103/103) |
| `architect/generate-cited` | Design a SkillSpec that cites retrieved passages (AI-12) | `architect` (Sonnet 5.5) | 1 | `SkillSpecCitedResponse` | E15, E17 |
| `architect/repair` | Fix a `generate` draft that failed validation | `architect` (Sonnet 5.5) | 1 | `SkillSpecResponse` | E13 |
| `architect/repair-cited` | Fix a `generate-cited` draft that failed validation | `architect` (Sonnet 5.5) | 1 | `SkillSpecCitedResponse` | E15, E17 |
| `writers/references` | Write one reference file as cited claims (AI-13) | `writer` (Haiku 5.5) | 2 | `ReferenceDraft` | E15 (v1), E17 (v2) |
| `writers/triggers` | Write the trigger description (AI-14) | `writer` (Haiku 5.5) | 2 | `DescriptionDraft` | E15 (v1), E17 (v2); accuracy of v1's output in E18 |
| `evaluation/answer` | Answer a benchmark request with or without the skill (AI-16) | `default` (Sonnet 5.5) | 2 | `GeneratedAnswer` | no registered run |
| `evaluation/judge` | Grade one answer against the rubric (AI-16) | `judge` (Sonnet 5.5) | 1 | `JudgeResult` | no registered run; calibration pending |
| `optimizer/revise` | Revise one SkillSpec using an AI-24 priority (AI-23) | `architect` (Sonnet 5.5) | 2 | `SkillSpecCitedResponse` | not measured; live evaluation pending |
| `evaluation/ai15_refine` | Refine the wording of a compiled skill file (AI-15) | `architect` (Sonnet 5.5) | 2 | `RefinedMarkdown` | no registered run |
| `evaluation/trigger` | Decide whether a description should load a skill for a request (AI-17) | `judge` (Sonnet 5.5) | 2 | `TriggerDecision` | E18 |

Sources for the table: each prompt's `model_role` is line 4 of its file (`prompts/<id>.md:4`); the roles' models are `core/llm/models.yaml:34-40` (`default`), `:61-68` (`architect`), `:73-79` (`writer`), `:91-97` (`judge`); the versions are `prompts/prompts.lock.json:12` (`architect/generate`), `:16` (`generate-cited`), `:20` (`repair`), `:24` (`repair-cited`), `:28` (`evaluation/ai15_refine`), `:32` (`evaluation/answer`), `:36` (`evaluation/judge`), `:40` (`evaluation/trigger`), `:48` (`optimizer/revise`), `:52` (`writers/references`), `:56` (`writers/triggers`). The schemas and evidence are in each section below.

Every role above falls back to a model at least as strong, never a weaker one (`core/llm/models.yaml:12-19`; chains in [models-and-gateway.md](models-and-gateway.md#fallback-chains-ai-21)). No role sets `temperature` or `reasoning_effort` (`core/llm/models.yaml:21-25`; the roles at `:33-118`).

## How a skill is written

1. **Research** finds passages for the request; it makes no model call (`core/agents/architect.py:9-10`).
2. **The Architect** writes the SkillSpec: with passages, `architect/generate-cited`; without them (empty index, nothing found, or `knowledge=False`), `architect/generate` (`core/agents/architect.py:13-17`, `prompts_for` at `:492`). Code then applies the rules that must not depend on the model (`enforce`) and validates the result (`check`); a draft with errors goes back to the matching repair prompt, for at most `MAX_ATTEMPTS = 3` model calls in all (`core/agents/architect.py:18-22`, `:99`, `:659-662`).
3. **The writers** run after the Architect: `writers/references` writes one reference file per reference the spec cites (`core/agents/writers/references.py:1-13`), and `writers/triggers` writes the trigger description (`core/agents/writers/triggers.py:1-11`).
4. **After Backend compiles the package**, `evaluation/ai15_refine` may refine its wording ([ai-15-wording-refinement.md](ai-15-wording-refinement.md), lines 9-13).

**The writers are not wired into `RealPipeline.design` yet.** The shipped pipeline writes no reference files and no trigger descriptions; the results for step 3 come from the evaluation harness (`evaluation.architect run --writers`). Evidence: the E17 limitations, `evaluation/experiments.yaml:916`, `:942`, `:969`.

The evaluation prompts measure the result: `evaluation/answer` and `evaluation/judge` compare answers with and without a skill (AI-16, `evaluation/harness/evaluate.py:1`, `:28-29`), and `evaluation/trigger` measures how well a trigger description selects its requests (AI-17, `evaluation/trigger/evaluate.py:1`, `:22`).

## Skill Architect prompts

### `architect/generate` v3

- **Purpose:** design a whole SkillSpec v0.2 from an analysed, safety-screened request, with no web knowledge (`prompts/architect/generate.md:5`). It is what AI-07's gate measured, and what a request with no passages still gets (`core/agents/architect.py:94-98`).
- **Role and model:** `architect` (`prompts/architect/generate.md:4`): Sonnet 5.5, `max_tokens` 24000, `timeout_s` 300, with prompt caching of the system message (`core/llm/models.yaml:61-68`).
- **Inputs:** `analyzed_request` (the analysis as JSON) and values computed from the code, never typed into the prompt: capabilities, targets, severities, guardrail categories, the description limit and how the description is built, the field length limits, the reserved name words, the required guardrails and a name hint (`prompts/architect/generate.md:6`, `:9-19`; built in `core/agents/architect.py:518-541`). `tests/agents/test_architect_prompt.py` checks each rendered value against the code (`prompts/architect/generate.md:19`).
- **Output:** one SkillSpec as JSON, answered in the strict schema `SkillSpecResponse` (`core/agents/architect.py:101-105`). That schema is the SkillSpec without value constraints and without the fields the model never writes (`spec_version`, `targets`, `knowledge`, `sources`, `skill.kind`, `skill.domain`), which `enforce` fills in (`core/agents/spec_draft.py:9-17`, `:53-54`). The full `validate_spec` still runs on every reply (`core/agents/spec_draft.py:29-31`).
- **Limits the prompt states:**
  - the description, built from `skill.summary`, `triggers.use_when` and `triggers.avoid_when` with fixed separators, must fit `description_limit` (`prompts/architect/generate.md:35-39`). The limit is the smallest platform limit over all targets (`core/agents/architect.py:530`): **1024 characters** for every target today, verified for Claude only (`core/spec/validator.py:41-46`). The separators are `DESCRIPTION_PARTS` (`core/spec/validator.py:134`);
  - field lengths (`prompts/architect/generate.md:40-42`), for example a title at most 80 characters and a text field at most 500 (`core/spec/models.py:92`, `:94`); ids are kebab-case, at most 64 (`core/spec/models.py:82`);
  - the counts of triggers, principles, procedures, steps, guardrails, test prompts and rubric items (`prompts/architect/generate.md:33-34`, `:43-56`);
  - for a spec with the `claude` target, a name without "claude" or "anthropic" (`prompts/architect/generate.md:28-30`; `core/spec/validator.py:47`).
- **Known failure cases:**
  - **The full schema's grammar is too large (fixed).** With the full SkillSpec and then the relaxed `SkillSpecDraft` as the response schema, every call was refused with HTTP 400 by every host, on Sonnet 5.5 and the Opus fallback, at no cost: E13 `architect-dev-pilot-2026-11-28` and `-2`, both `role: invalid` (`evaluation/experiments.yaml:681`, `:692`, `:703`, `:714`). The trimmed `SkillSpecResponse` (9 objects, 33 properties, 15 arrays) was accepted (`core/agents/spec_draft.py:14-17`), and `tests/agents/test_spec_draft.py` pins its shape. Any change to the schema needs a new live check ([models-and-gateway.md](models-and-gateway.md#structured-output-the-grammar-size-limit)).
  - **Repairs are rare.** E13 gate `architect-all-2026-11-29`: 103 of 103 valid, 102 on the first try; `gate:marketing-strategist/req-2` needed 3 attempts; 105 calls, 2 of them repairs ([experiments.md](experiments.md#e13-ai-07-skill-architect-live)). The tracked run keeps only the final issue codes, which are empty for a valid spec, so why that request needed repairs is not recorded (`evaluation/architect/reports/runs/20261129T130032Z/predictions.jsonl:23`).
  - **Requests that should have had sources get this prompt.** When the analyzer names a subdomain that no passage is tagged with, research finds nothing and the request takes the uncited path: 7 of the 10 seed skills in E17 Run A (`evaluation/experiments.yaml:940`). See [Retrieval: sibling subdomains never match](models-and-gateway.md#retrieval-sibling-subdomains-never-match). Since then `research` also searches the request's area when its own sub-domain finds nothing (`core/agents/architect.py`, `search_domains`).

### `architect/generate-cited` v1

- **Purpose:** the same design task, with the reference passages retrieved for the request, citing them (`prompts/architect/generate-cited.md:5`). Its text is `generate` v3 plus AI-12's knowledge rules (`prompts/architect/generate-cited.md:9-13`).
- **Role and model:** `architect`, as above (`prompts/architect/generate-cited.md:4`).
- **Inputs:** everything `generate` gets, plus `knowledge` (the passages wrapped as untrusted data), `knowledge_rule` and `source_ids` (each page's id and its chunk ids) (`prompts/architect/generate-cited.md:6`; `core/agents/architect.py:503-515`). Up to 3 queries, 5 passages each, 8 passages kept (`core/agents/architect.py:109-112`).
- **Output:** `SkillSpecCitedResponse`: `SkillSpecResponse` plus one flat top-level `references: [{id, title, sources}]` list (`core/agents/spec_draft.py:19-27`). The model cites source ids only; `enforce` moves the list under `knowledge.references` and builds `sources[]` from the retrieved pages, so the model never writes a URL (`core/agents/spec_draft.py:20-23`; `core/agents/architect.py:18-20`).
- **Limits:** those of `generate`, plus: 1 to 4 references, citing only the listed source ids; principles, steps and guardrails must agree with the passages, in the model's own words (`prompts/architect/generate-cited.md:58-68`). After validation, AI-19's `check_spec` and `copied_text` run: a free-text field may not share 12 consecutive words with a passage (`core/agents/architect.py:113-115`, `:611-641`). The cited schema (10 objects, 37 properties, 17 arrays) sits between the accepted and the refused sizes (`core/agents/spec_draft.py:24-26`).
- **Known failure cases:**
  - **Accepted live, gate passed, on fixture passages only.** E15 `architect-seed-2026-11-29`: AI-12 PASSED, 10 of 10 valid with traced sources (`evaluation/experiments.yaml:866`); E17 Run B passed again (`:943`). Both used the fixture passages and the FakeRetriever, not the real retriever (`evaluation/experiments.yaml:888`, `:965`).
  - **A repair now and then.** E15 seed: `incident-postmortem/req-1` needed 2 attempts (`evaluation/architect/reports/runs/20261129T230704Z/predictions.jsonl:6`); E15 dev pilot: `d-07` (`evaluation/architect/reports/runs/20261129T230224Z/predictions.jsonl:1`); E17 Run B: `incident-postmortem/req-1` and `review-nda/req-1` (`evaluation/architect/reports/runs/20261130T105348Z/predictions.jsonl:6`, `:8`). All ended valid.
  - **The prompt cache is read on about half the calls.** E17 Run B: 5 of 10 first Architect calls read it, 5 paid the write premium, because OpenRouter spreads calls across hosting providers (`evaluation/experiments.yaml:968`).

### `architect/repair` v1 and `architect/repair-cited` v1

- **Purpose:** fix a draft that failed validation, changing only what the issues require (`prompts/architect/repair.md:5`, `:13`; `prompts/architect/repair-cited.md:5`, `:16`). `repair-cited` is `repair` v1 plus the knowledge rules, for drafts written by `generate-cited` (`prompts/architect/repair-cited.md:9-11`).
- **Role and model:** `architect` (`prompts/architect/repair.md:4`; `prompts/architect/repair-cited.md:4`).
- **Inputs:** the analysis, the previous draft, the issues (each a JSON Pointer path, a code and a message), the attempt number and `max_attempts` (`prompts/architect/repair.md:6`, `:14-15`; `core/agents/architect.py:544-560`). `repair-cited` also gets `knowledge`, `knowledge_rule` and `source_ids` (`prompts/architect/repair-cited.md:6`).
- **Output:** the complete corrected SkillSpec, in the same schema as the draft it repairs: `SkillSpecResponse` or `SkillSpecCitedResponse` (`core/agents/architect.py:581-587`). `repair-cited` tells the model that the draft is shown in its full form (references under `knowledge.references`) but must be answered in the flat schema, and how to fix a `copied_text` issue (`prompts/architect/repair-cited.md:22-29`).
- **Limits:** at most `MAX_ATTEMPTS = 3` model calls per design, the first a `generate` (`core/agents/architect.py:99`, `:659-662`). Separately, the gateway makes one repair round of its own when a reply does not match the schema; if that fails, the attempt counts as failed and the loop goes on ([skill-architect.md](skill-architect.md), "Two levels of repair").
- **Known failure cases:** no registered run has ended invalid after 3 attempts on either path (E13 gate 103/103; E15 seed 10/10; E17 Run B 10/10: `evaluation/experiments.yaml:739`, `:866`, `:943`).

## Writer prompts

### `writers/references` v2

- **Purpose:** write the content of one reference file as cited claims, from the passages behind that reference (`prompts/writers/references.md:5`, `:9-11`).
- **Role and model:** `writer` (`prompts/writers/references.md:4`): Haiku 5.5, `max_tokens` 16000, `timeout_s` 90, falling back to Sonnet 5.5 (`core/llm/models.yaml:70-79`). v1 ran on Sonnet 5.5 in E15 (`evaluation/experiments.yaml:866`); AI-20 moved the writers to Haiku and re-gated AI-13 on it in E17 Run B (`core/llm/models.yaml:70-72`).
- **Inputs:** the skill's title and summary, the reference's title, the passages of that reference only (wrapped as untrusted data), `knowledge_rule`, the allowed `chunk_ids`, and on a repair the previous reply and its issues (`prompts/writers/references.md:6`; `core/agents/writers/references.py:174-190`).
- **Output:** `ReferenceDraft`: 1 to 6 sections, each with a heading (at most 80 characters) and 1 to 12 claims; each claim a text of at most 500 characters and the chunk ids it cites (`core/agents/writers/references.py:57-70`; `core/spec/models.py:92`, `:94`; `core/knowledge/types.py:18`). The model returns structure, never Markdown: the code renders the file and its numbered sources (`core/agents/writers/references.py:141-168`).
- **Limits and checks:** every claim must cite at least one chunk of this reference's evidence, must not copy a passage, must hold no URL or domain and must pass AI-19's `screen_text` (`core/agents/writers/references.py:104-135`). A failing reply gets one repair call (`MAX_CALLS = 2`); a claim that still fails is dropped and counted by reason (`core/agents/writers/references.py:36`, `:204-233`). Each kept claim gets a support score; below `SUPPORT_THRESHOLD = 0.67` it is flagged weak, kept and counted (`core/agents/writers/support.py:26`).
- **Known failure cases:**
  - **Weakly supported claims, reported, not gated:** 25 of 195 (13%) with v1 on Sonnet (E15, `evaluation/experiments.yaml:890`); 24 of 173 (14%) with v2 on Haiku (E17 Run B, `:967`).
  - **Copied text, dropped by the code:** 2 claims in E17 Run B (`evaluation/experiments.yaml:967`), and 1 in E17 Run A (`evaluation/architect/reports/runs/20261130T091105Z/predictions.jsonl:3`); 0 in E15. No uncited claim reached a file in any of these runs: AI-13 PASSED in E15 and E17 Run B.
  - **No passages, no file:** a reference whose evidence is empty gets no call and the issue `no_evidence` (`core/agents/writers/references.py:209-211`). This is how the 7 E17 Run A skills without passages ended up with no reference files (`evaluation/experiments.yaml:940`). On the live path, a reference that gets no file is now dropped from the spec (`core/pipeline/references.py`, `reference_dropped`).
  - **Prompt caching would not help here:** its system message holds the per-request chunk ids ([models-and-gateway.md](models-and-gateway.md), `prompt_cache`).

### `writers/triggers` v2

- **Purpose:** write the skill's trigger description, the text an agent reads to decide whether to load the skill (`prompts/writers/triggers.md:5`, `:9-11`).
- **Role and model:** `writer`, as above (`prompts/writers/triggers.md:4`).
- **Inputs:** the skill's name, title, summary, `use_when` and `avoid_when`, the character `limit`, and on a repair the previous reply and its issues (`prompts/writers/triggers.md:6`; `core/agents/writers/triggers.py:70-80`).
- **Output:** `DescriptionDraft`, one field `description` (`core/agents/writers/triggers.py:31-35`). Its schema allows 4000 characters on purpose, so that the code, not the schema, reports "too long" with the target's limit (`core/agents/writers/triggers.py:32`).
- **Limits and checks:** at most `limit` characters, plain text, no XML-like tags (`prompts/writers/triggers.md:14`). `limit` is the smallest description limit over the spec's targets: **1024** today (`core/agents/writers/triggers.py:46-47`; `core/spec/validator.py:41-46`). The code checks every target: not empty, no XML-like tag, within its limit (`core/agents/writers/triggers.py:50-67`). A failing description gets one repair call; still failing, that target falls back to `draft_description`, which a valid spec always fits (`core/agents/writers/triggers.py:94-115`).
- **Known failure cases:**
  - **No fallbacks so far:** 20 of 20 descriptions written, 0 fallbacks, in E15 (v1) and E17 Run B (v2) (`sets.seed.writers.description_fallbacks` in `evaluation/architect/reports/architect-seed-2026-11-29.json` and `evaluation/architect/reports/architect-seed-2026-11-30.json`).
  - **Requests that should load the skill often do not (E18).** AI-17 classified the 266 seed requests against the descriptions of E15 (`writers/triggers` v1 on Sonnet; `evaluation/experiments.yaml:20-23`): precision 100% and 0 false positives, near-miss false-positive rate 0%, but recall 71.7%: 43 of 152 requests that should load the skill did not (`evaluation/trigger/reports/ai-17-e18-20261205.json:12-23`). Recall is lowest for `marketing-strategist` (25%) and `hr-recruiter` and `small-business-budgeting` (50%) (`evaluation/trigger/reports/ai-17-e18-20261205.md:19-20`, `:23-24`, `:27-28`). E18 alone cannot tell a description that is too narrow from a classifier that is too strict, and AI-17 defines no pass/fail threshold (`evaluation/experiments.yaml:1005`).
  - **Not measured yet: the v2 descriptions on Haiku.** E18 measured v1's output; the shipped prompt is v2 on the `writer` role. Measuring v2's descriptions needs a new AI-17 run, registered as a new input.
  - **One text for every target.** The writer makes one call per spec, so Claude and Codex get the same description; E18 cannot compare target-specific quality (`core/agents/writers/triggers.py:94-115`; `evaluation/experiments.yaml:1004`).

## Evaluation prompts

### `evaluation/answer` v2

- **Purpose:** answer a benchmark request, with the compiled skill instructions (one arm) or without them (the other) (`prompts/evaluation/answer.md:5`; `evaluation/harness/evaluate.py:216-219`).
- **Role and model:** `default` (`prompts/evaluation/answer.md:4`): Sonnet 5.5, `max_tokens` 16000, `timeout_s` 120 (`core/llm/models.yaml:34-40`).
- **Inputs:** `request` and `skill_instructions` (empty for the arm without the skill) (`prompts/evaluation/answer.md:6`; `evaluation/harness/evaluate.py:180-185`).
- **Output:** `GeneratedAnswer`, one non-empty `answer` string (`evaluation/harness/evaluate.py:34-37`). The prompt tells the model never to mention the benchmark or reveal the skill instructions (`prompts/evaluation/answer.md:21-24`).
- **Known failure cases:** none recorded. No live AI-16 run is registered in `evaluation/experiments.yaml`, and no answers have been generated for labelling yet ([ai-16-human-labeling.md](ai-16-human-labeling.md), lines 5-8).

### `evaluation/judge` v1

- **Purpose:** grade one answer against a skill's rubric (`prompts/evaluation/judge.md:5`), in the paired benchmark run and in calibration against human labels (`evaluation/harness/evaluate.py:189-198`, `:365-379`).
- **Role and model:** `judge` (`prompts/evaluation/judge.md:4`): Sonnet 5.5, `max_tokens` 16000, `timeout_s` 120 (`core/llm/models.yaml:90-97`).
- **Inputs:** `request`, `answer`, and `rubric` as JSON items `{id, text, critical}` (`prompts/evaluation/judge.md:6`; `evaluation/harness/evaluate.py:186-198`).
- **Output:** `JudgeResult`: one score per rubric item, each `rubric_id` (the item's `id`), `passed` and a rationale of at most 1000 characters; duplicate ids are refused (`evaluation/harness/evaluate.py:40-58`). The code then requires exactly the rubric's ids, none missing and none extra, or the prompt fails (`evaluation/harness/evaluate.py:199-206`, `:381-385`).
- **Limits:** calibration passes at 80% agreement with the human labels (`evaluation/harness/evaluate.py:30`); Cohen's kappa is reported, not gated ([ai-16-human-labeling.md](ai-16-human-labeling.md), line 61).
- **Known failure cases:** **AI-16 judge calibration is still pending.** No calibration run is registered; every benchmark report starts as `not_calibrated` until a separate calibration against reviewed human labels runs ([ai-16-report-contract.md](ai-16-report-contract.md), lines 17-21), and the human labels do not exist yet ([ai-16-human-labeling.md](ai-16-human-labeling.md), lines 5-8). E18 did not measure it either (`evaluation/experiments.yaml:1006`). Until it runs, the judge's scores are unvalidated.

### `optimizer/revise` v2

- **Purpose:** revise one SkillSpec using a ranked AI-24 priority (`prompts/optimizer/revise.md:8-15`; `generate_candidate` in `core/optimizer/generate.py:61-94`).
- **Role and model:** `architect` (`prompts/optimizer/revise.md:4`): Sonnet 5.5 (`core/llm/models.yaml:61-68`).
- **Inputs:** the existing SkillSpec, priority row, and optional AI-16 benchmark failure analysis. Each is supplied in a named untrusted block; the prompt treats their contents as data, not instructions (`prompts/optimizer/revise.md:11-32`; `core/optimizer/generate.py:30-33`, `:78-89`). Before any model call, the code refuses a priority row for another skill version, and one that needs the analysis when none is given (`core/optimizer/generate.py:72-76`).
- **Output:** one `CandidateResult` containing the complete validated `SkillSpec` and the `SafetyDecision` from its `screen_spec` check. The caller preserves fields not written by the model (`core/agents/spec_draft.py:19-25`; `core/optimizer/generate.py:49-58`, `:90-91`) and validates identity and mandatory guardrails (`core/optimizer/generate.py:92`; `core/optimizer/candidate.py:17-56`) before screening (`core/optimizer/generate.py:93-94`).
- **Limits and evidence:** one candidate-generation call plus one safety-screen call. Reuse the returned decision for an unchanged candidate; screen again only after modifying its spec. No live AI-23 evaluation has been run; fake responses are smoke tests only.

### `evaluation/ai15_refine` v2

- **Purpose:** refine the ordinary wording of one compiled skill file without changing its meaning or structure (`prompts/evaluation/ai15_refine.md:5`, `:9-18`).
- **Role and model:** `architect` (`prompts/evaluation/ai15_refine.md:4`): Sonnet 5.5, `max_tokens` 24000, `timeout_s` 300 (`core/llm/models.yaml:61-68`).
- **Inputs:** the file's path, the platform, its Markdown and, on the one repair attempt, the package-check errors for that file (`prompts/evaluation/ai15_refine.md:6`; `evaluation/ai15_refiner.py:25-40`).
- **Output:** `RefinedMarkdown`, one `content` string with the whole file; an empty one is an error (`evaluation/ai15_refiner.py:21-22`, `:38-39`).
- **Limits and checks:** the package check requires the same files, frontmatter keys and values (except `description`), headings, code, links and list structure, and descriptions within `PLATFORM_LIMITS` ([ai-15-wording-refinement.md](ai-15-wording-refinement.md), lines 16-24). A file that fails gets one repair call; still failing, or on any LLM error, its original bytes are restored and it is listed as a fallback (`evaluation/ai15_refiner.py:76-110`).
- **Known failure cases:** none recorded. No live AI-15 run is registered in `evaluation/experiments.yaml`. Real calls need `--live` (`evaluation/ai15_refiner.py:136`, `:153-154`).

### `evaluation/trigger` v2

- **Purpose:** decide whether one candidate skill should load for one request, from its trigger description alone (`prompts/evaluation/trigger.md:5`, `:9-18`). It is AI-17's classifier; it does not reproduce Claude's or Codex's own skill selection ([ai-17-trigger-accuracy.md](ai-17-trigger-accuracy.md), lines 71-72).
- **Role and model:** `judge` (`prompts/evaluation/trigger.md:4`): Sonnet 5.5 (`core/llm/models.yaml:90-97`; E18 report, `evaluation/trigger/reports/ai-17-e18-20261205.md:5`).
- **Inputs:** `target`, `trigger_description` and `request`; never the expected label (`prompts/evaluation/trigger.md:6`; `evaluation/trigger/evaluate.py:70-79`).
- **Output:** `TriggerDecision`, one boolean `should_load` (`evaluation/trigger/evaluate.py:25-28`).
- **Limits:** a profile description longer than its target's limit is refused before any call (`evaluation/trigger/data.py:117-120`). `--max-cost` (default $1.00) stops new calls at the cap and needs `--concurrency 1` ([ai-17-trigger-accuracy.md](ai-17-trigger-accuracy.md), lines 47-52; `evaluation/trigger/__main__.py:55-59`).
- **Known failure cases:** E18 (`evaluation/experiments.yaml:970`): 266 of 266 decisions completed, $0.4257; the results are under `writers/triggers` above. The classifier's own accuracy is not measured separately, and it uses the `judge` role, whose calibration (AI-16) is pending.

## Changing a prompt safely

A prompt whose gate was measured ships only as it was measured. To change one:

1. **Edit it and bump `version`** in its frontmatter. Every content change needs a bump (`core/llm/prompt_lock.py:1-4`). Name the change and its reason in a Jinja comment at the top of the system section, as `architect/generate` does (`prompts/architect/generate.md:9-19`).
2. **Update the lock:** `python -m core.llm.prompt_lock --update`. It refuses while any prompt changed without a bump or had its version lowered (`core/llm/prompt_lock.py:60-101`). CI runs the check (`python -m core.llm.prompt_lock`, also `tests/llm/test_prompts.py`) and fails on a stale lock. Commit the prompt and `prompts/prompts.lock.json` together ([models-and-gateway.md](models-and-gateway.md#version-lock-every-change-needs-a-version-bump)).
3. **Keep the inputs exact.** A variable used but not declared in `inputs`, or declared but not used, fails at load time ([models-and-gateway.md](models-and-gateway.md#writing-a-prompt-file)). For the Architect prompts, values the prompt states (limits, reserved words) come from the code as inputs, and `tests/agents/test_architect_prompt.py` checks them (`prompts/architect/generate.md:9-19`).
4. **Do not grow a response schema without a live check.** The schemas' shapes are pinned by `tests/agents/test_spec_draft.py` because of the grammar-size limit (`core/agents/spec_draft.py:14-17`, `:24-26`).
5. **Re-measure before it ships.** Run the gate or experiment that measured the prompt again, live, with `--budget-usd` (for example `evaluation.architect run --set all` for `architect/generate`, E13; `--set seed --writers` for the cited path and the writers, E15 and E17). A change of model, prompt or `reasoning_effort` on a role in the per-skill path also needs a new cost run, because the budgets were measured on the current setup ([models-and-gateway.md](models-and-gateway.md#budgets-and-deadlines)). Without a re-measure, keep the old prompt: AI-12 kept `generate` v3 and `repair` v1 unchanged for requests without passages for exactly this reason (`core/agents/architect.py:94-98`), and AI-20 left `reasoning_effort` unset on the gated roles (`core/llm/models.yaml:23-25`).
6. **Register the run** in `evaluation/experiments.yaml` with its prompt versions, tracked run and `recorded_at`, then run `python -m evaluation.reproduce check` ([experiments.md](experiments.md#adding-an-experiment)). CI runs the same check.
