# Performance environment (OPS-13)

This is where Backend's BE-19 load test (Locust and SSE, `backend/performance/`) runs against a stack
sized for load. The stack runs in fake LLM mode, with Prometheus and Grafana. It uses Docker on a laptop
or on a GitHub runner, and needs no cloud.

**Done when: BE-19 runs against it.** It did, on 8 Dec 2026. Since then the run also checks **BE-19's
agreed targets** (10 users for 5 minutes, API p95 ≤ 500 ms, end-to-end p95 ≤ 30 s, errors < 1%, no SSE
failures, no failed jobs; see "Pass criteria") and exits non-zero when any is missed. **All numbers here
are with Fake AI only.**

**The official BE-19 acceptance run is `perf.yml`'s `full` on a GitHub runner**, not a laptop run (see
"Official acceptance run"). A laptop runs the same load to find problems early, but its numbers are
never the acceptance result.

| File | What it is |
|---|---|
| `compose.perf.yaml` | An overlay on the root `compose.yaml`, which it never edits. It sets resource limits, forces fake mode, switches on BE-19's server-side load-test guard, isolates the network, and adds Prometheus, Grafana and Locust |
| `compose.perf-autoscale.yaml` | Lets OPS-20's autoscaler (`devops/autoscale/`, unchanged) scale this stack's two workers, with OPS-20's limits. See "How it is sized" |
| `run.sh` | One run, start to finish: build, start, wait until healthy, check fake mode, then per mode (SSE, then polling) run the load, check jobs and fake mode, summarize; tear down |
| `fake_check.py` | The fake-mode check. It runs inside the api, worker and compile-worker containers |
| `sources.env` | The pinned `backend/` commit (full SHA), pinned the same way as `devops/release/sources.env` |
| `locust.Dockerfile` | Locust from Backend's lock (the `performance` group, hash-checked), plus the pinned locustfile |
| `locust/perf_listener.py` | Loaded next to the locustfile. It counts HTTP requests apart from the locustfile's synthetic `FLOW` events, and keeps a timeline of each generation for the phase breakdown |
| `locust/summarize.py` | After each mode's load: saves Prometheus query results, writes the mode's summary with the phase breakdown, checks BE-19's targets (`TARGETS`). `--compare` sets SSE against polling |
| `prometheus.yml`, `grafana/` | 5-second scrapes of the api's `/metrics` and the RQ queue; the "SkillForge performance" dashboard |
| `perf.env` | Compose settings, used **instead of** your `.env`, so a local `.env` never changes a perf run |
| `.github/workflows/perf.yml` | The same run on a GitHub runner, started by hand |

## Run it

```bash
bash devops/perf/run.sh            # full: BE-19's load, ~20 min built; official only on a runner (perf.yml)
bash devops/perf/run.sh short      # short profile: a smoke run (the one CI runs by default)
PERF_KEEP=1 bash devops/perf/run.sh   # leave the stack up afterwards; Grafana: http://127.0.0.1:3002
bash devops/perf/run.sh down       # stop a kept stack and delete its data volumes
```

You need Docker with Compose 2.24 or later (the overlay uses `!reset`), plus bash and git. Nothing else
is installed on the host. The first run builds the images and downloads the embedding model (about
66 MB, sha256-checked), which takes about 10 more minutes. After that the images and the model are
cached.

`run.sh` exits 0 only when **every mode met every target** in "Pass criteria" below. Each run's files go
to `devops/perf/results/<UTC time>-<profile>/`, which git ignores (BE-19 says raw reports stay out of
git). The run's own files are at the top; each mode has a folder of its own (`sse/`, `polling/`):

| File | Contents |
|---|---|
| `summary.md` | The run's verdict, then SSE against polling phase by phase (when both modes ran), then both modes' summaries. Copy from here into the baseline table |
| `verdict.txt` | `PASSED` or `FAILED`, whether it was BE-19 acceptance, each mode's conditions, and the warm-up's outcome |
| `warmup/locust.out`, `warmup/locust.log`, `warmup/run.json` | The unmeasured warm-up's Locust output, kept for debugging and never summarized |
| `environment.txt` | Profile, modes, DevOps commit, backend ref, `ai/` tree, host CPUs and memory, Docker version |
| `fake-check.txt` | The fake-mode check, before the load and after each mode |
| `<mode>/contention.txt` | Other containers on the Docker host, their CPU, and the host's load average, before and after the mode's load. Any other container marks the run "not official, rerun alone" in `verdict.txt` and `summary.md` |
| `<mode>/summary.md`, `<mode>/summary.json` | That mode's targets (required, measured, met) and numbers |
| `<mode>/locust_stats.csv`, `locust_stats_history.csv`, `locust_failures.csv`, `locust_exceptions.csv`, `locust.html`, `locust.log` | Locust's own reports |
| `<mode>/run.json` | HTTP-only, per-request (with mean response size), per-flow and SSE statistics, the run window, and one timeline per generation (`generations`) |
| `<mode>/rq-jobs.txt` | RQ's `enqueued_at`/`started_at`/`ended_at` for each job in Redis, sampled every 20 s during the load and once after it (RQ deletes a finished job 500 s after it ends) |
| `<mode>/design-runs.txt`, `<mode>/compilations.txt` | The mode's design runs (RQ job id, created, completed) and compilations (created, completed, their job rows' created/started/completed), epoch seconds |
| `<mode>/prometheus/*.json` | Raw query results for the mode's window: requests by status, server p50/p95 (overall and per route), RPS and p95 over time, queue depth |
| `<mode>/docker-stats.csv` | CPU and memory of every container (every worker replica), every 5 s during the mode's load |
| `<mode>/autoscaler.log` | The autoscaler's decisions during the mode (JSON lines): scale-ups and scale-downs, configuration checks, errors |
| `<mode>/job-integrity.txt` | The mode's design runs, compilations and jobs (created during it) by status, after the queues drained |

## How it is isolated

- **Fake mode is forced and verified, and the load refuses to start without it.**
  - **Forced.** `compose.perf.yaml` sets `SKILLFORGE_PIPELINE=fake`, `SKILLFORGE_LLM_BACKEND=fake` and
    `PACKAGE_STORAGE_ENABLED=false` as literal values on `migrate`, `api`, `worker` and `compile-worker`.
    No shell variable and no `.env` can change them. The worker gets no OpenRouter secret at all
    (`secrets: !reset []`), and `run.sh` drops any `*_API_KEY` from its own environment.
  - **Verified.** Before Locust starts, and again after it, `fake_check.py` runs inside the api and every
    running worker and compile-worker replica. A replica the autoscaler starts and stops within a mode is
    not checked itself, but it has the checked replicas' configuration: the autoscaler only scales when
    the configuration hashes match. `fake_check.py` checks the settings in every process of the
    container, including what the image entrypoint exported. It checks that no `*_API_KEY` is set
    anywhere and that no secret file is non-empty. It checks the objects Backend and AI actually build:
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
- **BE-19's server-side guard is switched on.** Since Backend #105, Locust first asks the api's
  `/internal/load-test-safety` and stops (exit 1) unless the api has `APP_ENV=test`,
  `SKILLFORGE_LOAD_TEST=1` and fake mode. The api then refuses (503) any request marked
  `X-SkillForge-Load-Test` without them, and the design worker re-checks them before running a job
  queued in load-test mode. `compose.perf.yaml` sets `APP_ENV=test` and `SKILLFORGE_LOAD_TEST=1` as
  literal values on the api, the worker and the compile-worker (`x-load-test`), on this stack only. A
  `backend/` pinned before #105 ignores them; in Backend, `APP_ENV=test` changes nothing else (only
  `production` does).
- **Tracing is set, not defaulted.** Backend #105 turned tracing off unless `OTEL_ENABLED=true`. The
  stack sets `OTEL_ENABLED=false` on the api and both workers, the same as `compose.yaml` today (which
  does not set it). `compose.yaml` stays at false until there is a collector to send spans to. When it
  changes, change it here in the same PR and record a new baseline: spans cost CPU on the api and
  workers.
- **The autoscaler has the Docker socket.** That is OPS-20's trust boundary, unchanged
  (`devops/autoscale/README.md`): it runs none of Backend's or AI's code, publishes no port, and only
  runs `docker compose up --scale` for the two worker services. On this stack it reads `perf.env` and
  the repo read-only, and gets no provider key (its compose secret is empty).

## How it is sized

These are fixed limits, with no swap, so runs are comparable. Change them only in a PR that also
records a new baseline.

The two workers are scaled the way production is designed: OPS-20's autoscaler (`devops/autoscale/`)
runs in the stack with OPS-20's own limits, and BE-19's 30 s end-to-end target was set with it. Each
mode starts at one replica of each (`run.sh` scales them back down before the mode). Each mode's
summary says the most replicas reached, and fails if the autoscaler logged a scale error or a
configuration mismatch.

| Service | CPUs | Memory | Note |
|---|---:|---:|---|
| api | 1.0 | 1 GiB | one uvicorn process, port 8019 |
| worker (RQ: design runs) | 1.0 per replica | 2 GiB per replica | 1 to 6 replicas (autoscaler) |
| compile-worker | 1.0 per replica | 1 GiB per replica | 1 to 5 replicas (autoscaler) |
| autoscaler | 0.5 | 128 MiB | OPS-20's, scaling every 5 s from queue wait |
| postgres | 1.0 | 1 GiB | |
| redis | 0.5 | 256 MiB | |
| locust | 1.0 | 512 MiB | |
| prometheus | 0.5 | 300 MiB | |
| grafana | 1.0 | 512 MiB | its first start takes about 95 s; idle afterwards |
| redis-exporter | 0.25 | 32 MiB | |

The limits are caps, not reservations. With one replica of each worker they add up to 7.75 CPUs, and
with the autoscaler's maximum (6 + 5 replicas) to 16.75. What a run actually reached is in its
summary. On a 4-vCPU GitHub runner (`ubuntu-24.04`) more than a few replicas compete for CPU, so a
runner's numbers are its own baseline, not the laptop's.

## Profiles

| Profile | Warm-up (not measured) | Modes, one after the other | Users | Spawn rate | Run time per mode | Stop timeout | Used for |
|---|---:|---|---:|---:|---:|---:|---|
| `full` | 60 s | SSE, then polling | 10 | 1/s | 300 s | 150 s | **BE-19 acceptance**: the agreed load, 10 users for 5 minutes |
| `short` | 60 s | SSE, then polling | 3 | 1/s | 120 s | 150 s | A smoke run (CI's default input): the same targets on a smaller load, **not** acceptance |

**A warm-up comes before the first mode, and nothing measures it.** It runs the profile's users in the
first mode (SSE) for 60 s (`PERF_WARMUP`). Then the queues drain, and only then does the first mode
start. Without it, SSE, which always runs first, was measured on a cold stack: on 13 Dec, SSE
generations that started in its first 30 s averaged 18.6 s end to end, against 11.7 s for the rest. The
warm-up is excluded from every metric. Its Locust output goes to `warmup/` and is never summarized.
Each mode counts only the jobs created after it starts, starts again from 1 worker of each kind (the
autoscaler's starting point), and has its own Prometheus and `docker stats` window. Its outcome (Locust's
exit code, whether the queues drained) is recorded in `verdict.txt` and `summary.md`, never judged:
a stack that can't take load fails the measured modes anyway.

**SSE and polling are measured separately.** Each mode is its own Locust run, with its own results
folder, Prometheus window, failed-job count and verdict; the queues drain between them. SSE mode covers
the streams: the locustfile drops every stream after its first event and resumes with `Last-Event-ID`,
then checks that the streamed progress equals the final snapshot. Polling mode covers the status
endpoints instead. `PERF_MODE` (one mode only), `PERF_USERS`, `PERF_SPAWN_RATE`, `PERF_RUN_TIME` and
`PERF_BACKEND_REF` override a profile, and so does `PERF_WARMUP` (seconds; `0` for no warm-up). The run
is then labelled `custom`: not acceptance, and not
compared with the baseline by mistake.

## Where the time goes (phase breakdown)

Each mode's `summary.md` splits the end-to-end time into phases, so a slow mode can be explained, not
only measured. **How end-to-end is measured:** the locustfile's `Generation / End-to-End` flow is
client-side time from just before `POST /projects` to after the downloaded ZIP is checked, in one
Locust task. The 1 to 3 s wait between tasks is not in it. In SSE mode the client learns that design
finished from the stream's `done` event (the server checks the database every 0.5 s,
`progress_events.POLL_INTERVAL`). In polling mode it polls `GET /design-runs/{id}` every 1 s. In both
modes the compilation is polled every 1 s.

Each generation is cut at points in time that follow one another. Each phase runs from the previous
point to its own, so a generation's phases add up to its end-to-end time exactly. Means add up across
phases; p95s do not:

| Phase | From → to | Source of the second point |
|---|---|---|
| Project / Create, then the design request is sent | task start → `POST /design-runs` sent | Locust |
| Design / Create (API: request analysis), only when it asks questions | → its response | Locust |
| needs_input reaches the client, answers sent, only when it asks questions | → `POST .../answers` sent | Locust |
| Design request until its job is enqueued: Answers' screening, or, with no questions, all of Create (it enqueues before it responds) | → RQ `enqueued_at` | Redis |
| **Design queue wait** | → RQ `started_at` (a design worker took it) | Redis |
| **Design worker execution** | → `design_runs.completed_at` | Postgres |
| **Design completion until the client sees it** | → the locustfile's `Design / Completion` event | Locust |
| Compilation / Create until its job row exists | → `jobs.created_at` | Postgres |
| **Compilation queue wait** | → `jobs.started_at` (the compile-worker claimed it) | Postgres |
| **Compilation worker execution** | → `compilations.completed_at` | Postgres |
| **Compilation completion until the client sees it** | → `Compilation / Completion` event | Locust |
| Download and ZIP check | → end of the task | Locust |

The client, Postgres, Redis and the workers run on one Docker host and read one clock. A generation
counts only if it succeeded and every point was found. `summary.md` says how many were left out and
which point they were missing. RQ deletes a finished job's hash 500 s after the job ends, so
`run.sh` samples Redis every 20 s.

## Pass criteria

BE-19's targets, agreed between Backend and DevOps. `summarize.py` checks them for each mode
(`TARGETS`), and `run.sh` exits 0 only if every mode met all of them and fake mode was verified after
each mode.

| Target | Required | How it is measured |
|---|---|---|
| Load | 10 users for 5 minutes, per mode | Locust's user count, and the time from the test's start to its stop (`run.json`) |
| API p95 | ≤ 500 ms | Locust's client-side p95 over every real HTTP request of the mode. The locustfile's `FLOW` events (end-to-end, design and compilation completions) are synthetic and not counted (BE-19, "Limitations") |
| End-to-end p95 | ≤ 30 s, **with Fake AI only** | The `Generation / End-to-End` flow: request, design, compilation and a valid ZIP. At least one generation must complete |
| Errors | < 1% | Failed HTTP requests over all HTTP requests of the mode |
| SSE failures | 0 (SSE mode) | Failed streams plus failed SSE completions; every completion must also have verified its `Last-Event-ID` reconnect |
| Failed jobs | 0 | Design runs, compilations and jobs created during the mode with status `failed`, after the queues drained |

Kept from before, also required: the queues drain within 2 minutes after each mode's load; no failed
generation flows; no Locust exceptions; Locust exits 0. Locust runs with `--exit-code-on-error 0`, so
a failed request counts against the error-rate target rather than failing the run on its own, but
Locust still exits non-zero on its own errors and when BE-19's safety preflight refuses to start.

**Only `full`, unchanged, at `sources.env`'s commit, on a GitHub runner, with no other container on
the host, is the official BE-19 acceptance run** (`verdict.txt`: `official=1`). `full` on a laptop runs
the same load and checks it the same way, but says "not official". Every other run (`short`, or any
override, including `PERF_BACKEND_REF`) checks the same latency, error, SSE and job targets, but the
load it must show is the one it asked for, and `summary.md` and `verdict.txt` say "not BE-19
acceptance".

**Fake AI only.** The end-to-end target and every number in this file are with Fake AI: they measure
the API, the queue, the workers and SSE, never a model's latency or cost. They say nothing about a
live run.

These targets replaced the interim 240-request floor (from Backend's migration test, never a load
target), and `PERF_MIN_REQUESTS` with it: `run.sh` now refuses that variable.

## Pin moved to Backend `dbd16aa`, and the first phase breakdown (13 Dec 2026)

`sources.env` now pins Backend `dbd16aa`: #126's merge, on top of #105 (`c76042f`) and #117
(`43b8579`). The release pin (`devops/release/sources.env`) is unchanged. The official baseline at
this pin is `perf.yml`'s `full` run on a GitHub runner (see "Official acceptance run"), not recorded yet.

**DevOps's `ai/` tree (`6c6947f`) still has no `screen_spec`.** So at this pin every compilation gets a
503 (run 1 below) until AI's tree arrives through main (#96). The smoke run below used origin/AI's
`ai/` tree (`56ff55e`), put in a throwaway worktree for this one run (`environment.txt`: "with local
changes").

**`20261213T165900Z-short`: a smoke run on a laptop, not official and not acceptance: PASSED.** Contention
check on: no other container on the Docker host before or after either mode (12 CPUs, load average
2.5 to 5.7). 3 users, 120 s per mode, the autoscaler reached 2 workers of each kind in both modes.

| | SSE | Polling |
|---|---:|---:|
| API p95 (≤ 500 ms) | 116 ms | 84 ms |
| End-to-end p50 / p95 (≤ 30 s) | 11.78 s / 17.99 s | 10.48 s / 16.97 s |
| Errors | 0 of 325 | 0 of 475 |
| SSE | 52 streams, 26 completions, 0 failed, 26 reconnects verified | n/a |
| Generations completed, failed jobs | 26, 0 | 28, 0 |

Where the time goes (means; all 26 and 28 generations had every timestamp). The fake pipeline asks no
questions at this pin, so `Design / Create` enqueues the design job itself. The run's own `summary.md`
was written before the fix for that case, which showed a −7 ms "Answers" phase. This table is the fixed
`summarize.py` on the same files:

| Phase | SSE | Polling | SSE − polling |
|---|---:|---:|---:|
| Project / Create, then the design request is sent | 42 ms | 44 ms | −1 ms |
| Design / Create until its job is enqueued | 378 ms | 57 ms | +321 ms |
| Design queue wait | 895 ms | 594 ms | +302 ms |
| Design worker execution | 5.91 s | 5.30 s | +611 ms |
| Design completion until the client sees it | 316 ms | 463 ms | **−147 ms** |
| Compilation / Create until its job row exists | 11 ms | 9 ms | +1 ms |
| Compilation queue wait | 1.38 s | 1.25 s | +130 ms |
| Compilation worker execution | 3.41 s | 2.98 s | +429 ms |
| Compilation completion until the client sees it (polled) | 577 ms | 473 ms | +104 ms |
| Download and ZIP check | 65 ms | 43 ms | +22 ms |
| **End-to-end** | **12.99 s** | **11.22 s** | **+1.77 s** |

What this smoke run says about the gap, at 3 users only:

- **Delivery is not the cause.** SSE shows a finished design to the client 147 ms sooner than polling
  (316 ms against 463 ms). That matches the server's 0.5 s check against the client's 1 s poll.
- **Part of the gap is run order.** SSE runs first, on a stack that has just started. Its generations
  that started in the first 30 s averaged 18.58 s end to end against 11.66 s for the rest. For polling
  it was 12.34 s against 10.85 s. `Design / Create`'s p95 was 3.00 s in SSE mode against 126 ms in
  polling, and the api peaked at 103% CPU in SSE mode against 46% in polling. Leaving out the first 30 s
  of each mode, SSE is about 0.8 s slower than polling, not 1.8 s. Since then, every run starts with a
  60 s unmeasured warm-up (see "Profiles"), so SSE is no longer measured on a cold stack.
- **The rest is server-side execution, not the client.** Worker execution and queue waits are longer in
  SSE mode, and the api's mean CPU was 34% in SSE mode against 14% in polling (it re-reads each open
  stream's run every 0.5 s). Whether this is what made the 12 Dec gap about 4 s at 10 users needs the
  `full` load on a runner. Its `summary.md` now carries the same table.

## Runs with BE-19's targets (12 Dec 2026)

Laptop runs, so none is official (see "Official acceptance run"). Also, `sources.env` still pins
Backend `cb91c5e`, from before #105. These runs used
`PERF_BACKEND_REF` set to #105's head, `e8cae4c`, with the `full` load (10 users, 300 s per mode), so they
are labelled `custom`. Same laptop as the baseline below; Docker Desktop on WSL2, 12 CPUs, 7.6 GiB.

1. **`20261212T021826Z-custom`, with this branch's `ai/` tree (`6c6947f`): FAILED, as it should.**
   Every `POST /api/v1/compilations` returned 503 (128 of 128 in SSE mode, 162 of 162 in polling).
   Backend at `e8cae4c` screens every spec before compiling (BE-14, AI-06's `screen_spec`), and this
   `ai/` tree predates `screen_spec` (AI #95), so the screen is unavailable and Backend fails closed.
   So a Backend past #105 needs an `ai/` tree from AI `fb02e0d` or later, which arrives here through
   main (#96, #97). What did work: all 10 users passed #105's safety preflight in both modes, marked
   requests were accepted, and design runs and SSE streams had no failures.
2. **`20261212T023417Z-custom`, with AI's `ai/` tree (`6cca453`, origin/AI), put in the working tree
   for this one local run only (`environment.txt` says "with local changes" and names the committed
   tree): FAILED, on one target.**

   | Target | SSE | Polling |
   |---|---:|---:|
   | Load | 10 users, 324 s | 10 users, 321 s |
   | API p95 (≤ 500 ms) | 91 ms | 39 ms |
   | End-to-end p95 (≤ 30 s) | **31.13 s: missed** | 26.55 s |
   | Errors (< 1%) | 0 of 1,171 | 0 of 3,533 |
   | SSE failures (0) | 0 of 212 streams and 106 completions; 106 of 106 reconnects verified | n/a |
   | Failed jobs (0) | 0 | 0 |
   | Generations completed | 106 | 124 |
   | Verdict | FAILED | PASSED |

   Where the time goes: the design worker averaged 93% (SSE) and 96% (polling) of its 1-CPU cap, with
   up to 8 design runs waiting, and design took 23.5 s p50 in SSE mode against 19.3 s in polling. So the
   queue in front of the single design worker is what pushes SSE's end-to-end p95 past 30 s. The API is
   far inside its target (server-side p95 63 ms and 39 ms). This run had one fixed worker of each
   kind. The decision since: no fixed second design worker; the stack runs OPS-20's autoscaler instead,
   as production is designed (run 3).
3. **`20261212T212834Z-custom`, with the autoscaler, `e8cae4c` and AI's `ai/` tree (`a60bc18`, origin/AI
   that day, in the working tree for this run only): FAILED. Not official (shared host); no local rerun:
   the official run is `perf.yml`'s.** Other sessions' containers shared the Docker host during the whole
   run. Five were running during the polling load (21:42 UTC), one of them at 134% CPU. Windows' CPU load
   was 100%, and the Docker VM's 5-minute load average just after the run was 10.6 on 12 CPUs. There was
   no record at the start of the SSE load; `run.sh` now writes one before and after each mode
   (`contention.txt`). This table records what happened. It is not a conclusion about the autoscaler:

   | Target | SSE | Polling |
   |---|---:|---:|
   | Load | 10 users, 316 s | 10 users, 329 s |
   | API p95 (≤ 500 ms) | **888 ms: missed** | **1.31 s: missed** |
   | End-to-end p95 (≤ 30 s) | **80.11 s: missed** | **51.06 s: missed** |
   | Errors (< 1%) | 0 of 1,514 | 1 of 2,551 (a dropped connection) |
   | SSE failures (0) | 0 of 182 streams and 91 completions; 91 of 91 reconnects verified | n/a |
   | Failed jobs (0) | 0 | 0 (1 failed generation flow: the dropped connection) |
   | Generations completed | 91 | 89 |
   | Max workers reached (worker / compile-worker) | 6 / 5 | 6 / 5 |
   | Autoscaler: scale errors, configuration mismatches | none | none |
   | Verdict | FAILED | FAILED |

   What did work: the autoscaler scaled this stack. Its configuration hashes matched every time, and it
   went from 1 to 6 design workers and from 1 to 5 compile workers in both modes. It reached 6 design
   workers within 40 s of the load starting and 5 compile workers within 80 s. Fake mode was verified on
   every replica after each mode. What it means for the 30 s target is for the official run on a GitHub
   runner.

**Open question for Backend: SSE design is about 4 s slower than polling.** In run 2 (one worker of
each kind, the same load), design took 23.5 s p50 in SSE mode against 19.3 s in polling, and
end-to-end p95 was 31.13 s against 26.55 s. The design worker was saturated in both modes, so the extra
time may be what serving the streams costs the worker or the api, or how the locustfile times an SSE
completion against a polled one. Run 3 doesn't settle it (the host was shared). Backend: is this
expected, and is it in the server or in the measurement? **13 Dec:** each summary now has a phase
breakdown ("Where the time goes"). The first smoke run with it (above) puts the difference in server-side
execution and in SSE running first on a cold stack, not in delivery. Runs now warm the stack up before
the first mode, which removes the cold-stack part. The `full` run on a runner is what can confirm the
rest at 10 users.

## Baseline (done-when evidence, the 5-user profile before the targets)

This is the evidence for "BE-19 runs against it". Its profile (SSE, 5 users, 180 s, the 240-request
floor) is no longer `full`, so later runs are not compared with it. `sources.env` moved past #105 on
13 Dec (`dbd16aa`). The new baseline is `perf.yml`'s first `full` run at that pin.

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
| HTTP requests | **573** (the interim floor then: ≥ 240) |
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
2. **The pass criteria are the gate.** A run that misses a BE-19 target fails, whatever else it shows.
3. **Then compare each mode's `summary.json`** with the same mode of the baseline. These are signals to
   investigate below the targets. Start from these ratios and tighten them once a few runs show the
   run-to-run noise:
   - HTTP p95 more than 1.5 times the baseline's;
   - throughput or completed generations below 0.8 times the baseline's;
   - end-to-end p95 more than 1.25 times the baseline's;
   - worker memory more than 1.5 times the baseline's.
4. **Look at where the change is.** Use `prometheus/p95_by_route_s.range.json` (or Grafana, with
   `PERF_KEEP=1`) for a route, `docker-stats.csv` for a container, and `queue_depth.range.json` for the
   worker backlog.
5. **Record a new baseline** in this file, in the same PR, when you move `sources.env`, the limits, the
   worker count or a profile.

## CI: the official acceptance run

`.github/workflows/perf.yml` runs `run.sh` by hand only (`workflow_dispatch`, input `full` or `short`,
default `short`) on `ubuntu-24.04`:

- It checks that `compose.perf.yaml` is valid both alone (what the autoscaler computes its hashes from)
  and with the autoscale overlays (as `run.sh` starts it).
- It runs the whole stack, the autoscaler included, exactly as on a laptop.
- It writes the environment, the verdict, the fake-mode check, the other containers on the host
  (`contention.txt`) and the summary to the job summary.
- It uploads the results folder as an artifact, kept for 30 days.
- It always tears the stack down.

It is not a PR check: it is for measuring, not for gating. `full` takes about 45 minutes on a fresh
runner (15 to 20 to build the images and download the model, then about 10 per mode), and the job's
timeout is 90 minutes.

### Official acceptance run

**BE-19's acceptance result is `perf.yml` with `full`**, because a GitHub-hosted runner is a fresh VM
with nothing else on its Docker host, so runs are comparable and nobody's other work skews them. A
laptop run on 12 Dec showed why this matters: other sessions' containers shared the host, and every
latency target was missed (run 3 above). `run.sh` marks the run official (`verdict.txt`: `official=1`,
and the summary's heading) only when all of these hold:

- the `full` profile with no override, so the backend is `sources.env`'s commit;
- `GITHUB_ACTIONS=true` (a GitHub runner);
- no container outside the `skillforge-perf` project, before or after either mode (`contention.txt`).

Before it can run:

1. **`perf.yml` on `main`.** GitHub only offers `workflow_dispatch` for a workflow on the default
   branch. Once there, dispatch it on the branch to measure (`gh workflow run perf.yml --ref <branch>
   -f profile=full`); the run uses that branch's files.
2. **`sources.env` past Backend #105**, once #105 is merged into Backend. That PR records the result here
   as the new baseline.
3. **An `ai/` tree with `screen_spec`** (AI `fb02e0d` or later) on the branch measured. Backend past #105
   fails closed without it (run 1 above).

**The runner's size.** The repository is public, so `ubuntu-24.04` is a 4-vCPU, 16 GB VM. The
autoscaler can start up to 6 design and 5 compile workers, each capped at 1 CPU, so a full scale-out
asks for more CPU than the runner has, and the replicas share it with the api and PostgreSQL. That is
part of what is measured. `contention.txt` only counts other containers, so look at the mode's
`docker-stats.csv` for how far the stack scaled. If the official run misses a latency target while
the stack is at its maximum replicas, the next question is the runner's size against the autoscaler's
maximum, and that is a decision, not a tuning change.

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
