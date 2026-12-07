# AIMetricsExporterDown (ticket, team ops)

Rule: `devops/monitoring/rules/ops.yaml`. Index: [../README.md](../README.md). On-call policy: [../../oncall.md](../../oncall.md).

## What it means
Prometheus has been unable to scrape `ai-metrics` for 5 minutes. That service turns the AI services' logs into
AI-21's metrics, so **every AI alert is blind**: errors, spend, budget and safety alerts cannot fire. Nothing is
broken for users yet, but nothing would warn you if it were.

## How to check
1. `bash devops/monitoring/monitor.sh status`: is `ai-metrics` up? Are the other targets?
2. `bash devops/monitoring/monitor.sh logs ai-metrics docker-socket-proxy`: `ai-metrics` reads container logs
   through the socket proxy, so look at both.
3. In Prometheus: `up{job="ai-metrics"}`.

## How to fix
1. `bash devops/monitoring/monitor.sh up` recreates what is missing.
2. Its image changed (`ai-metrics` runs on `skillforge-ai:local`, `devops/docker/python.Dockerfile`'s `ai`
   target): `monitor.sh up` rebuilds it; by hand, `docker compose -f compose.yaml -f
   devops/monitoring/compose.monitoring.yaml --profile monitoring build ai-metrics`.
3. A restart does not count the events logged while it was down. Spend in that window is missing from the cost
   panels and from `OpsDemoKeySpendHigh`; OpenRouter's usage page is the truth.

## When to escalate
- Down for more than an hour, or on a demo day: tell the backup. Until it is back, the on-call watches spend on
  OpenRouter's usage page by hand.
- The exporter fails on AI's log format (a Python error in its log): the AI lead. The exporter imports AI's own
  aggregator (`ai/core/ops/metrics.py`).
