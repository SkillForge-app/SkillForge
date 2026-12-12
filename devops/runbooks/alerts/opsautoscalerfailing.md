# OpsAutoscalerFailing (ticket, team ops)

Rule: `devops/monitoring/rules/autoscale.yaml`. Index: [../README.md](../README.md). On-call policy: [../../oncall.md](../../oncall.md).
How the autoscaler works: [../../autoscale/README.md](../../autoscale/README.md).

## What it means
The autoscaler can't resize a service (the `service` label) for 5 minutes: either a step fails
(`skillforge_autoscaler_scale_errors_total` rises: `docker compose up --scale`, another docker call such as the
busy check, or reading the queue from Redis or PostgreSQL), or the running replicas were not created from the
configuration the autoscaler would create new ones from (`skillforge_autoscaler_config_match` is 0), and it
refuses to scale so that new workers are never different from the running ones. The workers keep running at
their current count; under load, queue wait grows ([opsqueuewaithigh.md](opsqueuewaithigh.md)).

## How to check
1. Its log: `bash devops/autoscale/autoscale.sh logs`. Look for `scale_error` (the compose error is in it),
   `error` (any other failed step, with the message) and `config_check` (`match: false`, with the hash compose computes and the replicas' hashes).
2. A mismatch usually means the stack was started with other variables or files than the autoscaler has:
   another `SKILLFORGE_IMAGE_TAG`, an overlay that changes the workers, a changed `.env`, or `compose.yaml`
   changed since the workers were created.
3. A scale error: is Docker itself healthy (`docker info`), is the disk full, does the image exist
   (`docker image ls skillforge-worker`)?

## How to fix
1. Mismatch: start the stack and the autoscaler the same way, with the same variables, for example
   `bash devops/autoscale/autoscale.sh up`, which recreates the workers from the current files. If the stack needs
   an overlay that changes the workers, list it in `AUTOSCALE_COMPOSE_FILES`.
2. Scale errors: fix what the error says (disk, image, Docker), then nothing else: the next tick retries.
3. Meanwhile, under load: scale by hand,
   `docker compose --profile worker up -d --no-deps --no-recreate --scale worker=4 worker`.

## When to escalate
- The error is in Docker or the host: DevOps lead.
- It keeps failing after a restart of the autoscaler, or you can't tell why the hashes differ: DevOps lead; leave
  the workers at a fixed count meanwhile (`AUTOSCALE_ENABLED=false`).
