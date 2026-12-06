# AI services runbook (AI-21)

What each AI alert means and what to do. The rules are in `ai/ops/alerts.yaml` and the metrics they read in `ai/ops/metrics.yaml`. Both come from the metadata-only JSON logs (`core/ops/logs.py`), which never hold request or page text.
- **Severity:** `page` wakes the on-call (OPS-18); `ticket` goes to the AI team's queue; `test` only proves routing.
- **Escalation:** the AI lead. For provider accounts, keys and credits, DevOps (OPS-05, OPS-17).
- **On call:** who answers a page, how fast, and the handover: `devops/oncall.md` (OPS-18). Incidents and postmortems: `devops/incidents/`. Each section below has **Means**, **Check**, **Do** and **Escalate**; DevOps' `check_runbooks.py` checks them.

## First checks for any AI alert
1. **Which role and model?** The labels on the alert. In the logs, look at `logger=skillforge.llm` records:
   - `model_role`, `model`
   - `fallback` (0 = the primary model)
   - `status`, `error_type`
   - `finish_reason`, `latency_ms`, `cost_usd`
2. **Is it the provider?** Check OpenRouter's status page and the account's credits. Then check Anthropic's status page.
3. **Did something change?** A deploy, a prompt version (`prompt_version` in the records), `ai/core/llm/models.yaml`, or `ai/core/ops/environments.yaml`.
4. **The startup check:** `python -m core.ops check --env production` on the host. It lists missing keys or a wrong backend without printing secrets.

## The levers
| Lever | How | Effect |
|---|---|---|
| Switch a role's model | `SKILLFORGE_MODEL_<ROLE>=<provider>/<model>` (e.g. `SKILLFORGE_MODEL_ARCHITECT=anthropic/claude-sonnet-5-5`), then restart | Bypasses a failing model or OpenRouter. Use only models with a `model_info` price in `models.yaml` |
| Direct-API hop | Set `ANTHROPIC_API_KEY` (secret manager) | Enables the last link of every chain, for an OpenRouter outage |
| Change a budget or rate limit | Edit `ai/core/ops/environments.yaml` (by PR), redeploy | Budgets are in USD per skill and per step; rate limits are per process |
| Pause ingest | Stop the DE-05 job | No new chunks enter the index |

---

### AILLMErrorRateHigh
- **Means:** more than 10% of one role's model attempts failed for 10 minutes. Retries and fallbacks usually hide this from users, but each failure costs latency, and fallbacks cost more.
- **Likely causes:** provider trouble (rate limits, 5xx); `MissingApiKey` (a key was removed); `LLMOutputInvalid` (a model or prompt change makes replies fail validation).
- **Check:** *SkillForge AI: models and cost* → "Error ratio, by role", for the role in the alert. In Prometheus: `sum by (role) (rate(skillforge_llm_attempts_total{status="error"}[10m])) / sum by (role) (rate(skillforge_llm_attempts_total[10m]))`. In the logs: `skillforge.llm` records with `status: "error"`, grouped by `error_type`.
- **Do:**
  1. Group the errors by `error_type`.
  2. `RateLimitError`: lower the role's `requests_per_minute`, or ask DevOps to raise the provider limit.
  3. `LLMOutputInvalid`: group the records by `invalid_fields` to see which rule fails, then compare `prompt_version` and the model with the last good period, and roll back.
  4. Missing key: restore the secret.
- **Escalate:** still above 10% after an hour, or rising towards 25% (AILLMErrorRateCritical): the AI lead. A provider rate limit or a key: DevOps.

### AILLMErrorRateCritical
- **Means:** more than 25% of a role's attempts are failing. The chain may soon be exhausted.
- **Check:** as AILLMErrorRateHigh, over 5 minutes. Does AILLMAllModelsFailing fire too? Then the chain is exhausted.
- **Do:**
  1. Follow AILLMErrorRateHigh, but act now.
  2. If the primary model is the problem, switch the role to its first fallback with `SKILLFORGE_MODEL_<ROLE>`.
- **Escalate:** it's a page: the AI lead at once, and the backup if there's no ack in 15 minutes (`devops/oncall.md`). Provider accounts and credits: DevOps.

### AILLMAllModelsFailing
- **Means:** more than 5% of pipeline steps return `retry_later` with `provider_unavailable` (every model in a role's chain failed) or `deadline_exceeded` (a step passed its deadline), so users' jobs are being retried.
- **Likely causes:** an OpenRouter outage with no `ANTHROPIC_API_KEY` for the direct hop; exhausted credits; a revoked key; with `deadline_exceeded`, slow providers (`step_timeout_s`: the cut-off calls are logged with `error_type: "CancelledError"`).
- **Check:** *SkillForge AI: models and cost* → "Pipeline steps per hour, by step and outcome". In Prometheus, `sum by (error_code) (rate(skillforge_step_total{status="retry_later"}[10m]))` tells `provider_unavailable` from `deadline_exceeded`. Then OpenRouter's status page and the key's credits.
- **Do:**
  1. Check OpenRouter's status and credits. If the records show `CancelledError`, the provider is slow rather than down: see AILatencyHigh.
  2. Set `ANTHROPIC_API_KEY` to enable the direct hop.
  3. If Anthropic is down too, post on the status page (OPS-18). Jobs are retried by BE.
- **Escalate:** it's a page and users' jobs are being retried: the AI lead at once. Credits, keys and `ANTHROPIC_API_KEY` in the secret store: DevOps. Still firing 15 minutes after the ack: declare an incident (`devops/incidents/README.md`).

### AIFallbackRateHigh
- **Means:** more than 5% of a role's attempts use a fallback model. Users are fine, but Opus costs about 2x Sonnet, so spend rises.
- **Check:** *SkillForge AI: models and cost* → "Fallback ratio, by role" and "Spend per hour, by model". In the logs: records with `fallback` other than 0, and the primary model's `error_type` just before them.
- **Do:**
  1. Find why the primary fails (AILLMErrorRateHigh).
  2. If it will last hours, decide with the AI lead: accept the cost, or temporarily switch the role.
  3. Watch AILLMSpendRateHigh.
- **Escalate:** lasting more than a few hours: the AI lead decides whether to accept the cost or switch the role.

### AILatencyHigh
- **Means:** p95 latency of a role (other than the architect) is above 30 s.
- **Likely causes:** provider slowness; retries with backoff; local rate limiting queueing calls (`max_wait_s`).
- **Check:** *SkillForge AI: models and cost* → "p95 latency of successful calls, by role", and "Calls per second, by role" against the step rate (more calls per step means retries). In the logs: `latency_ms`, and waits on the local rate limit.
- **Do:**
  1. Check whether attempts per call rose (retries).
  2. Check whether the role's `max_concurrency` is saturated. If it is, raise it, or add workers.
- **Escalate:** the provider stays slow for over an hour: the AI lead. Steps failing on their deadline (`deadline_exceeded`, AILLMAllModelsFailing): handle it as that page.

### AIArchitectLatencyHigh
- **Means:** p95 Skill Architect call latency is above 180 s (its timeout is 300 s).
- **Check:** *SkillForge AI: models and cost* → "p95 latency of successful calls, by role", the `architect` line. In the logs: the architect records' `output_tokens` and `finish_reason` (replies near `max_tokens`).
- **Do:**
  1. As for AILatencyHigh.
  2. Check `output_tokens`: long thinking or near `max_tokens` replies. AI-20 tunes `reasoning_effort`.
- **Escalate:** the AI lead (AI-20 tunes `reasoning_effort`). Close to the 300 s timeout, failures follow: watch AILLMErrorRateHigh.

### AIUnpricedModel
- **Means:** successful calls logged `cost_usd: null`, so spend, budgets and cost alerts under-count.
- **Likely cause:** a role was switched to a model without a `model_info` price, and OpenRouter didn't report a cost.
- **Check:** *SkillForge AI: models and cost* → "Unpriced calls, 24 h". In the logs: successful records with `cost_usd: null`, grouped by `model`.
- **Do:** add the model's price to `model_info` in `models.yaml` (from the provider's pricing page), or switch back.
- **Escalate:** the AI lead adds the price, by PR. Until then the spend alerts under-count, so DevOps watches the key's spend on OpenRouter's usage page.

### AILLMSpendRateHigh
- **Means:** model spend in the last hour is over 3x the hourly share of the daily budget ($150 / 24 × 3 = $18.75).
- **Likely causes:** a traffic spike; a fallback storm (Opus); a loop of repairs; abuse.
- **Check:** *SkillForge AI: models and cost* → "Spend, last hour" and "Spend per hour, by model". In Prometheus: `sum by (role, model) (increase(skillforge_llm_cost_usd_total[1h]))`. OpenRouter's usage page is the truth.
- **Do:**
  1. Split the spend by role and model (`skillforge_llm_cost_usd_total`), and steps by `skill_run`.
  2. For a fallback storm, see AIFallbackRateHigh.
  3. For abuse, BE rate-limits the users.
  4. Coordinate with OPS-17's budget alerts.
- **Escalate:** it's a page: the AI lead at once. The key's credit and limits: DevOps (`devops/runbooks/llm-budget.md`). Abusive users: Backend. Spend nobody can explain: treat the key as leaked (`devops/runbooks/leaked-secret.md`).

### AISkillCostHigh
- **Means:** p95 cost per skill is above $0.19, twice its measured p95 ($0.094, AI-20's E17 runs). Skills cost far more than measured; the $0.50 production budget is next, and skills over it stop with `budget_exceeded`.
- **Check:** *SkillForge AI: models and cost* → "Cost per skill (whole skill, at its design step)". In the logs: the `skillforge.pipeline` records of the most expensive `skill_run`s.
- **Do:**
  1. Look at the expensive runs' steps (`skillforge.pipeline` records by `skill_run`): many design attempts (repairs) or fallback models?
  2. Raise the budget only with the AI lead, by PR to `environments.yaml`.
- **Escalate:** the AI lead. A budget changes only with the AI lead, by PR.

### AIBudgetExceeded
- **Means:** skills stopped with `failed` / `budget_exceeded` in the last hour. Users saw "please narrow it down".
- **Check:** *SkillForge AI: models and cost* → "Budget stops, 24 h". In Prometheus: `sum(increase(skillforge_step_total{error_code="budget_exceeded"}[1h]))`. In the logs: the stopped runs' `spent_usd` against their budget.
- **Do:**
  1. A few a day can be normal (huge requests).
  2. A burst means the cost per skill rose (see AISkillCostHigh), or BE passes a wrong `spent_usd`.
- **Escalate:** a burst: the AI lead. A wrong `spent_usd` passed in by the API: Backend.

### AISkillCostDrift
- **Means:** the median cost per skill is 1.5x its 7-day level for an hour.
- **Likely causes:** a prompt or model change; more repairs; fallbacks.
- **Check:** *SkillForge AI: models and cost* → "Cost per skill" over 7 days. In the logs: `prompt_version`, models and attempts per design, this week against last week.
- **Do:** compare `prompt_version`, models and attempts per design with last week, and roll back the change if it isn't intended.
- **Escalate:** the AI lead, who decides whether to roll back.

### AISafetyUnavailable
- **Means:** more than 25% of safety-screen calls fail. Unscreened requests never proceed, so users get `retry_later`.
- **Check:** *SkillForge AI: models and cost* → "Error ratio, by role", the `safety` line, and a drop in "Safety decisions per hour, by verdict". In the logs: the safety role's records, by `error_type`.
- **Do:**
  1. Treat it as AILLMErrorRateCritical for the `safety` role.
  2. **Never** bypass the screen.
- **Escalate:** it's a page, and no request proceeds: the AI lead at once. Still firing 15 minutes after the ack: declare an incident (`devops/incidents/README.md`). Never bypass the screen to recover.

### AISafetyBlockRateDrift
- **Means:** the share of blocked requests is more than 2x its 7-day level (at least 5 blocks in the hour).
- **Likely causes:** an attack wave or abuse; or a model or prompt change that over-blocks.
- **Check:** *SkillForge AI: models and cost* → "Safety decisions per hour, by verdict". In Prometheus: `sum by (category) (increase(skillforge_safety_decisions_total{verdict="block"}[1h]))`.
- **Do:**
  1. Split the blocks by `category` (`skillforge_safety_decisions_total`).
  2. One category spiking with normal traffic: likely abuse, so tell BE (rate limits) and the AI lead.
  3. All categories rising after a change: likely over-blocking, so check `prompt_version` and the model, and run the AI-06 evaluation.
- **Escalate:** likely abuse: Backend (rate limits) and the AI lead. Over-blocking after a change: the AI lead.

### AIInjectionRejectionsSpike
- **Means:** pages rejected for prompt injection (`reason="injection"`, AI-19) in the last hour are over 3x the usual rate (at least 3).
- **Likely causes:** a crawled site started serving injections; a rule false-positive after a change to `injection_guard.py`.
- **Check:** *SkillForge AI: models and cost* → "Ingested pages per hour, by reason". In the logs: `ingest_page` records with `reason` `injection`, grouped by `host`.
- **Do:**
  1. Group the `skillforge.knowledge` `ingest_page` records by `host`.
  2. One host: pause crawling it (DE-04) and review its quarantine entries (codes and hashes, no text).
  3. Many hosts at once after a deploy: suspect a rule regression, and run `python -m evaluation.injection report --split dev`.
- **Escalate:** one host: Data Engineering, to pause crawling it (DE-04). Many hosts after a deploy: the AI lead (`injection_guard.py`).

### AIDesignFailureDrift
- **Means:** design steps failing with `invalid_spec` are over 2x their 7-day rate.
- **Check:** *SkillForge AI: models and cost* → "Pipeline steps per hour, by step and outcome", the `design` step with `invalid_spec`. In the logs: the Architect's `prompt_version`, model and `invalid_fields`.
- **Do:**
  1. Check the Architect's `prompt_version` and model.
  2. Check `validate_spec` changes (SkillSpec, Track B).
  3. Roll back the change if it isn't intended.
- **Escalate:** the AI lead.

### AIQualitySamplingStopped
- **Means:** no published spec was sampled for the AI-16 judge in 24 h, despite 100+ designs.
- **Check:** in Prometheus: `sum(increase(skillforge_quality_samples_total[24h]))` and the designs in the same 24 h. In the running profile: `quality_sample_rate`.
- **Do:** check `quality_sample_rate` in the running profile (`SKILLFORGE_ENV`) and the `skillforge.quality` logger's shipping.
- **Escalate:** the AI lead (AI-16).

### AIAlertPipelineTest
- **Means:** nothing is wrong. This rule always fires, so DevOps can prove that AI alerts reach the on-call channel (OPS-10's done-when, and AI-21's).
- **Check:** the `[TEST]` message reached the on-call Telegram group within about 2 minutes of `monitor.sh test`.
- **Do:** confirm it arrived, then silence it.
- **Escalate:** it didn't arrive: DevOps (`devops/monitoring.md`, Troubleshooting). It arrives outside a test: its silence was lost, and `monitor.sh up` restores it.
