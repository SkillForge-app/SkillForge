# Skill Architect v0 (AI-07)

Owner: Track B, covered by the AI Lead. It is done when **at least 90% of the 103 test requests produce a valid SkillSpec**. **The gate passed on 2026-11-29: 103 of 103 valid** (see Results below).

The Skill Architect turns a **screened** `AnalyzedRequest` (contract A3) into a valid `SkillSpec` (contract B1). v0 has no web knowledge yet, so `knowledge.references` and `sources` stay empty; AI-12 adds them.

```python
from core.agents import build_spec

result = await build_spec(analyzed, existing_names=registry_names, on_progress=callback)
if result.ok:
    spec = result.spec            # passed core.spec.validate_spec
else:
    result.issues                 # the last attempt's validation errors
```

## It refuses before any model call
| Situation | Error |
|---|---|
| `analyzed.safety is None` (not safety-screened) | `NotScreened`. Use `core.analysis.screen_and_analyze` first |
| `analyzed.needs_clarification` (open questions) | `NotReady`. Call `answer_questions_safely` first |

## The flow (LangGraph)
```
START → write → enforce → check ─(valid)─────────────────→ END  ok
          ↑                     ├(errors, attempt < 3)──→ write  (repair)
          └─────────────────────┘(errors, attempt = 3)──→ END  failed
```
- **`write`.**
  - **Attempt 1** uses the prompt `architect/generate`.
  - **Attempts 2 and 3** use `architect/repair`, with the previous draft and the validation issues as `path  code  message`.
  - The model is told to change only what the issues require.
  - **Two levels of repair.** The gateway already makes one repair attempt itself for replies that don't fit the SkillSpec field rules. If it still fails, the attempt counts as failed, and the loop goes on.
- **`enforce`.** These rules must never depend on the model. They are deterministic and idempotent:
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
- **`check`.** Runs `validate_spec(spec, existing_names=…)`. Errors fail the attempt; warnings are allowed.

**When it stops:**
- **Provider errors** raise `ArchitectUnavailable` (retry the job later).
- **A model refusal** raises `ArchitectRefused`.
- **Progress events** (`attempt`, `repairing`, `done` or `failed`, plus the attempt number) go to `on_progress`.

**Prompts and model.** The prompts are in `ai/prompts/architect/`: `generate` version 3, `repair` version 1. Since version 2 (2026-11-26, before any live run), `generate` also tells the model three rules `validate_spec` enforces:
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
- **Fallback, documented but not built:** if a host ever refuses `SkillSpecResponse`, use JSON mode (`response_format={"type": "json_object"}`). It sends no schema, so there is no grammar, and the gateway's existing schema repair still applies. The same probe got HTTP 200 for it, but its first reply had one unknown field, so it needs that repair more often than a strict schema does.

**Tracing is off.** LangGraph comes with LangSmith tracing, which the Architect switches off by default (`LANGSMITH_TRACING=false`), because traces would contain users' requests.

## Measuring it
```bash
cd ai
.venv/Scripts/python -m evaluation.architect check-data              # the 103 test requests
.venv/Scripts/python -m evaluation.architect estimate --set all [--tokens-from <pilot run folder>]   # no calls
# a dev pilot first (REAL calls), then the gate with the pilot's measured tokens (REAL calls):
.venv/Scripts/python -m evaluation.architect run --set dev --ids d-02,d-03,d-06,d-07,d-10,d-13,d-17,d-20 --live --budget-usd 2 --retry-errors --concurrency 2
.venv/Scripts/python -m evaluation.architect run --set all --live --budget-usd <B> --retry-errors --concurrency 2 --tokens-from <pilot run folder>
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

## Dependency note
LangGraph is pinned at `1.2.14`, published on 6 Oct 2026. `pyproject.toml` sets `[tool.uv] exclude-newer = "2026-10-10T00:00:00Z"`, so `uv lock` only picks releases at least two weeks old, for every package, including LangGraph's own dependencies. When you upgrade:
1. Move the date forward, keeping it at least two weeks behind today.
2. Run `uv lock`.
3. Run the full test suite, then the live tests.
