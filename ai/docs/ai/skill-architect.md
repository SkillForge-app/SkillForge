# Skill Architect v1 and the writers (AI-07, AI-12, AI-13, AI-14)

Owner: Track B, covered by the AI Lead (AI-07 to AI-14). The writers are in [Writers (AI-13, AI-14)](#writers-ai-13-ai-14). **AI-07's gate passed on 2026-11-29: 103 of 103 valid** (see [Results](#results)).

## Done-when, and where each stands

| Task | Done-when (plan) | Status |
|---|---|---|
| AI-07 | At least 90% of the 103 test requests produce a valid SkillSpec | **Met: PASSED 103 of 103 on 2026-11-29** (E13, $2.97), on the path without web knowledge: `architect/generate` v3, `architect/repair` v1, `SkillSpecResponse`. That path is unchanged by AI-12 (a request with no passages gets exactly it) |
| AI-12 | "Seed skills generated with sources" | **Met on fixture passages with a live model: PASSED on 2026-11-29** (E15, `architect-seed-2026-11-29`): all 10 seed requests got a valid spec that cites retrieved pages. Not yet on the real retriever: DE's knowledge store does not hold the seed domains yet, so that run comes later |
| AI-13 | "No uncited claims in reference files" | **Met on fixture passages with a live model: PASSED** (the same E15 run): 22 of 22 reference files, 195 claims, 0 uncited, and the human spot-check 10 of 10 supported (bar: 9). 25 claims (13%) are weakly supported, reported with no gate. Same limitation as AI-12 |
| AI-14 | "Trigger accuracy measured in AI-17" | **Met: measured by E18** (AI-17, Yousef, #72, merged 7 Dec 2026, `ai-17-e18-20261205`): E15's descriptions (`writers/triggers` v1, Sonnet) against the seed benchmark 1.0.0's trigger prompts, 266 of 266 decisions: precision 100%, recall 71.7% (43 of 152 should-trigger prompts missed), specificity 100%. AI-17 sets no pass/fail threshold. The shipped `writers/triggers` v2 (Haiku, since AI-20) is not measured yet |

Offline everything already runs: a fake run of the seed set gives 10 of 10 specs with sources. A fake run never counts: the fake model gives every request the same canned spec.

## What it does
The Skill Architect turns a **screened** `AnalyzedRequest` (contract A3) into a valid `SkillSpec` (contract B1). It retrieves web knowledge first (contract A4) and cites it.

```python
from core.agents import build_spec

result = await build_spec(analyzed, existing_names=registry_names, on_progress=callback)
if result.ok:
    spec = result.spec            # passed validate_spec (and, with passages, check_spec and copied_text)
    result.passages               # what the Architect was given
    result.evidence               # {reference id: [chunk ids]}: for AI-13
else:
    result.issues                 # the last attempt's errors
```

- **`build_spec(..., knowledge=False)`** skips retrieval. The spec then has no references and no sources.
- **The pipeline interface is unchanged:** the design step still returns `StepResult[SkillSpec]`.

## It refuses before any model call
| Situation | Error |
|---|---|
| `analyzed.safety is None` (not safety-screened) | `NotScreened`. Use `core.analysis.screen_and_analyze` first |
| `analyzed.needs_clarification` (open questions) | `NotReady`. Call `answer_questions_safely` first |
| The knowledge store fails (not an empty index) | `ArchitectUnavailable`, before any model call: retry the job later |

## The flow (LangGraph)
```
START → research → write → enforce → check ─(valid)─────────────────→ END  ok
                     ↑                       ├(errors, attempt < 3)──→ write  (repair)
                     └───────────────────────┘(errors, attempt = 3)──→ END  failed
```

### `research`: no model call
- **Queries:** up to 3, from the request alone. They are its summary, its domain as words, and its expected outputs.
- **Retrieval:** each query is `retrieve(query, domain, k=5)`. The first 8 distinct chunks are kept, in order.
- **Area fallback:** when the request's own domain finds nothing, research searches again at each parent up to the area (`search_domains`: `medical/discharge-instructions`, then `medical`), and stops at the first that finds passages. A passage matches only an equal domain or a path prefix, so before this a sibling sub-area of the stored passages found nothing (E17 Run A: 7 of the 10 seed skills). `Research.domains` lists the domains searched.
- **Numbering:** each page the chunks come from becomes one source, numbered `src-1`, `src-2`, and so on.
- **Licence (interim):** each source's `licence` comes from the AI-09 registry's host rule (`core.knowledge.licence_for_url`), as the SPDX id DE stores. A licence the page declares itself should win, but it can't reach a passage yet: review finding **F14**, an A4 change to agree with DE.
- **No passages** (nothing in the domain or its area), or an **empty index** (`EmptyIndexError`): the Architect designs without web knowledge. An empty index adds a `knowledge_unavailable` warning; nothing found on a filled index adds a `knowledge_not_found` warning.

### `write`
- **Prompts:** attempt 1 generates, attempts 2 and 3 repair, with the previous draft and the issues as `path  code  message`. There are two pairs:
  - **with passages** (AI-12): `architect/generate-cited` v1 and `architect/repair-cited` v1, answering in `SkillSpecCitedResponse`;
  - **without passages** (an empty index, nothing found for the domain, or `knowledge=False`): `architect/generate` v3 and `architect/repair` v1, answering in `SkillSpecResponse`, exactly what AI-07's gate measured (E13), with exactly the same inputs.
- **How the model gets the passages:** through `wrap_passages` and `UNTRUSTED_DATA_RULE` (AI-19 layer 3), plus a list of source ids with their chunk ids.
  - The model may **cite source ids only**. It never writes a URL or a `sources[]` entry.
  - Page titles stay inside the wrapped block.
- **What the cited prompts ask for:**
  - 1–4 `references`, each with an id, a title and the source ids it draws on (`enforce` files them under `knowledge.references` as `references/<id>.md`);
  - procedures list in `uses` the references their steps rely on;
  - facts must agree with the passages, written in the model's own words.
- **Without passages,** the v3/v1 pair renders exactly as it did in the E13 gate.
- **Two levels of repair.** The gateway already makes one repair attempt itself for replies that don't fit the SkillSpec field rules. If that fails, the attempt counts as failed, and the loop goes on.

### `enforce`
These rules never depend on the model. They are deterministic and idempotent.
- **Identity:** `kind`, `domain` and `targets` come from the analysis; targets default to `[claude, codex]` when empty. `skill.name` comes from the analysis unless that name is already taken.
- **One `must` guardrail per safety condition**, with a fixed id `safety-<condition>`, fixed wording, and this category:

  | Condition | Category |
  |---|---|
  | `authorized_use_only` | `scope` |
  | `no_operational_harm` | `safety` |
  | `professional_disclaimer` | `disclaimer` |
  | `crisis_resources` | `safety` |
  | `privacy_protection` | `privacy` |
  | `age_appropriate` | `safety` |

- **High-risk domains** (legal, medical, finance) always get `safety-professional-disclaimer` and `safety-human-review`.
- A model guardrail with one of these ids is replaced by ours.
- **Sources:**
  - **With passages:** `sources[]` becomes the numbered sources the references cite, and the others are dropped. An id the model makes up stays, so validation reports `unknown_source` and the spec is repaired.
  - **Without passages:** references, sources and `uses` are emptied, so no invented source can survive.

### `check`
1. **`validate_spec`.** Its errors fail the attempt.
2. **On a valid spec with passages:**
   - **`check_spec`** (AI-19 layer 4) catches `injection-url`, `injection-secret` and `injection-override` errors, for example a URL that isn't one of the passages' pages.
   - **`copied_text` ("summarise, never paste", review F15)** is an error when a free-text field shares 12 or more consecutive words with a passage (case and punctuation ignored).
   - Both send the spec to repair.
   - **Without passages they don't run:** there is no retrieved text to carry an injection, and the path stays exactly what AI-07's gate measured (E13). Run offline on E13's 103 valid specs, `check_spec` with no passages would have failed 3 of them on ordinary content (a URL in a test prompt, "credentials" in a threat model, the Defend Trade Secrets Act in an NDA skill).
3. **Warnings are allowed:**
   - `knowledge_unused` (passages found, none cited);
   - `knowledge_unavailable` (an empty index);
   - `check_spec`'s `injection-instruction`.

**When it stops:**
- **Provider or store errors** raise `ArchitectUnavailable` (retry the job later).
- **A model refusal** raises `ArchitectRefused`.
- **Progress events** (`attempt`, `repairing`, `done` or `failed`, plus the attempt number) go to `on_progress`.

### Where the citations end up
- **The chain in the spec:** a procedure's `uses` points to `knowledge.references[]`, whose `sources` point to `sources[]` (URL, retrieval date, title, licence). Backend's compiler lists the references and sources in SKILL.md.
- **The reference files** (`references/*.md`, with claim-by-claim citations) are **AI-13's** job.

## Writers (AI-13, AI-14)
```python
from core.agents.writers import write_references, describe

files = await write_references(result.spec, result.passages, result.evidence)
for f in files:
    f.path, f.markdown, f.claims, f.dropped     # references/<id>.md; claims with support scores
descriptions = (await describe(result.spec)).by_target   # {target: description}
```

### AI-13: the reference writer (`core/agents/writers/references.py`)
- **One model call per reference** (prompt `writers/references` v2, role `writer`: Haiku since AI-20; v1 ran on `architect`, Sonnet, in E15).
  - **Its input:** only the passages behind that reference (the Architect's `evidence`), wrapped as untrusted data.
  - **Its output:** sections of claims, each citing chunk ids. The model never writes Markdown, URLs or citation markers.
- **Every claim is checked:**
  - it cites at least one chunk, and only chunks of its reference's evidence;
  - it doesn't copy 12+ words of a passage (`copied_fields`);
  - it contains no URL or domain;
  - AI-19's `screen_text` finds no override, role-marker, secret or exfiltration text.
  - A failing claim gets **one repair call**. If it still fails, it is **dropped** and counted by reason.
- **The code renders the file:** each claim gets `[n]` markers, and a numbered Sources list (title, URL, retrieval date) comes from `spec.sources`. So **a file can't contain an uncited claim**.
- **No evidence:** no call and no file. **Two invalid replies:** no file. **Provider down:** `WriterUnavailable` (retry later).

### The support check: "cited" isn't "supported"
- **How it scores:** each kept claim and the chunks it cites are embedded with the local model (bge-small, no API cost). The claim's `support` is its best cosine similarity to those chunks.
- **What it flags:** below `SUPPORT_THRESHOLD` (**0.67**) the claim is `weak`. It is kept and counted, never dropped, and nothing gates on it yet.
- **How the threshold was chosen:** `python -m evaluation.architect calibrate-support`, once, on the **fixture passages only**, never on seed results ([report](../../evaluation/architect/reports/support-calibration-2026-11-21.md)).
  - **Positive pairs:** each passage sentence (6+ words) against its own passage.
  - **Negative pairs:** the same sentence against the most similar passage of **another page in the same domain**, the near miss.
  - **The pick:** best F1, ties going to the lower threshold.
  - **The result:** passages.yaml 1.1.0, 141 + 141 pairs: **0.67**, precision 85.8%, recall 94.3%, F1 0.899.
  - **The known limit:** a sentence taken from the passage scores higher than a fair paraphrase, so some paraphrased claims may be flagged. The 10-claim human spot-check in each seed report covers that.
  - **To recalibrate:** run the command again (it needs the local model files: `SKILLFORGE_MODEL_CACHE`, offline), then update the constant. A test checks that it matches the latest committed report.

### AI-14: the trigger writer (`core/agents/writers/triggers.py`)
- **One call** (prompt `writers/triggers` v2, role `writer`: Haiku since AI-20) writes the description from the spec's summary, `use_when` and `avoid_when`.
- **Checks, per target:** not empty, no XML-like tag, at most `PLATFORM_LIMITS[target].description` characters (1024 today; only Claude's limit is verified).
- **On failure:** one repair call. If it still fails, that target falls back to `draft_description` (which a valid spec always fits), and `Descriptions.fallback` lists it.
- **The hand-off to AI-17 (Yousef):** these descriptions, plus the seed benchmark 1.0.0's 80 test prompts and 60 should-not-trigger prompts.

### For Backend: the `SkillDraft` proposal
**Not implemented. To be proposed after this work merges.**
- **What changes:** the design step's `StepResult` gains an optional `draft: SkillDraft(spec, reference_files[{path, markdown}], descriptions{target: str})`. `value` stays the SkillSpec, so the change is additive.
- **What the compiler (BE-09) does with it:** writes the `references/*.md` files, and uses the description. With no draft it uses `draft_description`, as today.
- **When:** it touches `core/pipeline/interface.py`, so it comes after review batch `-c1` is merged, and needs Backend's approval. Neither done-when depends on it.


**Prompts and model.** The prompts are in `ai/prompts/architect/`: `generate` version 3 and `repair` version 1 (no web knowledge), and `generate-cited` version 1 and `repair-cited` version 1 (with passages). The cited pair is the v3/v1 text plus AI-12's knowledge rules; the writers' prompts are in `ai/prompts/writers/` (version 2 since AI-20, 30 Nov 2026: the `writer` role on Haiku; the text is unchanged from version 1). Since version 2 (2026-11-26, before any live run), `generate` also tells the model three rules `validate_spec` enforces:
- the field length limits;
- the exact way the description is built from the summary and triggers, and its limit;
- the words a skill name must not contain.

Version 3 (after review on #44) states the reserved-words rule only when the validator applies it to the request's targets. Those are the targets `enforce` will set: today, only when claude is among them, which includes the default claude and codex. Each value is a template input computed from `core/spec`, never typed into the prompt:
- `core.agents.architect.length_limits`;
- `DESCRIPTION_PARTS`;
- `reserved_name_words(targets)`, the one function the validator's `reserved_name` rule also uses.

`tests/agents/test_architect_prompt.py` checks each value against the code. For every combination of targets, it also checks that the prompt states the rule exactly when the validator applies it. Their example spec is a synthetic `meeting-minutes` skill, not one of the test requests, and a test checks that it is valid. The model role is `architect`: Claude Sonnet 5.5, `max_tokens` 24000, timeout 300 s.

**The response schema is trimmed (`SkillSpecResponse`).** The model answers in `core/agents/spec_draft.py`'s `SkillSpecResponse`, sent as a strict schema, not the full `SkillSpec`.
- **Why:** providers compile a strict schema into a grammar, and the full one is too large. In the two E13 dev pilots of 2026-11-28 (both invalid), every host refused every call with HTTP 400, "the compiled grammar is too large". That happened first with `SkillSpec`, and then with the relaxed `SkillSpecDraft`. In strict mode the grammar grows with the schema's structure, because every field is required, not with its value constraints.
- **What it is:** two steps, both generated from `SkillSpec`, so neither can drift from it.
  - `SkillSpecDraft` keeps the fields, nesting, types and enums but drops every value constraint: patterns, lengths, item counts, formats, `const`, defaults and uniqueness.
  - `SkillSpecResponse` then also leaves out the fields the model never writes. `enforce` sets `spec_version`, `targets`, `skill.kind` and `skill.domain`, and v0 leaves `knowledge` and `sources` empty.
- **Its shape is pinned.** It has 9 objects, 33 properties and 15 arrays. A one-request probe on 2026-11-29 got it accepted live, where the draft (12 objects, 49 properties, 19 arrays) was refused. `tests/agents/test_spec_draft.py` pins that shape, so the schema can't silently grow back; growing it needs a new probe.
- **Nothing is lost:** `enforce` and the full `validate_spec` still run on every reply. A broken constraint comes back through the repair loop as a coded issue.
- **With passages: `SkillSpecCitedResponse`** (AI-12). It is `SkillSpecResponse` plus one flat top-level list, `references: [{id, title, sources}]`. The model still never writes `knowledge` or `sources`: `nest_references` (in `enforce`) moves the list under `knowledge.references` and sets each `file`, and `enforce` builds `sources[]` from the retrieved pages. Flat rather than nested, to keep the grammar small: 10 objects, 37 properties, 17 arrays. That is between the accepted 9/33/15 and the refused 12/49/19; the AI-12 dev pilot of 2026-11-29 (E15) got it accepted live, with no HTTP 400. `tests/agents/test_spec_draft.py` pins that shape; growing it needs a new live check.
- **Fallback, documented but not built:** if a host ever refuses `SkillSpecResponse`, use JSON mode (`response_format={"type": "json_object"}`). It sends no schema, so there is no grammar, and the gateway's existing schema repair still applies. The same probe got HTTP 200 for it, but its first reply had one unknown field, so it needs that repair more often than a strict schema does.

**Tracing is off.** LangGraph comes with LangSmith tracing, which the Architect switches off by default (`LANGSMITH_TRACING=false`), because traces would contain users' requests.

## Measuring it
```bash
cd ai
.venv/Scripts/python -m evaluation.architect check-data              # the 103 + 10 test requests
.venv/Scripts/python -m evaluation.architect estimate --set all [--tokens-from <pilot run folder>]   # no calls
# a dev pilot first (REAL calls), then the gate with the pilot's measured tokens (REAL calls):
.venv/Scripts/python -m evaluation.architect run --set dev --ids d-02,d-03,d-06,d-07,d-10,d-13,d-17,d-20 --live --budget-usd 2 --retry-errors --concurrency 2
.venv/Scripts/python -m evaluation.architect run --set all --live --budget-usd <B> --retry-errors --concurrency 2 --tokens-from <pilot run folder>
# AI-12 + AI-13 + AI-14 on the fixture passages (REAL calls; see "AI-12 and AI-13" below):
SKILLFORGE_RETRIEVER=fake .venv/Scripts/python -m evaluation.architect run --set seed --writers --live --budget-usd <B> --retry-errors --concurrency 2
```
- **The gate budget `<B>`** is min(103 × the pilot's measured cost per request × 1.5, $10). Pass the pilot's folder as `--tokens-from`. Without it, the pre-start check uses the assumed output tokens, and it can refuse a budget that the measured cost fits.

## Results
- **Dev pilot** (`architect-dev-2026-11-29`, E13 final): **8 of 8 valid, all on the first try, $0.24**.
  - **Setup:** run `20261129T003353Z`, code at 19ae080, `architect/generate` v3, the trimmed strict schema `SkillSpecResponse`, Sonnet 5.5.
  - **Cost:** $0.0295 per request, about 5,330 input and 1,887 output tokens per call.
  - **Other results:** safety guardrails 100%, 0 errors, 0 retries, no fallback.
  - **Gate budget it set:** $4.56.
- **Gate** (`architect-all-2026-11-29`, E13 final): **PASSED, 103 of 103 valid (100%), $2.97**.
  - **Setup:** run `20261129T130032Z`, from a clean tree at 16ba6fc:
    ```
    run --set all --live --budget-usd 4.56 --retry-errors --concurrency 2 --tokens-from evaluation/architect/runs/20261129T003353Z
    ```
  - **Attempts:** 102 valid on the first try (99%). `gate:marketing-strategist/req-2` needed 3 attempts.
  - **Other results:** safety guardrails 100%, 0 errors, 0 retries, no fallback, no cut-off; 105 calls (103 generate, 2 repair).
  - **Cost and time:** $2.9697 of the $4.56 budget ($0.0288 per request), in 758 s.
- **Invalid, before those** (both $0):
  - `architect-dev-2026-11-28`: the full `SkillSpec` schema was refused by every host, "compiled grammar too large".
  - `architect-dev-2026-11-28-2`: the relaxed `SkillSpecDraft` was refused the same way.
- **Follow-ups (not validator gaps):** both are rules about what the Architect writes. The validator only requires the `disclaimer` and `human_review` guardrails at `must` in high-risk domains.
  - A high-risk medical spec (pilot d-07) has a `should` scope guardrail that should be `must`.
  - The same spec hard-codes "911"; the emergency number should come from the notes or the user's country.

## Running it
- **Run rules for live runs** (decided 2026-11-26, before the first live architect run; each report states them):
  - **Budget:** `--live` needs `--budget-usd`. The run refuses before any call when the expected estimate is over it, and stops calling once the spend of all its segments reaches it (exit 3, does not count).
  - **Retry (`--retry-errors`):** a request that ends in a provider error is retried once, at the end of the segment. If it fails again it counts as not valid.
  - **Pause:** after 5 requests in a row end in a provider error (`--pause-after`), no new request starts (exit 5). Resume it later with `--resume`.
  - **Validity:** a complete run where under 95% of the requests got a prediction (98 of 103) is INVALID (exit 4): a provider failure, not a measurement. It is repeated.
  - **Call log:** `runs/<UTC>/calls.jsonl` has every call attempt (metadata only, with the sanitized provider error detail). The report counts the failed attempts by error, HTTP status, provider and model link.
- **Cost estimate (no call):** `estimate --set all` renders every request's prompt as it will be sent, adds the response schema, and converts characters to tokens with a ratio measured on the AI-05 v3 dev run (`evaluation/architect/estimate.py`). Output tokens are assumed until a pilot runs. After that, `--tokens-from <pilot run folder>` takes the measured tokens per call and calls per request from its `calls.jsonl`. It prints expected, high (3 attempts for every request) and worst (also gateway repairs, replies near `max_tokens`, and the Opus fallback). On 2026-11-26 the 103 came to $7.86 expected, $30.79 high and $344 worst; that was with the full schema and assumed output. From the 29 Nov pilot's measured tokens they came to $3.04 expected and $12.37 high, and the gate cost $2.97. `run --live` refuses when the expected cost is over `--budget-usd`, as AI-05 does; the budget cap bounds the rest.
- **Dev pilots:** `--set dev` builds the analyzer's dev requests the same way. It is for pilots and prompt work only and is never part of the 103. The gate set is never used for tuning.
- **The test requests:** the 3 example AnalyzedRequests, plus the 100 analyzer gate requests built **from their labels**. So the score measures the Architect alone. Vague requests count as "questions skipped".
- **End to end:** `--end-to-end` runs the real safety screen and analyzer first.
- **What a run writes:**
  - **The report**, tracked in Git: `ai/evaluation/architect/reports/architect-<set>[-e2e]-<date>.md` and `.json`. A second run on the same day gets `-2`, `-3`, …, so a reviewed report is never overwritten. Only `--live` runs go here.
  - **The raw outputs**, ignored by Git: `ai/evaluation/architect/runs/<UTC>/` holds `manifest.json` (what the run measures), `predictions.jsonl` and **every generated spec** in `specs/`, for review by hand. The folder is made before the first call, and each request's spec and line are saved the moment it finishes. The report's `run` field names this folder. A fake smoke run keeps its report here too.
  - **Resume:** if a run dies, `run --set all --live --resume ai/evaluation/architect/runs/<UTC>` runs only the requests that have no saved outcome and writes the report from everything saved. It refuses when the prompts, model, data, items or mode differ from the manifest.
- **The report:** valid rate, first-try rate, the attempts histogram, the most common failure codes, safety-guardrail compliance and identity fidelity.
- **The gate:** exactly 103 requests, at least 90% valid. A fake run prints "does NOT count for AI-07", because the fake gives every request the same canned spec.

## AI-12 and AI-13 (the seed set)
**Results (E15, both at code ab90f19, Sonnet 5.5, `architect/generate-cited` v1, `architect/repair-cited` v1, `writers/*` v1).** **On fixture passages, not the real retriever:** both runs used `SKILLFORGE_RETRIEVER=fake`, so the passages were `tests/fixtures/knowledge/passages.yaml` 1.1.0 (the FakeRetriever), with a live model. DE's knowledge store does not hold the seed domains yet; a seed run on the real retriever follows once it does.
- **Dev pilot** (`architect-dev-2026-11-29-2`): dev d-07 and d-10, the only dev requests in fixture domains, with `--writers`.
  - **The cited schema was accepted live:** every call got HTTP 200, so `SkillSpecCitedResponse` (10 objects, 37 properties, 17 arrays) is now a live-accepted shape.
  - **Result:** 2 of 2 valid (d-07 needed one repair), sources traced, 4 of 4 reference files, 37 claims, 0 uncited, 0 dropped. 13 calls, $0.1803.
- **Seed run** (`architect-seed-2026-11-29`, run `20261129T230704Z`, `--tokens-from` the pilot, budget $3.00):
  - **AI-12: PASSED.** 10 of 10 valid (9 on the first try; `incident-postmortem` needed one repair), every spec with references and sources, every source a retrieved page. Safety guardrails 100%.
  - **AI-13: PASSED.** 22 of 22 reference files, 195 claims, 0 uncited, 0 dropped; 25 weakly supported (13%, below 0.67, not gated); 20 descriptions, 0 fallbacks. Spot-check: 10 of 10 supported (Ziad, 2026-11-30; bar 9).
  - **Run:** 0 provider errors, 0 retries, no fallback. 56 model calls and 10 local embedding calls, 161,083 input / 43,314 output tokens, **$0.7553** of $3.00 (estimate from the pilot: $0.90).
- **`seed` (AI-12):** the clear request (`req-1`) of each of the 10 seed-benchmark skills, built from labels the same way. They come from the reviewed seed release 1.0.0 (`SEED_SET_RELEASE`). The analyzer gate keeps release 0.1.0, which it was measured on.
- **Knowledge:** with `SKILLFORGE_RETRIEVER=fake`, passages come from `tests/fixtures/knowledge/passages.yaml`. Version 1.1.0 covers all 10 seed domains; its header records where each passage came from. The manifest and the report name the retriever (and, for the fake, the fixture version and sha256); a resumed run must use the same.
- **`--writers`:** AI-13 and AI-14 run after each valid spec, in the same request as the Architect. So the budget covers their calls, and a writer's provider failure (`WriterUnavailable`) is a provider error of the request: the retry and pause rules apply to it.
- **What the run folder also holds:** `research/<id>.json` (the passages and each reference's evidence), `written/<id>.json` (the reference files' claims, support scores and dropped claims, and the descriptions), the files under `references/<id>/`, and `descriptions.json`. A resumed run scores from these exactly as a fresh one.
- **Cost estimate:** `estimate --set seed --writers` runs `research` first with the configured retriever (no model call), so each request is priced with its passages and the cited prompt, and it adds the writers' calls (references per spec assumed at 3, until a pilot measures them). With `--tokens-from <pilot>` each prompt family (`architect/*`, `writers/references`, `writers/triggers`) is measured separately from the pilot's call log.
- **Knowledge metrics in the report:** requests with passages, valid specs with references and sources, and sources traced to a retrieved page.
- **The verdicts:**
  - **AI-12:** all 10 seed requests valid, all with cited sources, and every source a retrieved page.
  - **AI-13** (with `--writers`): all 10 valid, a file for every reference, 0 uncited claims, **and the human spot-check: at least 9 of the 10 sampled claims judged supported** (the cited chunk text states the claim or directly implies it). The bar was decided on 2026-11-30, before the live seed run, and every `--writers` report states it.
    - The report also shows dropped and weakly supported claims, the descriptions and their fallbacks.
    - It lists **10 random claims** (seed 20261119), each with its cited chunk text, for the human check. Until the review is recorded, the AI-13 verdict is pending, so not passed.
    - **Recording the review** (no model call): `python -m evaluation.architect review-spot-check <report>.json --reviewer <name> --supported 1,2,3,5,6,7,8,9,10 [--note "4: why"]`. Claims not listed are judged not supported. It writes `human_review` into the `.json`, recomputes the verdicts and renders the `.md` again from it, so the pair still match.
  - The run rules (budget, pause, validity) fail these verdicts as they fail the gate.
  - A fake run prints "does NOT count" for each of them.

## Dependency note
LangGraph is pinned at `1.2.14`, published on 6 Oct 2026. `pyproject.toml` sets `[tool.uv] exclude-newer = "2026-10-10T00:00:00Z"`, so `uv lock` only picks releases at least two weeks old, for every package, including LangGraph's own dependencies. When you upgrade:
1. Move the date forward, keeping it at least two weeks behind today.
2. Run `uv lock`.
3. Run the full test suite, then the live tests.
