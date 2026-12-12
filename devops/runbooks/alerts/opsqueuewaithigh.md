# OpsQueueWaitHigh (ticket, team ops)

Rule: `devops/monitoring/rules/autoscale.yaml`. Index: [../README.md](../README.md). On-call policy: [../../oncall.md](../../oncall.md).
How the autoscaler works and the target: [../../autoscale/README.md](../../autoscale/README.md).

## What it means
Jobs in a queue (the `queue` label: `skills` = design and benchmark runs, `compile` = compile runs) wait longer
than the 30 s target for a worker: more than 5% of the jobs that started in the last 10 minutes waited 30 s or
more, or one job has been waiting more than 30 s, and it has lasted 5 minutes. Users see their run sit as
"queued". Only measured while the autoscaler runs (OPS-20).

## How to check
1. Workers and the autoscaler's view: `bash devops/autoscale/autoscale.sh status`. In Prometheus:
   `skillforge_autoscaler_replicas`, `skillforge_autoscaler_desired_replicas` and
   `skillforge_autoscaler_max_replicas` for the service (`worker` for `skills`, `compile-worker` for `compile`).
2. Why it holds: `sum by (action, reason) (increase(skillforge_autoscaler_decisions_total{service="worker"}[10m]))`.
   - `at_max`: more work than the maximum: the load is above what the target was set for.
   - `config_mismatch`, or `skillforge_autoscaler_scale_errors_total` rising: it can't scale; that is also
     [opsautoscalerfailing.md](opsautoscalerfailing.md).
   - `disabled`: someone set `AUTOSCALE_ENABLED=false`.
   - `not_running`: the worker service has no container at all.
3. Workers up but jobs don't start: are the workers healthy (`docker compose ps worker compile-worker`), and do
   jobs finish? A worker stuck on a slow provider looks busy forever; check the AI latency panels
   ([AILatencyHigh](../../../ai/docs/ai/runbook.md#ailatencyhigh)).
4. p95 wait now: `histogram_quantile(0.95, sum by (le, queue) (rate(skillforge_queue_wait_seconds_bucket[10m])))`.

## How to fix
1. `at_max` and the load is real: raise the maximum (`AUTOSCALE_WORKER_MAX` or `AUTOSCALE_COMPILE_MAX`) and
   restart the autoscaler (`bash devops/autoscale/autoscale.sh up`). For `worker`, check the provider's rate
   limits first: AI's limits are per process, so the provider sees workers × limits.
2. The autoscaler is down or disabled: start it (`bash devops/autoscale/autoscale.sh up`), or scale by hand
   meanwhile: `docker compose --profile worker up -d --no-deps --no-recreate --scale worker=4 worker`.
3. Workers are stuck or crash-looping: restart them and read their last error, as in
   [queuebacklog.md](queuebacklog.md).

## When to escalate
- The workers fail with code errors: Backend, who own the workers. Open an issue.
- The wait comes from slow model calls: the AI lead.
- Raising the maximum is not possible on this host (memory, CPU, provider limits): DevOps lead; it is a capacity
  decision for OPS-16 (README.md, "On a real host later").
