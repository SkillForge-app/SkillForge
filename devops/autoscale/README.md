# Worker autoscaling (OPS-20)

**Done when:** "Queue wait stays under target at [load]". This folder holds the autoscaler, the target (chosen and
written down before the measurement), the load test that proves it in fake LLM mode, and the evidence.

| File | What it is |
|---|---|
| [autoscaler.py](autoscaler.py) | The autoscaler: reads both queues, resizes `worker` and `compile-worker`, exports metrics |
| [compose.autoscale.yaml](compose.autoscale.yaml) | The overlay: `autoscaler` (profile `autoscale`) and the one-shot `autoscale-load` |
| [autoscale.sh](autoscale.sh) | `up`, `prove`, `baseline`, `status`, `logs`, `down` |
| [loadgen.py](loadgen.py), [graphs.py](graphs.py) | The load test and its graph |
| [../docker/autoscale.Dockerfile](../docker/autoscale.Dockerfile) | The image: pinned Python + the pinned docker CLI and compose plugin |
| [../monitoring/rules/autoscale.yaml](../monitoring/rules/autoscale.yaml) | `OpsQueueWaitHigh`, `OpsAutoscalerFailing` |
| [tests/](tests/) | Policy unit tests, promtool alert tests ([checks.sh](checks.sh) runs both) |
| [evidence/](evidence/) | The measured runs: summaries, every job's wait, samples, graphs, decision logs |

## Target

Written on 8 Dec 2026, before the load test was run.

> **p95 queue wait under 30 s, for design runs (RQ queue `skills`) and for compile runs (the `jobs` table), with up
> to 6 design runs in flight at once, starting from idle (1 worker of each kind).**
>
> Queue wait = from the moment a job is enqueued (or due, for a retry) until a worker starts it. p95 over every job
> of the run, nearest rank.

The load it must hold at ("[load]" in the done-when), fake LLM mode:

| When | What |
|---|---|
| t = 0 | 6 design runs at once: 4 simulated (60 s each) + 2 real fake-mode runs through the API |
| t = 20 s | 20 compile runs at once, through the API |
| t = 90 s to ~5.5 min | 20 more simulated design runs, one every 12 s (±3 s), each 45-75 s, so about 5 in flight; plus a real one every 4th |
| after | quiet: the workers must scale back down to 1 |

Why these numbers:

- **30 s.** A design run takes minutes in live mode: AI's own alert lines are a p95 of 30 s per model call and 180 s
  per Skill Architect call (`ai/ops/alerts.yaml`), and a run makes several calls. 30 s in the queue is small
  next to that, and the run's page shows it as queued meanwhile. It is also what reactive scaling can reach
  without keeping idle workers: measured before choosing (on this laptop, 8 Dec), a new worker takes **about 13 s**
  from `docker compose up --scale` to taking jobs (2.6 s for compose, about 10 s for the worker to check its model
  and start RQ), plus up to 7 s to notice the wait (a 5 s tick, a job must have waited 2 s). That is about 20 s for
  the unluckiest job of a burst, with 10 s left for a slower host. A tighter target (10 s, say) cannot be met by
  scaling on demand with a 13 s start: it needs warm spare workers, which is a minimum, not autoscaling.
- **6 at once.** 6 is the worker maximum (`AUTOSCALE_WORKER_MAX`). Each worker runs one design run at a time, so
  a 7th run at the same moment waits for a whole run to finish (a minute or more) whatever the autoscaler does:
  the target holds up to N = max, and above it the queue is by design. Why the max is 6: AI's rate limits are per
  process, so the provider sees workers × limits (compose.yaml, `worker`); and each worker may use 2 CPUs, on a
  12-CPU laptop that also runs the database, the API and the rest. An idle worker uses about 50 MB, so memory
  is not what limits it.
- **Simulated design runs.** Fake LLM mode answers at once, so a fake design run holds a worker for about a
  second and no queue ever forms. A real design run spends nearly all its time waiting on model calls, so for the
  queue and the workers it is a job that holds one worker for its duration: the load test enqueues RQ jobs that
  call `time.sleep(D)`, on the real queue, run by the real workers. 45-75 s is an assumption, not a measurement
  (no live design-run durations are recorded yet); the scale-up time does not depend on it, the number of workers
  needed does (Little's law: arrivals per second × duration). Real fake-mode design runs and real compile runs go
  through the API alongside, to show Backend's own path is measured the same way.
- **Compile runs.** 20 at once is a demo where everyone compiles their skill for a target at the same moment. A
  compile job runs for seconds; the compile worker polls PostgreSQL every 3 s. Max 3 compile workers.

## How it works

Every 5 s the autoscaler reads:

| Queue | Ready jobs | Running | Oldest wait | Each job's wait |
|---|---|---|---|---|
| `skills` (Redis) | `LLEN rq:queue:skills` | workers whose state is `busy` | now − `enqueued_at` of the head job | `started_at − enqueued_at` of jobs in `rq:wip`, `rq:finished`, `rq:failed` |
| `compile` (PostgreSQL) | `jobs` rows `queued` and due | rows `running` | now − oldest `created_at`/`next_attempt_at` | `started_at − created_at` (first attempts) |

and decides (`decide()` in [autoscaler.py](autoscaler.py), unit-tested):

- **demand** = running + ready jobs (each worker runs one job at a time).
- **Up, fast:** a ready job has waited ≥ 2 s and demand > replicas → straight to min(demand, max) in one step. Not
  again within 10 s (workers still starting are not added twice).
- **Down, slow (hysteresis):** only to the highest demand of the last 120 s, only once that window is full, at
  most 2 replicas at a time, at least 60 s after the last change. A dip between two jobs never removes a worker.
- **Never a busy worker:** `docker compose up --scale` removes the highest-numbered replicas first (checked on
  compose v5.7). Those must be idle (RQ: the worker's state in Redis, matched by hostname = container id; compile:
  no `compilation_executor` process in the container), or the autoscaler removes only the idle ones above the
  first busy one, or waits.
- **Same configuration only:** it scales a service only when every running replica's
  `com.docker.compose.config-hash` equals `docker compose config --hash` computed inside the autoscaler, so a new
  replica is identical to the running ones (image, environment, limits). Otherwise it holds and exports
  `skillforge_autoscaler_config_match 0` (alert `OpsAutoscalerFailing`).
- It only resizes a running service: with 0 containers (stack down, profile off) it does nothing.

The command it runs, with the files and project the stack was started with:

```
docker compose -p <project> -f compose.yaml --profile worker \
  up -d --no-deps --no-recreate --no-build --pull never --scale worker=<n> worker
```

**Re-running `docker compose up` by hand resets `worker` and `compile-worker` to 1 replica** (compose converges to
the file); the autoscaler scales them back on the next burst.

### Metrics (Prometheus job `autoscaler`, every 5 s)

| Metric | Labels |
|---|---|
| `skillforge_queue_depth`, `skillforge_queue_running_jobs`, `skillforge_queue_oldest_job_age_seconds` | `queue` |
| `skillforge_queue_wait_seconds` (histogram; 30 is a bucket edge) | `queue` |
| `skillforge_queue_wait_target_seconds` | `queue` |
| `skillforge_autoscaler_replicas`, `_desired_replicas`, `_min_replicas`, `_max_replicas` | `service` |
| `skillforge_autoscaler_decisions_total` (one per service per tick) | `service`, `action`, `reason` |
| `skillforge_autoscaler_scale_errors_total`, `_last_scale_timestamp_seconds`, `_config_match` | `service` |
| `skillforge_autoscaler_observe_errors_total` | `queue` |

Every decision that changes something is also a JSON line in its log (`autoscale.sh logs`).

p95 queue wait in PromQL:

```
histogram_quantile(0.95, sum by (le, queue) (rate(skillforge_queue_wait_seconds_bucket[10m])))
```

### Alerts ([../monitoring/rules/autoscale.yaml](../monitoring/rules/autoscale.yaml))

| Alert | When | Runbook |
|---|---|---|
| `OpsQueueWaitHigh` (ticket) | more than 5% of the jobs that started in 10 min waited ≥ 30 s (at least 10 jobs), or a job has waited > 30 s, for 5 min | [opsqueuewaithigh.md](../runbooks/alerts/opsqueuewaithigh.md) |
| `OpsAutoscalerFailing` (ticket) | scale commands fail, or replicas don't match the configuration, for 5 min | [opsautoscalerfailing.md](../runbooks/alerts/opsautoscalerfailing.md) |

## Trust boundary

The autoscaler is the **only** service with the Docker socket, and the Docker API is root on the host: whoever
controls that container controls the machine (and every other container, secrets included). What keeps it small:

- **No way in.** No published port; it takes no input from a user or from the network. It reads numbers and
  timestamps from Redis and PostgreSQL (read-only transactions) and serves `/metrics` on the compose network.
- **A fixed set of commands.** `docker ps`, `docker top`, `docker inspect` (itself) and `docker compose config` /
  `up --scale` for `worker` and `compile-worker` only (an allow-list in code), with integers it computed and no
  shell. A value in Redis can change how many workers run, within the limits, and nothing else.
- **Least privilege that still works.** uid 0 because the socket belongs to root, but no capabilities,
  `no-new-privileges`, 128 MB, 64 processes, the repo mounted read-only.
- **The key.** New `worker` replicas need the provider key: the autoscaler gets it as a compose secret (a file in
  its `/run/secrets`, empty in fake mode) and passes it only to `docker compose`. It is not in its environment.
- **Not a socket proxy.** A proxy such as the monitoring stack's would not help: scaling needs `POST` on
  containers, and creating a container is root on the host whatever the proxy filters.

Who may change it: a change to [autoscaler.py](autoscaler.py), [compose.autoscale.yaml](compose.autoscale.yaml) or
[../docker/autoscale.Dockerfile](../docker/autoscale.Dockerfile) is a change to what runs as root: review it like one.

## Run it

```bash
# A separate project, image tag and ports, so nothing else on the machine is touched:
export COMPOSE_PROJECT_NAME=ops20 SKILLFORGE_IMAGE_TAG=ops20 \
       POSTGRES_PORT=25433 REDIS_PORT=26379 API_PORT=28000 PROMETHEUS_PORT=29090
bash devops/autoscale/autoscale.sh up        # build + start (backend/ from the pinned commit if not checked out)
bash devops/autoscale/autoscale.sh prove     # ~10 min; exit 0 only if the target is met
bash devops/autoscale/autoscale.sh baseline  # ~6 min; autoscaling off, for comparison
bash devops/autoscale/autoscale.sh down
bash devops/autoscale/checks.sh              # unit tests, promtool tests, compose config (no stack needed)
```

On Windows, ports in Hyper-V's reserved ranges fail to bind (`netsh interface ipv4 show excludedportrange
protocol=tcp`). CI runs the same `prove` on a GitHub runner ([../../.github/workflows/autoscale.yml](../../.github/workflows/autoscale.yml)).

## Evidence

_Pending: the measured runs are added below once made._

## On a real host later (OPS-16)

_Pending._
