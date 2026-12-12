# Performance environment (OPS-13)

This is where Backend's BE-19 load test (Locust and SSE, `backend/performance/`) runs against a stack
sized for load. The stack runs in fake LLM mode, with Prometheus and Grafana. It uses Docker on a laptop
or on a GitHub runner, and needs no cloud.

**Done when: BE-19 runs against it.** It did, on 8 Dec 2026. The baseline is below.

| File | What it is |
|---|---|
| `compose.perf.yaml` | An overlay on the root `compose.yaml`, which it never edits. It sets resource limits, forces fake mode, isolates the network, and adds Prometheus, Grafana and Locust |
| `run.sh` | One run, start to finish: build, start, wait until healthy, check fake mode, run the load, check again, summarize, tear down |
| `fake_check.py` | The fake-mode check. It runs inside the api, worker and compile-worker containers |
| `sources.env` | The pinned `backend/` commit (full SHA), pinned the same way as `devops/release/sources.env` |
| `locust.Dockerfile` | Locust from Backend's lock (the `performance` group, hash-checked), plus the pinned locustfile |
| `locust/perf_listener.py` | Loaded next to the locustfile. It counts HTTP requests apart from the locustfile's synthetic `FLOW` events |
| `locust/summarize.py` | After the load: saves Prometheus query results, writes the summary, gives the verdict |
| `prometheus.yml`, `grafana/` | 5-second scrapes of the api's `/metrics` and the RQ queue; the "SkillForge performance" dashboard |
| `perf.env` | Compose settings, used **instead of** your `.env`, so a local `.env` never changes a perf run |
| `.github/workflows/perf.yml` | The same run on a GitHub runner, started by hand |

## Run it

```bash
bash devops/perf/run.sh            # full profile (the baseline's), about 8 minutes with built images
bash devops/perf/run.sh short      # short profile (the one CI runs)
PERF_KEEP=1 bash devops/perf/run.sh   # leave the stack up afterwards; Grafana: http://127.0.0.1:3002
bash devops/perf/run.sh down       # stop a kept stack and delete its data volumes
```

You need Docker with Compose 2.24 or later (the overlay uses `!reset`), plus bash and git. Nothing else
is installed on the host. The first run builds the images and downloads the embedding model (about
66 MB, sha256-checked), which takes about 10 more minutes. After that the images and the model are
cached.

`run.sh` exits 0 only when the run met the **pass criteria** below. Each run's files go to
`devops/perf/results/<UTC time>-<profile>/`, which git ignores (BE-19 says raw reports stay out of git):

| File | Contents |
|---|---|
| `summary.md`, `summary.json` | The numbers and the checks. Copy from here into the baseline table |
| `verdict.txt` | `PASSED` or `FAILED`, with each condition |
| `environment.txt` | Profile, DevOps commit, backend ref, `ai/` tree, host CPUs and memory, Docker version |
| `fake-check.txt` | The fake-mode check, before and after the load |
| `locust_stats.csv`, `locust_stats_history.csv`, `locust_failures.csv`, `locust_exceptions.csv`, `locust.html`, `locust.log` | Locust's own reports |
| `run.json` | HTTP-only, per-request, per-flow and SSE statistics, plus the run window |
| `prometheus/*.json` | Raw query results for the run window: requests by status, server p50/p95 (overall and per route), RPS and p95 over time, queue depth |
| `docker-stats.csv` | CPU and memory of every container, every 5 s during the load |
| `job-integrity.txt` | Design runs, compilations and jobs by status after the queues drained |

## How it is isolated

- **Fake mode is forced and verified, and the load refuses to start without it.**
  - **Forced.** `compose.perf.yaml` sets `SKILLFORGE_PIPELINE=fake`, `SKILLFORGE_LLM_BACKEND=fake` and
    `PACKAGE_STORAGE_ENABLED=false` as literal values on `migrate`, `api`, `worker` and `compile-worker`.
    No shell variable and no `.env` can change them. The worker gets no OpenRouter secret at all
    (`secrets: !reset []`), and `run.sh` drops any `*_API_KEY` from its own environment.
  - **Verified.** Before Locust starts, and again after it, `fake_check.py` runs inside the api, the
    worker and the compile-worker. It checks the settings in every process of the container, including
    what the image entrypoint exported. It checks that no `*_API_KEY` is set anywhere and that no secret
    file is non-empty. It checks the objects Backend and AI actually build:
    `core_adapter.get_pipeline()` must be `FakePipeline` and `core.llm.gateway.get_gateway()` must be
    `FakeGateway`. It also checks the worker's startup line, `LLM mode FAKE`.
  - **Refuses.** If any check fails, `run.sh` stops and starts no load. There is no live mode and no
    `--live` argument; any argument other than `full`, `short` or `down` is refused.

  This closes the gap #83's review found, where BE-19 had only a client-side guard.
- **No way out.** The api, both workers and `migrate` are only on `perf-internal`, a Docker
  `internal: true` network with no gateway. So even a wrong mode could not reach a model provider. The
  check proves it: a TCP connection to `openrouter.ai:443` and to `1.1.1.1:443` must both fail. Only
  `model-init` (the model download) and the monitoring containers are on the normal network.
- **Its own disposable data.** The stack runs as its own compose project, `skillforge-perf`. Its
  PostgreSQL, Redis and artifacts volumes are deleted before and after every run, and the database and
  key passwords are random per run. Its images are tagged `perf-<backend sha>`, so a dev stack's
  `:local` images are never replaced. It publishes no app ports, so it runs next to a dev stack. It
  publishes only Prometheus on `127.0.0.1:9091` and Grafana on `127.0.0.1:3002`.
- **BE-19's own target guard is kept as written.** The locustfile accepts only `http://127.0.0.1:8019`.
  The perf api listens on port 8019, and Locust shares the api's network namespace, so `127.0.0.1:8019`
  is the api itself: no proxy and no extra hop. None of Backend's code is changed.

## How it is sized

These are fixed limits, with no swap, so runs are comparable. Change them only in a PR that also
records a new baseline.

| Service | CPUs | Memory | Note |
|---|---:|---:|---|
| api | 1.0 | 1 GiB | one uvicorn process, port 8019 |
| worker (RQ: design runs) | 1.0 | 2 GiB | one worker |
| compile-worker | 1.0 | 1 GiB | one worker |
| postgres | 1.0 | 1 GiB | |
| redis | 0.5 | 256 MiB | |
| locust | 1.0 | 512 MiB | |
| prometheus | 0.5 | 300 MiB | |
| grafana | 1.0 | 512 MiB | its first start takes about 95 s; idle afterwards |
| redis-exporter | 0.25 | 32 MiB | |

All the limits add up to 7.25 CPUs, but they are caps, not reservations: during the load the containers
used about 2.4 CPUs between them. The api and both workers fit on a 4-vCPU GitHub runner
(`ubuntu-24.04`) without contention.

## Profiles

| Profile | Mode | Users | Spawn rate | Run time | Stop timeout | Used for |
|---|---|---:|---:|---:|---:|---|
| `full` | SSE | 5 | 1/s | 180 s | 150 s | The baseline; Backend's "SSE 5 users" run, same settings |
| `short` | SSE | 3 | 1/s | 120 s | 150 s | CI (`perf.yml`); 120 s leaves margin over the 240-request floor on a slower runner (90 s gave 281 here) |

SSE mode is the default because it covers more than polling: the locustfile drops every stream after
its first event and resumes with `Last-Event-ID`. It then checks that the streamed progress equals the
final snapshot. `PERF_MODE=polling`, `PERF_USERS`, `PERF_SPAWN_RATE`, `PERF_RUN_TIME` and
`PERF_BACKEND_REF` override a profile, and the run is then labelled `custom`, so it is not compared
with the baseline by mistake.

## Pass criteria

This is what `run.sh` checks (exit 0 only if all hold):

- **At least 240 HTTP requests and no failures.** This is an interim floor, not a load target (see
  the note below). Only real HTTP requests count. The locustfile's `FLOW` events (end-to-end, design and compilation
  completions) are synthetic and are not counted (BE-19, "Limitations").
- No failed flows and no Locust exceptions; Locust itself exits 0.
- In SSE mode, no failed streams, and every completed generation verified its reconnect.
- At least one generation completed end to end, including a valid ZIP with `CLAUDE.md`.
- Afterwards, the queues drained within 2 minutes, with no failed design runs, compilations or jobs.
- Fake mode is verified again after the load.

> **Where 240 comes from.** The 240 requests with no failures came from Backend's migration test, not
> from a load target. Nobody chose it as the load this environment must carry. `run.sh` uses it only as
> an interim floor, so a run that did too little work can't pass. **Backend will confirm the real
> target**, along with the latency and throughput thresholds BE-19's "Dependency: OPS-13" asks for.
> When they do:
>
> - change `PERF_MIN_REQUESTS`'s default in `run.sh`, and the other checks if needed;
> - update this section in the same PR.
>
> The baseline below gives the numbers to set the thresholds from.

## Baseline (done-when evidence)

Run `20261208T170158Z-full`, 8 Dec 2026:

- Laptop: Docker Desktop on WSL2, 12 CPUs and 7.6 GiB visible to Docker; Docker 29.9.3, Compose 5.7.0.
- Code: Backend `cb91c5e` (#83's merge); `ai/` tree `6c6947f` (DevOps `ed06c33`).
- This PR's files as committed, apart from three later changes that don't touch the `full` profile: the
  Locust container's name in the resource table, how `environment.txt` marks local changes, and the
  `short` profile's length (90 to 120 s).

Result: **PASSED.**

| Measure | Value |
|---|---:|
| Load | SSE, 5 users, spawn 1/s, 180 s (195 s with the graceful stop) |
| HTTP requests | **573** (interim floor ≥ 240) |
| HTTP failures / error rate | **0 / 0.00%** |
| HTTP throughput | **2.94 req/s** |
| HTTP latency p50 / p95 / p99 (client) | **34 ms / 129 ms / 760 ms** |
| HTTP latency, server side, p50 / p95 (Prometheus, until response headers) | 26 ms / 95 ms |
| Generations completed / failed | 47 / 0 |
| End-to-end generation p50 / p95 | 18.1 s / 27.0 s |
| Design (SSE completion) p50 / p95 | 12.1 s / 20.2 s |
| Compilation p50 / p95 | 5.2 s / 8.4 s |
| **SSE stream stability** | **94 streams, 0 failed; 47 of 47 reconnects with `Last-Event-ID` verified; progress equal to the final snapshot every time** |
| Locust exceptions | 0 |
| Max RQ queue depth | 3 |
| After the run | 47 design runs, 47 compilations, 47 jobs: all `completed`; queues drained |
| Fake mode | verified before and after (FakePipeline, FakeGateway, no key, no egress) |

Per request (client, ms): `Compilation / Status` p95 75 (281 requests), `Design / SSE Stream` p95 145 (time
to the first response, not the stream's length), `Design / Create` p95 868, `Project / Create` p95 109,
`Compilation / Download` p95 118. Login and register (5 each, once per user) p95 581 and 984: the
password hash is meant to be slow.

Resources during the load (mean / max CPU, % of one CPU; max memory):

| Container | CPU mean | CPU max | Memory max |
|---|---:|---:|---:|
| worker | 94.8% | 109.5% | 158 MiB |
| compile-worker | 84.4% | 108.7% | 142 MiB |
| api | 30.4% | 96.4% | 172 MiB |
| postgres | 9.2% | 17.6% | 77 MiB |
| grafana | 10.7% | 98.7% | 280 MiB (finishing its startup when the load began) |
| locust | 2.4% | 7.9% | 44 MiB |
| prometheus, redis, redis-exporter | ≤ 2.1% | ≤ 16.2% | ≤ 45 MiB |

The `short` profile on the same laptop (`20261208T171238Z-short`) also **passed**:

- 401 HTTP requests, 0 failures, 3.20 req/s;
- p50 / p95 / p99: 20 / 74 / 836 ms;
- 35 generations, end-to-end p95 11.7 s;
- 70 SSE streams, 0 failed, 35 of 35 reconnects verified.

That is the laptop reference for the CI profile. A runner gets its own reference (see "Comparing later
runs").

**What it shows.** HTTP is fast and has headroom: the api used about 30% of its CPU. Throughput is
bound by the two workers, each pinned at its 1-CPU cap:

- the design worker averaged 95%;
- the compile worker averaged 84%;
- design runs queued (up to 3 waiting).

Each generation spends about two-thirds of its time in design and one third in compilation.

This matches BE-19's own finding that a worker is the bottleneck. It is also why this run completed
fewer generations, with a slower end-to-end time, than Backend's "SSE 5 users" laptop run (105
generations, p95 7.8 s): there the workers had the whole machine. This run had one CPU per worker.
The next lever is more workers, not a faster API: `docker compose ... up --scale worker=2
--scale compile-worker=2`. That is a different environment, so record it as a new baseline.

## Comparing later runs

1. **Same profile, same host class.** A laptop run compares with this laptop baseline. A CI run
   compares with CI runs, so keep the first green `perf.yml` run of each profile as the runner
   baseline. The `environment.txt` of the two runs must agree on profile, host CPUs and memory.
   Different code (backend ref, `ai/` tree) is what you are measuring.
2. **The pass criteria are the gate.** A run that fails them is a regression, whatever its latency.
3. **Then compare `summary.json`** with the baseline. These are signals to investigate. They are
   starting values set from one baseline run, so tighten them once a few runs show the run-to-run
   noise:
   - HTTP p95 more than 1.5 times the baseline's (here above 195 ms);
   - throughput or completed generations below 0.8 times the baseline's (here below 2.35 req/s or 38
     generations);
   - end-to-end p95 more than 1.25 times the baseline's (here above 34 s);
   - any SSE stream failure;
   - worker memory more than 1.5 times the baseline's.
4. **Look at where the change is.** Use `prometheus/p95_by_route_s.range.json` (or Grafana, with
   `PERF_KEEP=1`) for a route, `docker-stats.csv` for a container, and `queue_depth.range.json` for the
   worker backlog.
5. **Record a new baseline** in this file, in the same PR, when you move `sources.env`, the limits, the
   worker count or a profile.

## CI

`.github/workflows/perf.yml` runs `run.sh` by hand only (`workflow_dispatch`, input `short` or `full`) on
`ubuntu-24.04`:

- It writes the environment, the fake-mode check and the summary to the job summary.
- It uploads the results folder as an artifact, kept for 30 days.
- It always tears the stack down.

It is not a PR check, because a run takes about 15 minutes and is for measuring, not for gating.
GitHub only offers `workflow_dispatch` for a workflow that is on the default branch. So the first CI
run is possible once this file reaches `main`. Until then, `run.sh short` locally is the same run.

## Not covered (yet)

- **Live model latency and cost.** This is deliberate: fake mode only. AI's own runs measure models.
- **Long SSE sessions.** Heartbeats over minutes are not exercised (BE-19, "Limitations").
- **The web app.** Load goes straight to the api, as BE-19 is written.
- **Object storage.** Package upload is off, as BE-19's safety requirements ask.
- **A Grafana snapshot.** Prometheus query results are saved instead: the raw series, re-plottable.
  Grafana is there to watch a run live (`PERF_KEEP=1`).
- **The secrets layout after #94.** That PR is on hold; it moves the api's keys to compose secrets.
  `run.sh` exports the same variable names, so both layouts work, but in this disposable stack the
  random keys are also in the api's environment.
