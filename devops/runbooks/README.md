# Runbooks (OPS-18)

What to do when something goes wrong. For the people on call: [../oncall.md](../oncall.md). For the flow of
an incident and the postmortem template: [../incidents/README.md](../incidents/README.md).

Every runbook answers four questions: **what it means, how to check, how to fix, when to escalate.**

- The alert runbooks are linked from the alert itself: the Telegram message's "Runbook:" line opens it on
  `main`. A runbook added on a branch opens from Telegram only after it reaches `main`.
- `devops/monitoring/check_runbooks.py`, run by the `monitoring` workflow, fails when an alert has no runbook,
  its link or anchor is broken, the table below misses an alert, or a DevOps runbook lacks one of the four
  sections.

## Alerts

Each rule's `runbook_url` must point to the runbook in its row. AI-21's alerts are AI's
(`ai/ops/alerts.yaml`, runbook `ai/docs/ai/runbook.md`); DevOps' are in `devops/monitoring/rules/ops.yaml` and `autoscale.yaml` (OPS-20),
with one file each in [alerts/](alerts/).

| Alert | Severity | Team | Runbook |
|---|---|---|---|
| `AILLMErrorRateHigh` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#aillmerrorratehigh) |
| `AILLMErrorRateCritical` | page | ai | [AI runbook](../../ai/docs/ai/runbook.md#aillmerrorratecritical) |
| `AILLMAllModelsFailing` | page | ai | [AI runbook](../../ai/docs/ai/runbook.md#aillmallmodelsfailing) |
| `AIFallbackRateHigh` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#aifallbackratehigh) |
| `AILatencyHigh` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#ailatencyhigh) |
| `AIArchitectLatencyHigh` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#aiarchitectlatencyhigh) |
| `AIUnpricedModel` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#aiunpricedmodel) |
| `AILLMSpendRateHigh` | page | ai | [AI runbook](../../ai/docs/ai/runbook.md#aillmspendratehigh) |
| `AISkillCostHigh` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#aiskillcosthigh) |
| `AIBudgetExceeded` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#aibudgetexceeded) |
| `AISkillCostDrift` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#aiskillcostdrift) |
| `AISafetyUnavailable` | page | ai | [AI runbook](../../ai/docs/ai/runbook.md#aisafetyunavailable) |
| `AISafetyBlockRateDrift` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#aisafetyblockratedrift) |
| `AIInjectionRejectionsSpike` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#aiinjectionrejectionsspike) |
| `AIDesignFailureDrift` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#aidesignfailuredrift) |
| `AIQualitySamplingStopped` | ticket | ai | [AI runbook](../../ai/docs/ai/runbook.md#aiqualitysamplingstopped) |
| `AIAlertPipelineTest` | test | ai | [AI runbook](../../ai/docs/ai/runbook.md#aialertpipelinetest) |
| `ServiceDown` | page | ops | [alerts/servicedown.md](alerts/servicedown.md) |
| `QueueBacklog` | ticket | ops | [alerts/queuebacklog.md](alerts/queuebacklog.md) |
| `APIErrorRateHigh` | page | ops | [alerts/apierrorratehigh.md](alerts/apierrorratehigh.md) |
| `AIMetricsExporterDown` | ticket | ops | [alerts/aimetricsexporterdown.md](alerts/aimetricsexporterdown.md) |
| `OpsScrapeTargetDown` | ticket | ops | [alerts/opsscrapetargetdown.md](alerts/opsscrapetargetdown.md) |
| `OpsDemoKeySpendHigh` | ticket | ops | [alerts/opsdemokeyspendhigh.md](alerts/opsdemokeyspendhigh.md) |
| `OpsQueueWaitHigh` | ticket | ops | [alerts/opsqueuewaithigh.md](alerts/opsqueuewaithigh.md) |
| `OpsAutoscalerFailing` | ticket | ops | [alerts/opsautoscalerfailing.md](alerts/opsautoscalerfailing.md) |

**Adding an alert:** add its rule with a `runbook_url`, write its runbook (for DevOps, a file in `alerts/` with
the four sections), and add its row here. `check_runbooks.py` fails until all three are there.

## Without an alert

| Situation | Runbook |
|---|---|
| The demo doesn't come up on Codespaces | [demo-codespaces.md](demo-codespaces.md) |
| A secret leaked (a key, a token) | [leaked-secret.md](leaked-secret.md) |
| The LLM budget runs out (the demo key's credit) | [llm-budget.md](llm-budget.md) |
| Data is lost or damaged, and you need a restore | [backup-restore.md](backup-restore.md) (OPS-12) |
| The AWS staging host lost data, or is gone: restore from its daily backup in S3 | [staging-restore.md](staging-restore.md) |

**When to restore**, before you open the restore runbook:
- the local database or buckets lost data, for example after `docker compose down -v` or `demo.sh reset`;
- a migration or a script damaged data, and fixing it forward is harder than going back to a backup.

Not for a container that is merely down: restart it instead (the runbooks above). A restore needs a backup
taken *before* the damage; the restore runbook says how to check one, and how to restore into a scratch project
first.

## Status

- **Live:** the *SkillForge status* dashboard in Grafana (`monitor.sh status` prints the URL). It shows each
  service, each monitoring target, and the alerts firing now.
- **For people outside the on-call group:** the pinned GitHub issue "SkillForge status", updated by the on-call
  ([../oncall.md, Status issue](../oncall.md#status-issue)).
