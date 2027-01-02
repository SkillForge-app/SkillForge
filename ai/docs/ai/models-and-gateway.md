# LLM gateway, prompts and models

Owner: Track A (AI Lead). This page is Track A's part of AI-22: "Model and prompt documentation: models used, limits, known failure cases". Track B's part is [prompts-and-skill-writing.md](prompts-and-skill-writing.md): each Skill Architect, writer and evaluation prompt, its inputs, schema, limits and known failure cases, and how to change a prompt safely.
It covers contracts **A1** (LLM gateway call) and **A2** (prompt file format and loader), the models each role uses ([Model roles](#model-roles)), their [limits](#limits), and the [known failure cases](#known-failure-cases).

Every LLM call and every embedding in SkillForge goes through `core.llm`.
Do not call a provider SDK or LiteLLM directly. If you do, the call is not logged, has no cost tracking and cannot be faked in tests.

**What this page describes (2026-12-07).** `origin/AI` at 59ce578. Since the first version of this page (c451045, 30 Nov), AI has merged:
- **#54** (e71d799): Architect v1 with web knowledge, the writers (AI-13, AI-14), the cited schema (E15).
- **#53** (2f0b1bd): safety prompt v3 and the hold-out gate (E14).
- **#55** (0191472): ratings to optimizer priorities. It makes no model call (`core/feedback/` imports only `ConfigError` from `core.llm`), so it adds nothing to this page.
- **#64** (a5a609d): the AI-17 input, E15's trigger descriptions for the seed release. No model call.
- **#68** (2ecab00, AI-20): the `writer` role on Haiku, prompt caching on the Architect, the measured budgets (E17).
- **#72** (59ce578, AI-17): the `evaluation/trigger` prompt on the `judge` role and the trigger accuracy run (E18).

Experiment ids (E1, E2, ...) are the entries of `ai/evaluation/experiments.yaml`, described in [experiments.md](experiments.md).

## Status

| Part | State |
|------|-------|
| `complete()` / `embed()` contract and `FakeGateway` | Ready (PR 1) |
| Prompt file format, loader, version lock | Ready (PR 1) |
| Real LiteLLM backend: retries, fallbacks, JSON repair, cost per call (AI-02) | Ready (PR 2). It is the default backend. Checked live through OpenRouter by the AI-05, AI-06, AI-07, AI-12/13, AI-20, AI-17 and AI-15 evaluation runs (E7, E9, E12 to E15, E17 to E19; reports in `ai/evaluation/*/reports/`) |
| Production limits: fallbacks, budgets, rate limits, deadlines (AI-21) | Ready ([production-config.md](production-config.md)). Budgets measured by AI-20 (E17, #68) |
| `writer` role and prompt caching (AI-20) | Ready (#68) |

## Setup

All AI code (Track A and Track B) lives in `ai/`, which is its own project root. Run every command from there.

```bash
cd ai
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"     # Windows; on macOS/Linux: .venv/bin/python
.venv/Scripts/python -m pytest -q                   # never calls a real provider
```

`uv.lock` pins every dependency with file hashes. With [uv](https://docs.astral.sh/uv/) installed, `uv sync --extra dev` installs exactly those versions.

For real calls, copy `.env.example` to `.env` (gitignored) and fill in your keys. Real environment variables win over `.env`.

## Calling the model: `complete`

```python
from pydantic import BaseModel
from core.llm import complete

class Plan(BaseModel):
    title: str
    steps: list[str]

plan = await complete("architect/plan", {"request": text}, Plan)   # returns a Plan
```

- `prompt_id` names a prompt file: `"architect/plan"` is `prompts/architect/plan.md`.
- `inputs` must match the prompt's declared `inputs` exactly. A missing or extra key raises `PromptInputError`.
- `output_model` is a Pydantic model. You always get back a validated instance of it.
- `model_role="..."` (optional) overrides the prompt's `model_role` for this one call.
- In scripts, use `complete_sync(...)`. In notebooks and async code, use `await complete(...)`.

## Embeddings: `embed`

```python
from core.llm import embed

vectors = await embed(["first passage", "second passage"])   # list[list[float]]
```

- You get one vector per text, in the same order.
- Each vector has the `dimensions` of the `embedding` role, currently **384**. pgvector columns (DE-02) are sized from this number, so changing it is a contract change.
- **Vectors are unit length.** The `embedding` role is a local model (`local/BAAI/bge-small-en-v1.5`, chosen in AI-11). It needs no key and costs nothing per call. A search query should get the role's `query_prefix` in front; `RealRetriever` does this.
- `embed([])` returns `[]`. An empty or blank text raises `LLMInputError`.
- In scripts, use `embed_sync(...)`.

## Errors

Every error is a subclass of `LLMError`. Catch the most specific one you can handle.

| Error | When |
|-------|------|
| `PromptNotFound` | No prompt file for that id, or the id is malformed |
| `PromptFormatError` | The prompt file itself is broken. Tests catch this |
| `PromptInputError` | `inputs` do not match the prompt's declared inputs |
| `LLMInputError` | Other bad caller input, e.g. a blank text to embed. Its subclass `LLMInputTooLong` is a prompt longer than the environment's `max_input_chars` (AI-21) |
| `ConfigError` | Unknown model role, bad `models.yaml`, unknown backend |
| `LLMOutputInvalid` | The output did not validate against `output_model`, even after one repair attempt. Also raised when the reply was cut off at `max_tokens` |
| `LLMRefused` | A model declined the request (e.g. a safety refusal) and no other model in the chain answered, even if a later fallback failed or was skipped for a missing key. It is a subclass of `LLMOutputInvalid`, so existing handlers still catch it |
| `LLMUnavailable` | Every model failed: timeout, rate limit, outage, bad key. It comes after retries and fallbacks. The message names the last error type; the original provider exception is chained as `__cause__`. Also raised when the local rate limit gives no slot within `max_wait_s` (AI-21) |
| `BudgetExceeded` | The skill run's cost budget is used up (AI-21): no further model call is made. The pipeline returns `failed` with `error_code="budget_exceeded"` |

Error messages never contain prompt text, inputs or model output.
A chained provider exception (`__cause__`) can. If you log tracebacks of `LLMUnavailable`, treat them as sensitive.

## How the real gateway handles a call

`LiteLLMGateway` (`core/llm/litellm_gateway.py`) handles each `complete` call like this:

1. It tries the role's `model`, then each of its `fallbacks`, in order.
   - **Before every attempt (AI-21):** it checks the skill's cost budget, which raises `BudgetExceeded`, and takes a slot from the role's rate limit.
   - **`max_tokens`** is capped by the environment's `max_output_tokens`.
2. **Transient errors are retried on the same model**, `num_retries` times, with exponential backoff. These are timeouts, rate limits, connection errors and 5xx responses.
3. **Other provider errors skip straight to the next fallback.** These are a bad key, a bad request or an unknown model. Retrying them would fail the same way.
4. **A refusal** moves to the next fallback. If no model answers after any of them refused, you get `LLMRefused`, not `LLMUnavailable`: an outage or a skipped hop later in the chain does not turn a refusal into "try again later".
5. **A reply cut off at `max_tokens`** raises `LLMOutputInvalid` at once.
6. **A reply that does not match `output_model`** gets one repair attempt: the bad reply and the validation errors are sent back. If that also fails, you get `LLMOutputInvalid`.

LiteLLM's own retries are turned off, so every attempt is logged and its cost counted.
`embed` sends texts in batches of 128 with the same retry rules.

## Writing a prompt file

Path: `prompts/<area>/<name>.md`. Track A owns `analysis/` and `knowledge/`; Track B owns `architect/` and `writers/`.

```markdown
---
id: architect/plan              # must equal the path without .md
version: 1                      # bump on EVERY content change
model_role: default             # a role from core/llm/models.yaml
description: Turn an analysed request into a skill plan
inputs: [request, passages]     # every variable the template uses, nothing more
---
# system
You design agent skills. ...

# user
Request:
{{ request }}

{% for p in passages %}[{{ loop.index }}] {{ p }}
{% endfor %}
```

Rules:
- The lines `# system` (optional) and `# user` are reserved. They split the file into chat messages.
- Other headings (`## Example`) are plain text inside a section.
- Sections are Jinja2 templates. A variable that is used but not declared, or declared but not used, fails at load time. So does a syntax error.
- Input values are inserted as plain text. Template syntax inside a value is not executed.

### Version lock: every change needs a version bump

`prompts/prompts.lock.json` stores the version and hash of every prompt. A CI test (`tests/llm/test_prompts.py`) fails when a prompt changed but its version did not, or when the lock is out of date.

```bash
# after editing a prompt and bumping its version:
python -m core.llm.prompt_lock --update     # rewrite the lock (refuses if a version was not bumped)
python -m core.llm.prompt_lock             # check only
```

Commit the prompt and the lock file together. The PR diff then shows both the new text and the version change.

## Model roles

Code and prompts ask for a **role**, never a model name. Roles live in `core/llm/models.yaml`; each prompt file names its role in `model_role` (`ai/prompts/**/*.md`).

| Role | Used by (prompt files) | Model (via OpenRouter) | `max_tokens` | `timeout_s` | `num_retries` | Prompt cache |
|------|----------|---------------|---|---|---|---|
| `default` | Anything without a better role (`evaluation/answer`) | `openrouter/anthropic/claude-sonnet-5.5` | 16000 | 120 | 2 | no |
| `analysis` | Request Analyzer, AI-05 (`analysis/request` v3) | `openrouter/anthropic/claude-sonnet-5.5` | 16000 | 120 | 2 | no |
| `safety` | Safety screen, AI-06 (`analysis/safety` v3) | `openrouter/anthropic/claude-sonnet-5.5` | 16000 | 120 | 2 | no |
| `architect` | Skill Architect, AI-07/AI-12 (`architect/generate` v3, `architect/repair` v1, `architect/generate-cited` v1, `architect/repair-cited` v1); `evaluation/ai15_refine` | `openrouter/anthropic/claude-sonnet-5.5` | 24000 | 300 | 2 | yes |
| `writer` | Reference-file writer, AI-13 (`writers/references` v2); trigger-description writer, AI-14 (`writers/triggers` v2) | `openrouter/anthropic/claude-haiku-5.5` | 16000 | 90 | 2 | no |
| `extraction` | Cheap, high-volume work on scraped pages: the AI-19 LLM screen (`knowledge/injection`) | `openrouter/anthropic/claude-haiku-5.5` | 16000 | 90 | 2 | no |
| `judge` | LLM-as-judge in evaluation, AI-16 (`evaluation/judge`); the AI-17 trigger classifier (`evaluation/trigger` v2) | `openrouter/anthropic/claude-sonnet-5.5` | 16000 | 120 | 2 | no |
| `embedding` | Gap Checker, retrieval (AI-08, AI-11) | `local/BAAI/bge-small-en-v1.5`, 384 dims, local (no key) | n/a | 60 | 0 | n/a |

- **The writers moved from Sonnet to Haiku in AI-20.** In E15 they ran on the `architect` role (Sonnet, `writers/*` v1); #68 gave them their own `writer` role on Haiku (`writers/*` v2). Haiku was chosen because every claim a writer produces is checked in code (citations, support score), and AI-12/AI-13 were re-gated on it: **PASSED** in E17 Run B (`architect-seed-2026-11-30`: 22 of 22 reference files, 0 uncited, spot-check 10 of 10), at $0.3973 against $0.7553 for the same setup with Sonnet writers (E15).
- **`reasoning_effort` is unset on every role** (`models.yaml`), so each model runs at its provider default. AI-20 left it that way on purpose for the gated roles (analysis, safety, architect): a change means re-running that role's gate.
- **The Architect's 24000 and 300 s** come from writing a whole SkillSpec with thinking (`models.yaml`; E13 measured about 1,900 output tokens per call, [skill-architect.md](skill-architect.md#results)).

One evaluation-only role is not in `models.yaml`: `labeler` (`openrouter/openai/gpt-6.2-sol`, `reasoning_effort` low, no fallbacks), defined in `evaluation/harness/cross_labels.py` for AI-16's cross-model labels. Production refuses to start with a `models.yaml` role that has no fallback (`core/ops/settings.py`), and the labeller must have none: every label comes from one model. Its price is in `model_info`.

To switch one role without editing the file, set `SKILLFORGE_MODEL_<ROLE>=<provider>/<model>`, e.g. `SKILLFORGE_MODEL_EXTRACTION=anthropic/claude-haiku-5-5`.

### Fallback chains (AI-21)
| Roles | Chain |
|---|---|
| default, analysis, safety, architect, judge | `openrouter/anthropic/claude-sonnet-5.5` → `openrouter/anthropic/claude-opus-5.5` → `anthropic/claude-sonnet-5-5` |
| writer, extraction | `openrouter/anthropic/claude-haiku-5.5` → `openrouter/anthropic/claude-sonnet-5.5` → `anthropic/claude-haiku-5-5` |
| embedding | none (not allowed) |

- **Never a weaker model.** Safety and spec quality don't drop during an incident. A fallback costs more: Opus is about 2x Sonnet, and `AIFallbackRateHigh` watches the rate.
- **The last hop is Anthropic's own API**, for an OpenRouter outage. It needs `ANTHROPIC_API_KEY`. Without the key it is skipped: it is logged as `MissingApiKey` and makes no request.
- **OpenRouter already fails over** between hosting providers for one model. These chains are for model-level and OpenRouter-level failures.
- **Every `CallRecord` has `fallback`:** the link that answered, where 0 is the primary.
- **Tests:** `tests/llm/test_production_limits.py` checks the chains: every link is priced, the first fallback costs at least as much as the primary, and the last hop is direct.

### Providers and keys
- **Claude goes through OpenRouter.**
  - The key is `OPENROUTER_API_KEY`, kept in `ai/.env`.
  - OpenRouter ids use dots (`anthropic/claude-sonnet-5.5`). They were checked on `openrouter.ai/api/v1/models` on 2026-10-24.
  - The same models through Anthropic's own API are listed under each role as a commented `# direct:` line (`anthropic/claude-sonnet-5-5`), with the key `ANTHROPIC_API_KEY`.
- **Embeddings run locally** (AI-11). A `local/<model>` role runs in-process on CPU with fastembed (ONNX, no torch), so it needs no API key.
  - **Pins:** its `local:` block pins the files: the Hugging Face `repo`, the `revision` (a full commit, never a branch), the model `file` and its `sha256`.
  - **Files:** they are downloaded once into `SKILLFORGE_MODEL_CACHE` (default `ai/.data/models`) and checked before every load. A mismatch raises `ConfigError`.
  - **Fetch ahead of time** (for example in a Docker build) with `python -m core.llm.local_embed download`.
  - **Hosted alternative:** `openai/text-embedding-3-small` with `OPENAI_API_KEY` (OpenRouter has no embedding models). Changing the embedding model means rebuilding the knowledge index.
- **Missing keys are caught early.** A missing key fails at once with `LLMUnavailable` ("last error MissingApiKey"), before any network call.
- **Keep keys safe.** Never commit them. Until OPS-05 sets up shared secrets, use your own key in a local `ai/.env` (see `.env.example`).

### Cost tracking
1. **First choice: OpenRouter's own figure.** OpenRouter reports what it actually billed for each call (LiteLLM asks for it). The gateway uses that figure first. It is exact, including caching and reasoning tokens.
2. **Fallback: our registered prices.** Otherwise the gateway prices the call from `model_info` in `models.yaml`. There are entries for the OpenRouter names and for the direct Anthropic names, and the provider is passed explicitly, so an OpenRouter reply is never priced as a direct one.
3. **A zero for a paid call is treated as unknown.** If LiteLLM returns $0 for a call that used tokens, `cost_usd` is null and a warning is logged.

**Pricing source** (`model_info` in `models.yaml`, USD per million tokens):

| Model | Input | Output | Cache write | Cache read | Source |
|---|---|---|---|---|---|
| Sonnet 5.5 | 2.00 | 10.00 | 2.50 | 0.10 | `openrouter.ai/api/v1/models` (first 2026-10-24; all re-checked 2026-12-05, also per provider) and Anthropic's pricing page |
| Haiku 5.5 | 0.10 (0.50 above 100k input tokens) | 0.50 (2.50 above 100k) | 0.125 | 0.01 | same |
| Opus 5.5 (fallback only) | 4.00 | 20.00 | 5.00 | 0.20 | same |

- **The direct-API entries carry the same prices** as the OpenRouter ones; `tests/llm/test_config_and_usage.py` checks every pair.
- **These prices are only the fallback.** The cost a report or a budget uses is OpenRouter's billed figure whenever it is there (step 1 above).

Role fields: `model`, `fallbacks`, `num_retries`, `timeout_s`, `max_tokens`, `reasoning_effort` (low to max), `temperature`, `prompt_cache`; for embedding roles only, `dimensions`, `query_prefix`, and `local` (the pins, required for a `local/` model).

- **Claude 5.5 roles have no `temperature`.** Sonnet 5.5 and Haiku 5.5 reject any non-default value with a 400 error, and LiteLLM refuses it before sending.
- **`max_tokens` is 16000, 24000 on the Architect.** These models think before answering, and the thinking counts toward `max_tokens`. The environment caps it (see [Limits](#limits)).
- **`reasoning_effort` is a cost lever per role.** AI-20 left it unset on every gated role (analysis, safety, architect): changing it means re-running that role's gate.
- **`prompt_cache: true` caches the system prompt** (AI-20, `core/llm/config.py`, `core/llm/litellm_gateway.py`). The gateway asks LiteLLM for one cache breakpoint at the end of the system message (`cache_control_injection_points`); the text is sent unchanged.
  - **Price:** calls within 5 minutes read that prefix at the model's cache-read price, which differs by model: Sonnet 5.5 $0.10/MTok and Opus 5.5 $0.20/MTok (0.05x input), Haiku 5.5 $0.01/MTok (0.1x input; $0.05/MTok for prompts over 100K tokens). A 5-minute write costs 1.25x input. Checked on 2026-12-05 against OpenRouter and Anthropic's pricing page, which agree (`models.yaml`, the `model_info` header). OpenRouter's reported `cost_usd` includes both, which is how the saving shows: `CallRecord` has no cache-token fields (contract A1 is shared with Track B).
  - **On the `architect` only** (E17). Analysis and safety keep exactly the requests their gates measured (E12, E14). The reference writer's system message holds per-request chunk ids, so it would never hit.
  - **How often it hits:** see [Prompt-cache hit rate](#prompt-cache-hit-rate-across-openrouter-providers).
- **Embedding roles cannot have `fallbacks`.** Vectors from another model are not comparable, and would silently corrupt the pgvector index. `models.yaml` fails to load if you try. Nor `prompt_cache`: they have no prompt.

### `model_info`: prices and capabilities LiteLLM does not know yet

The pinned LiteLLM version has no entry for `claude-sonnet-5-5` or `claude-haiku-5-5`. The `model_info` block in `models.yaml` registers their prices and capability flags when the gateway starts. Without it, cost cannot be computed, and LiteLLM might send parameters these models reject.

When you add a model that LiteLLM does not know, add an entry there. Copy the flags from a similar model in LiteLLM's map. `tests/llm/test_litellm_gateway.py::test_litellm_builds_a_valid_claude_request` checks the request LiteLLM builds.

- **The OpenRouter entries use the same per-token prices as the direct ones.** `tests/llm/test_config_and_usage.py` checks every pair.
- **LiteLLM's own price map stays the bundled one.** When LiteLLM is imported, it downloads its price map from GitHub `main` (unpinned prices, plus a network call with retries at startup), unless `LITELLM_LOCAL_MODEL_COST_MAP=True`.
  - **Any `import core...` sets the variable first** (`core/__init__.py`).
  - **For Backend:** a process that imports `litellm` before anything from `core` must set the variable itself.

### Upgrading LiteLLM

LiteLLM has had compromised PyPI releases, so `pyproject.toml` pins one exact version, and `uv.lock` pins its file hashes. To upgrade:

1. Pick a release that has been on PyPI for **at least two weeks** and is not yanked.
2. Change the pin and run `uv lock`.
3. Run the full test suite, then `pytest -m live`.
4. Check whether LiteLLM now knows our `model_info` models. If it does, compare its flags with ours.

## Limits

The environment profile sets most of these (`core/ops/environments.yaml`; how they apply: [production-config.md](production-config.md)). Values are production unless a column says otherwise.

### Per call
| Limit | Value | What happens past it | Where |
|---|---|---|---|
| Output tokens | the role's `max_tokens` (16000; Architect 24000), capped at the environment's `max_output_tokens` (32,000 in every environment) | the reply is cut off and the call raises `LLMOutputInvalid` at once, with no repair | `models.yaml`, `environments.yaml`, `capped_max_tokens` |
| Input size | `max_input_chars`: 200,000 in staging and production, 400,000 in dev | `LLMInputTooLong` (an `LLMInputError`) before any call | `environments.yaml` |
| Request text (`analyze`) | 1 to 4,000 characters after trimming | `failed` / `invalid_request`, no model call | [backend-integration.md](backend-integration.md) |
| Time per attempt | the role's `timeout_s` (table in [Model roles](#model-roles)) | a timeout is transient: retried on the same model, then the next link | `models.yaml`, `_classify` in `core/llm/litellm_gateway.py` |
| Retries | `num_retries` 2 per link for transient errors (timeouts, 429, connection errors, 5xx) | the next link of the chain; after the last, `LLMUnavailable` | same |

No live gated run has hit the output cap: the E13 gate had no cut-off ([skill-architect.md](skill-architect.md#results)).

### Rate limits (per role, per process)
| | dev | staging | production |
|---|---|---|---|
| Every role (`default_role`): at once / per minute | 4 / 30 | 8 / 60 | 8 / 60 |
| `architect` | as above | 4 / 30 | 4 / 60 |

- **Waiting:** a call waits up to `max_wait_s` (30 s) for a slot, then raises `LLMUnavailable`; the pipeline returns `retry_later`.
- **Per process:** N workers allow N times these numbers. Provider 429s are retried with backoff regardless.
- **The `writer` role** has no entry of its own, so `default_role` applies.

### Budgets and deadlines
| | dev | staging | production | Where it comes from |
|---|---|---|---|---|
| Per skill (`skill_run`) | $5.00 | $1.00 | **$0.50** | AI-20, E17 (#68; before it $3.00 and $1.50) |
| Per step without a `skill_run` (analyze / clarify / design) | $1 / $1 / $4 | $0.20 / $0.20 / $0.60 | $0.10 / $0.10 / $0.30 | same |
| Step deadline (analyze / clarify / design) | 120 / 120 / 600 s | same | same | the latency alerts (`environments.yaml` header) |
| Daily spend for `AILLMSpendRateHigh` | $20 | $30 | $150 | not measured yet: needs real traffic |

- **What the production budget is built from** (E17, `environments.yaml` header): a skill costs median **$0.045**, p95 **$0.094** (n=10, the cited path, writers on Haiku). $0.50 = max(5 x p95, the worst case of 3 Architect attempts on the Opus fallback + the writers + an analyze step on the fallback, about $0.33). Analyze and clarify: 5 x their p95 ($0.0134), rounded up. Design: the rest.
- **Latency measured with it** (E17): median 28.2 s, max 36.9 s per skill, against a target p95 of 75 s.
- **`AISkillCostHigh`** fires above $0.19, 2 x the measured p95 (`ai/ops/alerts.yaml`; $1.20 before #68).
- **Re-measure** (a new E-run) after a change of model, prompt or `reasoning_effort` on a role in the per-skill path ([production-config.md](production-config.md)).
- **Evaluation runs** have their own cap: `--live` needs `--budget-usd`, and the run refuses or stops at it ([experiments.md](experiments.md#adding-an-experiment)).

### Structured output: the grammar-size limit
`complete` sends the `output_model` as a strict JSON schema (`response_format`). The hosts compile it into a grammar, and **a schema with too much structure is refused with HTTP 400**, "the compiled grammar is too large", before any token. No host publishes the limit, so the shapes we send are measured and pinned:

| Schema (`core/agents/spec_draft.py`) | Objects / properties / arrays | Live result | Evidence |
|---|---|---|---|
| full `SkillSpec` | more than the draft | refused by every host | E13, `architect-dev-2026-11-28` (invalid) |
| `SkillSpecDraft` (value constraints dropped) | 12 / 49 / 19 | refused by every host | E13, `architect-dev-2026-11-28-2` (invalid) |
| **`SkillSpecResponse`** (also drops the fields the model never writes) | 9 / 33 / 15 | accepted | a one-request probe on 2026-11-29; E13 gate PASSED 103/103 (PR #44) |
| **`SkillSpecCitedResponse`** (`SkillSpecResponse` + one flat `references` list) | 10 / 37 / 17 | accepted | E15, `architect-dev-2026-11-29-2` |

- **Why trimming works:** in strict mode every field is required, so the grammar grows with the schema's structure (objects, properties, arrays), not with its value constraints. Dropping patterns and lengths alone did not help (the draft row).
- **Nothing is lost:** `enforce` and the full `validate_spec` still run on every reply, and a broken constraint comes back through the repair loop as a coded issue ([skill-architect.md](skill-architect.md)).
- **The shapes are pinned** by `tests/agents/test_spec_draft.py`. Growing either schema needs a new live check.
- **The writers' schemas** are small ([prompts-and-skill-writing.md](prompts-and-skill-writing.md#writer-prompts)). The reference schema was accepted on Haiku in the E17 pilot (`architect-dev-e2e-2026-11-30`).
- **Fallback, documented but not built:** JSON mode (`response_format={"type": "json_object"}`) sends no schema, so there is no grammar; the gateway's schema repair still applies. The same 2026-11-29 probe got HTTP 200 for it, with one unknown field in the first reply.

### Embeddings
- **384 dimensions**, unit length, local model; texts are sent in batches of 128 (see [Embeddings](#embeddings-embed)).
- **No fallbacks** (`models.yaml` refuses them) and `num_retries` 0: a local model has no transient network errors.

## Known failure cases

Each case: what you see, the evidence, and what is done about it. "Open" means nothing in the code handles it yet. Failure cases of individual Skill Architect, writer and evaluation prompts (E13, E15, E17, E18) are in [prompts-and-skill-writing.md](prompts-and-skill-writing.md).

### Grammar too large: HTTP 400 on every host
- **What you see:** every call of a role fails with HTTP 400 on every host (Google, Anthropic, Azure), on Sonnet 5.5 and the Opus 5.5 fallback, with no tokens and no cost. A 400 is not transient, so the gateway moves straight down the chain (`_classify`) and raises `LLMUnavailable` at the end: **it looks like an outage, not a schema problem.** The cause is in the call log's `error_detail`.
- **Evidence:** E13, `architect-dev-2026-11-28` and `architect-dev-2026-11-28-2`, both invalid; the pause rule stopped each after 5 requests. Commits a5430ed and 3cc8cc3.
- **Mitigation:** the trimmed schemas and their pinned shapes ([Structured output](#structured-output-the-grammar-size-limit)), 19ae080 in PR #44; JSON mode as the documented fallback.
- **Status:** fixed for the Architect (E13 gate PASSED, 103 of 103) and the cited path (E15).

### Refusals
- **In the gateway:** a refusal (`finish_reason` `content_filter` or `refusal`, or a content-policy error) moves to the next link. If no link answers, the call raises `LLMRefused`, a subclass of `LLMOutputInvalid`.
  - **A refusal stays a refusal** when a later link is down, or is skipped because `ANTHROPIC_API_KEY` is missing (`MissingApiKey`). Without that, a harmful request in production without the direct key would come back as "try again later". Review F3, commit 667654e, PR #27; `tests/llm/test_litellm_gateway.py::test_a_refusal_stays_a_refusal_when_the_direct_hop_has_no_key` and `::test_a_refusal_stays_a_refusal_when_a_fallback_is_down`.
  - **A missing key with no refusal** is `LLMUnavailable` ("last error MissingApiKey"), raised before any network call (`::test_no_key_fails_before_any_network_call`). The production check refuses a missing `OPENROUTER_API_KEY` and only warns on a missing `ANTHROPIC_API_KEY` (`tests/ops/test_ops.py::test_production_needs_the_openrouter_key_and_warns_about_the_direct_one`).
- **Safety fails closed** (`core/analysis/safety.py`, [refusal-policy.md](refusal-policy.md)):
  - a refusal by the screening model is a block, category `other` (`tests/analysis/test_safety.py::test_screen_model_refusal_means_blocked`);
  - a refusal by the analyzer also blocks, even when the screen allowed (`::test_analyzer_refusal_means_blocked_even_if_screen_allowed`);
  - a screen that cannot run is `SafetyUnavailable`: nothing is generated and the user is asked to retry. `BudgetExceeded` passes through instead.
- **After the screen:** the Architect turns `LLMRefused` into `ArchitectRefused` (`core/agents/architect.py`); the writers turn it into `WriterRefused` (`core/agents/writers/references.py`, `triggers.py`), counted as `writer_refused` in architect runs ([experiments.md](experiments.md#adding-an-experiment)).

### Provider errors, and the pause rule
- **Evidence:**
  - E12, `analyzer-gate-2026-11-24` (invalid): 48 of 100 requests got no prediction, `LLMUnavailable` after the one retry.
  - E9, `safety-all-2026-11-17`: 20 normal requests were not screened (`SafetyUnavailable`); they were screened afterwards with nothing changed (`safety-normal-ids-2026-11-17`).
  - E12, `analyzer-dev-2026-11-24`: 3 provider errors.
- **In the gateway:** transient errors are retried on the same model, then the chain is walked (Sonnet → Opus → direct Sonnet). Each failed attempt logs `error_status` and a sanitised `error_detail` (2026-11-25, [Logging and cost](#logging-and-cost)).
- **In evaluation runs** (each report states the rules):
  - **Retry** (`--retry-errors`, 2026-11-25): a request with no prediction is retried once, at the end.
  - **Validity** (2026-11-25): a run with under 95% of its requests predicted is INVALID (exit 4) and repeated.
  - **Pause** (Architect runs, `--pause-after`, decided 2026-11-26 after the 24 Nov run): after 5 requests in a row end in a provider error, no new request starts (exit 5); `--resume` continues later. It stopped both E13 grammar runs at $0.
- **In production:** the step returns `retry_later` (`provider_unavailable`); the alerts `AILLMErrorRateHigh`, `AILLMErrorRateCritical` and `AILLMAllModelsFailing` fire, with steps in [runbook.md](runbook.md).
- **Since then:** the E12 gate rerun, the E13 gate and the E15 seed run had 0 provider errors.

### Analyzer kind accuracy below the gate (E12)
- **What you see:** the Request Analyzer gets the skill's `kind` (role, task, workflow) wrong in about 1 request in 7.
- **Evidence:** E12, `analyzer-gate-2026-11-28` (prompt `analysis/request` v3, Sonnet 5.5): **Gate FAILED, kind 86%** (< 90%); domain 95% and risk 96% pass. The 14 kind errors (`sets.gate.fields.kind.confusion` in its `.json`): task read as role 8, task as workflow 3, role as task 2, workflow as task 1. The earlier v1 result against the reviewed labels also failed, 88% (E8).
- **Why it matters:** `enforce` copies `kind` and `domain` from the analysis into the spec ([skill-architect.md](skill-architect.md), "Identity"), so a wrong kind ships in the skill. The Architect's own gates build their requests from labels, so they do not see analyzer errors.
- **Mitigation:** none merged. Prompt v3 is what ships (`ai/prompts/analysis/request.md`). AI-05 stays open; no next run is registered in `experiments.yaml` yet. The gate set is not used for tuning.

### Retrieval: sibling subdomains never match
- **What you see:** a skill designed without sources, with no warning, although the store holds passages for its area.
- **Evidence:** E17. In the pilot (`architect-dev-e2e-2026-11-30`), d-07's analyzer named `medical/discharge-instructions`, and the passages are tagged `medical/patient-education`. In Run A (`architect-seed-e2e-2026-11-30`), 7 of the 10 seed skills found no passages end to end.
- **Why:** a passage matches only an equal domain or a path prefix ([retrieval.md](retrieval.md)). The real retriever uses the same rule, also in SQL. Only an empty index adds the `knowledge_unavailable` warning; "nothing found for the domain" does not ([skill-architect.md](skill-architect.md)).
- **Mitigation:** `research` now searches the request's area when its own domain finds nothing (`search_domains`, [skill-architect.md](skill-architect.md)), and an empty result on a filled index adds a `knowledge_not_found` warning. Tested offline only; not yet re-measured end to end (the re-measure after the merge). The AI-12/AI-13 re-gate ran in labels mode (Run B) for this reason, decided before either seed run.

### Prompt-cache hit rate across OpenRouter providers
- **What you see:** the Architect's cache is read on about half of the calls that could read it.
- **Evidence:** E17 Run B (`architect-seed-2026-11-30`, the note in its `experiments.yaml` entry): 5 of the 10 first Architect calls read the cache (about 30% under list price), 5 paid the write premium (about 8% over). OpenRouter spreads calls over hosting providers, each with its own cache. Net saving about $0.004 per skill.
- **Mitigation:** open. Pinning OpenRouter's provider routing could raise the rate (follow-up from E17). The budgets were measured at this rate, so nothing depends on a better one.

### Writers not wired into `RealPipeline.design`
- **What you saw:** the shipped pipeline's design step wrote no reference files (AI-13) and no trigger descriptions (AI-14). Nothing under `core/pipeline/` called the writers. (Backend's adapter calls the trigger writer itself.)
- **Evidence:** E17's follow-ups ([experiments.md](experiments.md)); [production-config.md](production-config.md). The AI-12/AI-13 results (E15, E17) come from the evaluation harness (`evaluation.architect run --writers`), which calls the writers after the Architect.
- **Mitigation:** the reference writer is wired: `RealPipeline.design` writes a file for every reference after the Architect, inside the same budget, usage and deadline, and returns them in `StepResult.reference_files` (`core/pipeline/references.py`). A reference that gets no file is dropped from the spec, with its `uses` and the sources only it cited (`reference_dropped` warning). The production budgets already include the writers' cost (about $0.002 to $0.003 per skill on Haiku). It changes the per-skill path, so it needs a new E-run: not run yet (no live calls in this change).

### Also seen: replies that fail validation, fixed by the repair
- **Evidence:** E12 gate: 14 replies broke `summary:string_too_long`, each fixed by the one repair call (114 calls for 100 requests). E13 gate: 2 Architect repairs in 105 calls.
- **Mitigation:** the gateway's one repair round, then the Architect's own repair loop. `invalid_fields` in the call log names the broken field and rule, never the value.

## Testing with the fake

`FakeGateway` makes no network calls. It still loads and renders the real prompt file, so a broken prompt or wrong inputs fail your test just as they would in production.

```python
import pytest
from core.llm import FakeGateway, LLMUnavailable, use_fake

@pytest.fixture
def fake():
    with use_fake() as gateway:          # installs the fake, restores the old gateway after
        yield gateway

async def test_plan(fake):
    fake.register("architect/plan", {"title": "Data analyst", "steps": ["..."]})
    plan = await build_plan(...)                     # your code calls complete(...)
    assert fake.calls[0].inputs["request"] == "..."  # inspect what was sent

async def test_provider_down(fake):
    fake.register_error("architect/plan", LLMUnavailable("down"), times=1)  # fail once, then answer
    ...
```

The fake answers `complete` in this order:
1. A registered error, `fake.register_error(prompt_id, exc, times=n)`. Leave out `times` to raise on every call.
2. A registered output, `fake.register(prompt_id, dict_or_model)`.
3. A fixture file, `tests/fixtures/llm/<prompt_id>.json`.
4. Otherwise it raises `FakeOutputMissing`.

A canned output that does not match your `output_model` raises `LLMOutputInvalid`, like the real gateway would.

**Production behaviour in the fake (AI-21):**
- `fake.fail_model(model, times=n)` makes a model fail. `complete` then walks the role's real chain from `models.yaml`, logs an error `CallRecord` for each failing link, and answers from the first working one (`fallback=n`, one `call_id`). If every link fails, it raises `LLMUnavailable`.
- `FakeGateway(cost_usd=0.40)` makes every answer cost that much, so skill budgets can be tested.
- The skill budget and the input-size cap apply exactly as in the real gateway.

The fake's `embed` returns deterministic unit vectors computed from a hash of each text. The same text always gives the same vector on every machine, but similar texts do **not** get similar vectors. To fail embedding calls, use `fake.register_error("embed", ...)`.

You can also select the fake for the whole process with `SKILLFORGE_LLM_BACKEND=fake`.

## Logging and cost

Each attempt logs one JSON line on the `skillforge.llm` logger: a retry, a fallback, a repair round or an embedding batch. All attempts of one `complete` or `embed` call share the same `call_id`.

```json
{"call_id": "…", "kind": "complete", "prompt_id": "architect/plan", "prompt_version": 1,
 "model_role": "default", "model": "openrouter/anthropic/claude-sonnet-5.5", "input_tokens": 812,
 "output_tokens": 240, "n_texts": null, "cost_usd": 0.0040, "finish_reason": "stop",
 "latency_ms": 2140.3, "status": "ok", "error_type": null, "attempt": 1,
 "fallback": 0, "skill_run": "job-42"}
```

AI-21 added two fields:
- `fallback`: the position in the role's chain, where 0 is the primary.
- `skill_run`: the id from `skill_run(...)`, so cost per skill can be summed across steps.

Both are additive changes to contract A1, for Track B to approve.

A third optional field, `invalid_fields` (review F4), is set only on an attempt whose reply failed validation: one `"<field path>:<error type>"` per error, e.g. `["summary:string_too_long", "questions:too_short"]`, at most 20. It never holds a value. A path part that isn't a plain identifier or an index becomes `?`, and so does a key the model made up (`"?:extra_forbidden"`). A reply that isn't JSON gives `["(root):json_invalid"]`. Also additive to A1.

Failed attempts that still got a reply (for example an invalid JSON reply) keep their tokens and cost. So you see, and count, everything that was paid for.

**Metadata only.** The log never contains prompt text, inputs, embedded texts, model output or free-text error messages.
- **The one exception (2026-11-25):** a failed attempt records `error_status`, the HTTP status, and `error_detail`.
  - `error_detail` is built only from the provider's structured error JSON (OpenRouter's `error.message`, `error.code`, `metadata.provider_name`, and the upstream `error.type` and `error.message` in `metadata.raw`).
  - In the two message fields, every word of 4+ characters that also occurs in the call's messages or texts becomes `[input]`. Key-like strings become `[key]`. The detail is capped at 300 characters.
  - An error with no structured JSON keeps only the status.
  - Purpose: see why a provider failed, without logging content (`core.llm.usage.provider_error_fields`).
`CallRecord` rejects unknown fields, and `tests/llm/test_logging_privacy.py` fails if any content reaches the log.

To get the cost of a whole run, for example one skill generation, wrap it in `track_usage()`:

```python
from core.llm import track_usage

with track_usage() as usage:
    await generate_skill(...)
print(usage.calls, usage.input_tokens, usage.output_tokens, usage.cost_usd)
```

To see which model answered one call (a fallback such as Opus, or the configured model), wrap it in `record_calls()`: it collects the `CallRecord` of every attempt in the block, and the one with `status == "ok"` names the `model` and its `fallback` position (0 = the configured model). Calls made by concurrent sibling tasks are not collected, so open the block in the task that makes the call. The AI-16 harness uses it for its reports (`evaluation/harness/ledger.py`).

```python
from core.llm import complete, record_calls

with record_calls() as records:
    answer = await complete("evaluation/answer", inputs, GeneratedAnswer)
answered = next(r for r in records if r.status == "ok")
print(answered.model, answered.fallback)
```

**A cost budget for a whole skill (AI-21):** `skill_run`. It is built on `track_usage`, and it also puts the id on every `CallRecord` in the block.

```python
from core.llm import skill_run

with skill_run(job.skill_id, spent_usd=job.cost_so_far, budget_usd=1.50) as run:
    result = await pipeline.design(analyzed)       # failed / budget_exceeded once it is used up
print(run.total_usd)
```

- **Leave out `budget_usd`** and the environment's budget applies (see [production-config.md](production-config.md)).
- **When it stops:** once spent plus this block's cost reaches the budget, the next attempt raises `BudgetExceeded` before calling. A call already running finishes and is counted, so at most one call overruns.

## Live tests

`tests/llm/test_live.py` calls the real providers and costs a few cents. These tests **never run in the normal test run**, because `pyproject.toml` sets `-m 'not live'`.

**Every other test is also guarded** (`tests/conftest.py`):
- it gets the fake LLM backend, because the real default loads `ai/.env` and would make a forgotten call paid. Tests marked `model` keep the real backend, because the local embedding model runs through it;
- it has no outbound network: any DNS lookup or connection that isn't loopback raises `OSError`. Tests marked `pgvector` keep the network for their database.
- Only a test marked `live` gets both the real backend and the network.

Run the live tests on purpose:

```bash
.venv/Scripts/python -m pytest -m live -v
```

Each one is also skipped when its key (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY`) is missing. The Claude test checks AI-02's "done when": one log line with model, tokens and `cost_usd`.

## Changing these contracts

The `complete` / `embed` signatures, the prompt file format, the error classes and the `embedding` dimensions are contracts A1 and A2.
They change only by a PR that both Track A and Track B approve.
