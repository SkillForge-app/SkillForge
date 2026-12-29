# APIErrorRateHigh (page, team ops)

Rule: `devops/monitoring/rules/ops.yaml`. Index: [../README.md](../README.md). On-call policy: [../../oncall.md](../../oncall.md).

## What it means
For 5 minutes, more than 5% of the API's answers were server errors (`5xx`), while it served at least one request
every 10 seconds. The numbers come from Backend's own `/metrics` (`http_requests_total`, by `handler` and status
group). Users see failures: in the web app, a `/api/...` call fails. The threshold is provisional.

`ServiceDown` covers an API that doesn't answer `/health` at all. This alert fires while `/health` still answers
but real requests fail.

## How to check
1. Grafana → **SkillForge services** → the API row: which `handler` (route) returns `5xx`, and since when.
2. In Prometheus: `sum by (handler) (rate(http_requests_total{job="api",status="5xx"}[5m]))`.
3. The API's log around that time: `bash devops/compose/integration-day.sh logs api` (or `docker compose logs api`).
   A traceback names the cause.
4. Its dependencies: `docker compose ps postgres redis objectstore`, and `curl -s http://127.0.0.1:8000/ready`
   (`503` means PostgreSQL or Redis is unreachable).

## How to fix
1. PostgreSQL or Redis down (`/ready` answers `503`): bring it back (`docker compose up -d postgres redis`); the
   errors stop by themselves.
2. Only download links fail (`handler` is the download-link route): the object store. See
   `docker compose --profile objectstore logs objectstore`, and its keys in `.env` (devops/compose.md, "Object
   storage").
3. Errors started right after a new Backend pin or a migration: go back to the previous pin in
   `devops/release/sources.env` and run integration day again. Never downgrade the database by hand: restore
   from the backup taken before the migration ([../backup-restore.md](../backup-restore.md)).
4. Anything else: `docker compose restart api`, then watch the rate fall in Grafana.

## When to escalate
- Still firing 15 minutes after the fixes above: page Backend's owner (the route's code is theirs).
- On a demo day: tell the presenter at once, and keep the demo to the parts that still work.
