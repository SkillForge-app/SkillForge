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

  _Changed after run 1 (the target did not change):_ the compile maximum is **5**. Run 1 missed the target on
  compile runs with 3 (p95 33.7 s, see Evidence): 3 workers cannot clear 20 jobs of 2-10 s in 30 s on this
  laptop. A compile worker never calls a model (no provider limit), uses at most 1 CPU and about 70 MB idle.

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

`prove` and `baseline` sign in first: Backend keeps projects to their owner, so the load test's API calls carry a
token. The script registers a new account for each run through [../demo/seed.py](../demo/seed.py) `token` in
the api container (as [../compose/integration-check.sh](../compose/integration-check.sh) does) and passes the
token to `loadgen.py` on its stdin. The accounts stay in the stack's database. A Backend without login (before
BE-04) can't run the load test.

## Evidence

**Done.** With the load above, in fake LLM mode, the p95 queue wait was **8.6 s for design runs and 14.7 s for
compile runs** (target: under 30 s). No job waited 30 s; no job failed; the workers scaled up within 8 s of the
burst and were back at 1 each 3.4 minutes after the last job. With autoscaling off, the same burst's p95 was
241 s.

Measured 8 Dec 2026 on a laptop (Windows 11, Docker Desktop 29.9.3: 12 CPUs, 7.6 GB for Docker; compose v5.7.0 on
the host, v5.7.1 in the autoscaler), compose project `ops20`, Backend at the pinned 6401120, fake LLM mode. Other
stacks ran on the same machine throughout (another branch's perf stack, and an unrelated project with one container
at 99% CPU), so these numbers include CPU contention. Times in the files are the Docker VM's clock, which was about
4.5 h behind the host after a sleep; every time is taken from that one clock, so the waits are unaffected.

| Run | Folder | Setting | Design runs: p95 / max wait | Compile runs: p95 / max wait | Target |
|---|---|---|---|---|---|
| 1 | [run1-compile-max3](evidence/run1-compile-max3/) | compile max 3 | 10.2 / 10.4 s (24 of 31 jobs recorded) | **33.7** / 34.2 s (2 of 20 ≥ 30 s) | **missed** |
| 2 | [run2-compile-max5](evidence/run2-compile-max5/) | compile max 5 | 8.6 / 9.0 s (31 jobs) | 18.9 / 19.2 s (20 jobs) | met |
| **3** | [**prove**](evidence/prove/) | **final code** | **8.6 / 9.0 s** (31 jobs) | **14.7 / 14.9 s** (20 jobs) | **met** |
| baseline | [baseline](evidence/baseline/) | autoscaling off, 1 worker, t=0 spike only | 241.3 / 241.3 s (6 jobs, 5 ≥ 30 s) | none | missed (expected) |
| CI | [run 48125502401](https://github.com/SkillForge-app/SkillForge/actions/runs/48125502401) (artifact `autoscale-evidence`) | final code, GitHub runner (ubuntu-24.04) | 9.0 / 9.1 s | 10.3 / 11.5 s | met |

Each folder has `summary.json` (the numbers), `jobs.csv` (every job: enqueued, started, wait, run time),
`samples.csv` (every 2 s: ready, running, oldest wait, replicas, desired replicas), `autoscale.svg` and
`autoscaler.log` (the autoscaler's JSON decision log).

### Run 3 (the done-when)

![Run 3: workers, jobs waiting and each job's queue wait over the run](evidence/prove/autoscale.svg)

| Time (from the start) | What happened ([autoscaler.log](evidence/prove/autoscaler.log)) |
|---|---|
| before | `config_check`: both services' replicas match compose's hash (`worker` 2cb97eef24c3, `compile-worker` 173b7e456a8c) |
| 0:00 | 6 design runs enqueued, 1 worker |
| 0:06 | `worker` 1 → 6 (demand 6; the compose call took 1.6 s) |
| 0:20 | 20 compile runs |
| 0:26 | `compile-worker` 1 → 5 (demand 16, the maximum) |
| 2:15 | `worker` 6 → 4: the window's peak had fallen to 4 (the spike's two real runs end in seconds), just as the sustained load arrived |
| 2:25, 2:45 | `worker` 4 → 5 → 6 again; the jobs caught in that dip waited 6-9 s |
| 2:40, 3:45 | `compile-worker` 5 → 3 → 1 |
| 6:07 | the last job ends |
| 7:20, 8:25, 9:30 | `worker` 6 → 5 → 3 → 1 (the peak of the last 120 s, at most 2 at a time, 60 s apart) |

Prometheus agreed (`summary.json`, `prometheus`): it counted 32 design-run waits (the 31 plus the load test's
warm-up run) and 20 compile waits, none at or over 30 s; histogram p95 9.2 s and 14.5 s (interpolated in buckets).
`OpsQueueWaitHigh` never went pending.

### Baseline: the same burst without autoscaling

![Baseline: one worker, the jobs queue one minute apart](evidence/baseline/autoscale.svg)

One worker takes the 60 s jobs one at a time: they wait 0, 60, 120 and 180 s, and the two real design runs
queued behind them 240 and 241 s. `OpsQueueWaitHigh` went
**pending** (a job waited over 30 s) but did not fire: the burst drained in about 4 minutes, under the alert's 5.
Run 1 shows it firing: compile runs over target for 5 minutes of its 10-minute window.

### What the runs found, and what changed

- **Run 1: the compile maximum was too low.** 3 compile workers cleared 20 jobs of 2-10 s in 34 s: 2 jobs waited
  more than 30 s, and `OpsQueueWaitHigh` fired, as it should. The maximum became 5 ("Target", the note under
  Compile runs); the target did not change.
- **Run 1: compile workers never scaled down.** `docker top <id> -eo args` fails ("Couldn't find PID field in ps
  output"): the daemon needs a PID column. The busy check failed on every tick, so the autoscaler held 3 compile
  workers (safe, but stuck). Fixed (`-eo pid,args`), and any failed step now counts in
  `skillforge_autoscaler_scale_errors_total`, so `OpsAutoscalerFailing` would have caught it.
- **Run 1: the load test lost 7 design runs.** Backend's design-run jobs keep their result for RQ's default 500 s,
  and their hashes were gone when the report ran. The load test now records each job while the run goes on (run 2
  and 3: all 31).
- **Run 2: Prometheus double-counted.** A restarted autoscaler counted the jobs still in RQ's finished registry
  (run 1's, kept 2 h) as new waits (56 instead of 31). It now ignores jobs that started before it came up (unit
  test `QueueWaits`); run 3 counted 32.
- **The dip at 2:15 (runs 2 and 3).** The scale-down followed the window's peak exactly, with no spare. It stayed
  inside the target, so it is left as it is; if it matters on a real host, raise `AUTOSCALE_DOWN_WINDOW` or keep a
  spare worker (minimum 2).
- **No busy worker was removed.** Every job of every run finished (`failed: 0`): scale-downs took only idle
  replicas.

### Not covered here

- Live LLM mode (no `--live` run; fake mode only, as asked). Real design-run durations will change how many
  workers the load needs, not the scale-up time.
- A benchmark run (also queue `skills`) was not part of the load; it is the same queue and the same workers.
- CI's `prove` job runs the same test on a GitHub runner on every PR that touches this folder; its evidence is
  the run's artifact.

## On a real host later (OPS-16)

OPS-16 has no host yet (devops/go-live.md: "waiting on hosting decision"). What carries over, whichever it is:
**the target, the metric names, both alerts and their runbooks, and the load test** (loadgen.py needs only the
API, Redis and PostgreSQL). What changes is who turns "how many workers" into containers:

| If OPS-16 is... | The autoscaler | Notes |
|---|---|---|
| **One VM with Docker Compose** (the smallest step from today) | Runs as it is, with `AUTOSCALE_COMPOSE_FILES` listing the production files | The socket trust boundary stays: keep the VM single-purpose, and the autoscaler the only container with the socket. Scaling stops at the VM's size: set the maxima from its CPUs and memory, not from this laptop's. |
| **Kubernetes** | Replaced by KEDA (a `redis` trigger on `rq:queue:skills`, a `postgresql` trigger with the same `jobs` query) driving an HPA | The policy maps 1:1: `behavior.scaleUp.stabilizationWindowSeconds: 0`; `scaleDown.stabilizationWindowSeconds: 120` with a policy of 2 pods per 60 s; min/max as here. No Docker socket at all. A busy worker is protected by `terminationGracePeriodSeconds` ≥ the job timeout (900 s; RQ finishes its job on SIGTERM) instead of picking idle victims. Keep exporting the queue-wait histogram (this exporter, without the scaling part) so the alert keeps working. |
| **A managed container service** (ECS, Cloud Run, Fly) | Replaced by its autoscaler on a custom metric: ready jobs per worker | Same up-fast/down-slow settings where the service allows them; same queue-wait export and alert. |

Before calling it done there, measure again on that host (`autoscale.sh prove` against it, fake mode):

- **Worker start time.** 13 s here with the image already on the machine. A new node that must pull a 1.5 GB worker
  image first takes minutes: keep at least one warm node, or pre-pull, or the 30 s target fails on a cold burst.
- **The maxima.** `worker` max from the provider's rate limits and the demo key's budget (workers × AI's
  per-process limits), not from CPUs; `compile-worker` max from CPU.
- **Real design-run durations.** Replace the 45-75 s assumption with the live p50/p95 once AI-21's metrics have
  them: the worker count the target needs grows with it (Little's law), the scale-up time does not.
