# The LLM budget runs out

Index: [README.md](README.md). On-call policy: [../oncall.md](../oncall.md). The budget layers:
[../monitoring.md, Alerts and where they go](../monitoring.md#alerts-and-where-they-go).

## What it means
Model calls cost money on the demo's OpenRouter key. There are four limits, from soft to hard. Each one has its
own alert and runbook:

| Layer | Alert | What happens |
|---|---|---|
| 1. Spend is running fast | `AILLMSpendRateHigh` (page), `AISkillCostHigh` (ticket) | Nothing stops yet ([AI runbook](../../ai/docs/ai/runbook.md#aillmspendratehigh)) |
| 2. The demo key is near its credit | `OpsDemoKeySpendHigh` (ticket) | Nothing stops yet ([alerts/opsdemokeyspendhigh.md](alerts/opsdemokeyspendhigh.md)) |
| 3. A skill used up its own budget | `AIBudgetExceeded` (ticket) | That skill stops with `budget_exceeded`; the user sees "please narrow it down" ([AI runbook](../../ai/docs/ai/runbook.md#aibudgetexceeded)) |
| 4. **The key's credit is gone** | None of ours: OpenRouter refuses the calls | **Every live call fails.** `AILLMErrorRateCritical` and `AILLMAllModelsFailing` fire, and no skill is made |

This page is for layers 2 and 4: the demo can't keep making live calls.

## How to check
1. **OpenRouter's usage page for the key is the truth.** It shows the credit left, the limit, and spend by model.
   Our metrics can under-count: spend logged while `ai-metrics` was down is missing.
2. In Grafana, *SkillForge AI: models and cost*: spend by model and role. Is one model, or fallbacks, behind it?
3. Errors after the credit ran out: the worker's log (`demo.sh logs worker`) shows the provider's refusals
   (payment or credit errors), and the AI error-rate alerts fire.
4. **Is the spend expected?** A rehearsal, a load test, `monitor.sh test-cost` (synthetic, not counted). Or not:
   then see "When to escalate".

## How to fix
1. **Right away, with no money spent:** run the demo in fake mode. `DEMO_LLM_MODE=fake bash devops/demo/demo.sh`
   uses AI's canned examples and calls no model. Say so in the room if it's a live demo.
2. **More credit:** the key owner raises the key's limit at OpenRouter. Then set `DEMO_KEY_LIMIT_USD` in `.env` to
   the new limit, so `OpsDemoKeySpendHigh` warns at 80% of it again, and run `monitor.sh up`.
3. **Spend jumped:** fix the cause before adding credit, or the new credit goes the same way. Follow the AI cost
   alerts' runbooks (fallback storm, repairs, abuse).
4. **Never** move the demo onto the main key to keep going. The demo key's small limit is what caps a mistake.

## When to escalate
- Adding credit costs money, so the key owner decides (DevOps, OPS-17); the on-call doesn't.
- Spend nobody can explain: treat the key as leaked ([leaked-secret.md](leaked-secret.md)), rotate it, and tell
  the AI lead.
- A live demo is affected: tell the backup and update the status issue ([../oncall.md](../oncall.md)).
