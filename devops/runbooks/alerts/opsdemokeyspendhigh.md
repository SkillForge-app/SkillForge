# OpsDemoKeySpendHigh (ticket, team ops)

Rule: `devops/monitoring/rules/ops.yaml` (OPS-17). Index: [../README.md](../README.md). On-call policy: [../../oncall.md](../../oncall.md).

## What it means
Real model spend over the last 7 days is above 80% of `DEMO_KEY_LIMIT_USD` (`.env`; the demo guide's key has
$3). The demo's OpenRouter key is close to its credit limit. After that limit, **every live model call fails**
and the demo stops making skills. Synthetic spend from `monitor.sh test-cost` is left out.

## How to check
1. In Grafana, *SkillForge AI: models and cost*: the spend panels, by model. Is one model, or a fallback storm,
   behind it?
2. In Prometheus: `sum(increase(skillforge_llm_cost_usd_total{model!~"ops-test/.*"}[7d]))` against
   `skillforge_ops_demo_key_limit_usd`.
3. **OpenRouter's usage page for the key is the truth.** Spend logged while `ai-metrics` was down is not counted
   here.

## How to fix
Follow [llm-budget.md](../llm-budget.md). In short:
1. Before a demo: raise the key's credit limit at OpenRouter, and `DEMO_KEY_LIMIT_USD` in `.env` to match.
2. Or run the demo in fake mode: `DEMO_LLM_MODE=fake bash devops/demo/demo.sh`.
3. If spend jumped, find why first (AI-21's cost alerts, fallbacks), or the new credit goes the same way.

## When to escalate
- Raising the limit means paying, so it's the key owner's decision (DevOps, OPS-17), not the on-call's.
- Spend that no one can explain: the AI lead, and treat it as a possible leaked key
  ([leaked-secret.md](../leaked-secret.md)).
