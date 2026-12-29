# ServiceDown (page, team ops)

Rule: `devops/monitoring/rules/ops.yaml`. Index: [../README.md](../README.md). On-call policy: [../../oncall.md](../../oncall.md).

## What it means
`api` or `web` is running but its health probe has failed for 2 minutes (`GET /health` on the API, `GET /` on
the web app, through the `blackbox` exporter). Users, or the demo room, get errors or a blank page.

A **stopped** service is not probed, so it does not fire this alert. `demo.sh status` shows a stopped one.

## How to check
1. Which service: the alert's `service` label (`api` or `web`).
2. `bash devops/demo/demo.sh status`: each service's state, and whether migrate ran.
3. `bash devops/demo/demo.sh logs api` (or `web`): the last error.
4. In Grafana, *SkillForge services* → "Health probe": since when, and is it flapping? In Prometheus:
   `probe_success{job="probe"}`, `probe_http_status_code{job="probe"}`.
5. Did something change? A new image (`--build`), a Backend migration (`demo.sh logs migrate`), a full disk.

## How to fix
1. Restart the service: `docker compose --profile api --profile web restart api` (or `web`), or run
   `bash devops/demo/demo.sh` again (idempotent).
2. `migrate` failed: read its log. A migration that doesn't fit the database: `demo.sh reset` (this **deletes the
   local data**; take a backup first, [backup-restore.md](../backup-restore.md)), then `demo.sh` again.
3. The disk is full: `docker builder prune`, then `docker image prune`.
4. In the demo, if it still fails after 10 minutes, switch to the laptop fallback
   ([demo-codespaces.md](../demo-codespaces.md)).

## When to escalate
- Not fixed 30 minutes after the ack: tell the backup in the on-call group, and declare an incident
  ([../../incidents/README.md](../../incidents/README.md)).
- The API's own code fails (a stack trace in `logs api`): Backend. The web app's: Frontend. Open an issue with
  the log lines (no secrets, no user data).
- During a demo: update the status issue as soon as you know it isn't a 2-minute blip.
