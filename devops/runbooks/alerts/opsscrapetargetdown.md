# OpsScrapeTargetDown (ticket, team ops)

Rule: `devops/monitoring/rules/ops.yaml`. Index: [../README.md](../README.md). On-call policy: [../../oncall.md](../../oncall.md).

## What it means
Prometheus has been unable to scrape a monitoring target other than `ai-metrics` for 5 minutes. The `job` label
says which: `alertmanager`, `redis` (the redis exporter), `blackbox-exporter`, or `prometheus` itself. That
target's alerts are blind:
- `redis`: `QueueBacklog` cannot fire;
- `blackbox-exporter`: `ServiceDown` cannot fire;
- `alertmanager`: alerts may not reach Telegram at all.

## How to check
1. `bash devops/monitoring/monitor.sh status`: the targets and their state.
2. `bash devops/monitoring/monitor.sh logs <service>`, for the service named in `job`.
3. In Prometheus: `up == 0`, or Status → Targets for the last scrape error.

## How to fix
1. `bash devops/monitoring/monitor.sh up` recreates stopped or missing containers.
2. `redis` down: is the stack's own `redis` running (`docker compose ps redis`)? The exporter needs it.
3. A container hits its memory cap (OOM in `docker inspect`, restarts in `monitor.sh status`): see the caps in
   `devops/monitoring.md`, "Measured".

## When to escalate
- `alertmanager` down on a demo day: tell the backup at once. Pages may not arrive, so watch Grafana by hand until
  it is back.
- Anything else down for more than a day: open an issue for DevOps.
