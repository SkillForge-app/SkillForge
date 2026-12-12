# QueueBacklog (ticket, team ops)

Rule: `devops/monitoring/rules/ops.yaml`. Index: [../README.md](../README.md). On-call policy: [../../oncall.md](../../oncall.md).

## What it means
More than 20 jobs have waited in an RQ queue (`rq:queue:*` in Redis) for 10 minutes. The workers are down,
stuck, or too few for the load. Users wait longer for their skills. The threshold is provisional until Backend's
real load is known.

## How to check
1. Which queue: the alert's `key` label.
2. Is the worker running? `bash devops/demo/demo.sh status`, then `bash devops/demo/demo.sh logs worker`.
3. Is the queue still growing? In Grafana, *SkillForge services* → "Queue depth". In Prometheus:
   `redis_key_size{key=~"rq:queue:.*"}`.
4. Are model calls slow? In Grafana, *SkillForge AI: models and cost*, the latency and error panels. Slow calls
   back the queue up. If they are slow, that's [AILatencyHigh](../../../ai/docs/ai/runbook.md#ailatencyhigh) or a
   provider issue.

## How to fix
1. The worker is down or crash-looping: restart it (`docker compose --profile worker restart worker`), and read
   its last error.
2. The load is real: start more worker processes. AI's rate limits are per process, so total provider calls grow
   with the number of workers. Check the provider limits first.
3. The jobs are stuck on a provider: follow the AI alert that fires with it (error rate, latency).

## When to escalate
- The worker itself fails (code errors in its log): Backend, who own the worker. Open an issue.
- The backlog comes from model calls: the AI lead.
- It's still growing after an hour, or users see errors: tell the backup and treat it as an incident.
