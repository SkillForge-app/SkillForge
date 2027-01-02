# Local stack (OPS-03)

One command starts the shared services every department develops against. It's defined in the root
`compose.yaml`:

| Service | Profile | What | On your machine | From another container |
|---|---|---|---|---|
| `postgres` | (always) | PostgreSQL 18 + pgvector 0.8.6 | `127.0.0.1:5433` | `postgres:5432` |
| `redis` | (always) | Redis 8.8 | `127.0.0.1:6379` | `redis:6379` |
| `migrate` | `api`, `worker` | One-shot: Backend's `alembic upgrade head` | | |
| `api` | `api` | Backend's FastAPI app (`backend/`) | `http://127.0.0.1:8000` | `api:8000` |
| `model-init` | `worker` | One-shot: fills the embedding-model cache | | |
| `worker` | `worker` | RQ worker, queue `skills`: design runs, benchmark runs | (no ports) | |
| `compile-worker` | `worker` | Backend's compile worker: compile jobs from PostgreSQL, package upload | (no ports) | |
| `web` | `web` | Frontend's Next.js app (`frontend/`) | `http://127.0.0.1:3000` | `web:3000` |
| `objectstore`, `objectstore-init` | `objectstore` | S3-compatible storage (SeaweedFS), DE's three buckets and the write-once ledger | `http://127.0.0.1:9000` | `http://objectstore:8333` |
| Monitoring (`devops/monitoring/compose.monitoring.yaml`) | `monitoring` | Prometheus with AI-21's alerts, Alertmanager to on-call, Grafana | `:3001` (Grafana), `:9090`, `:9093` | |

- **Everything at once, the way integration day runs it:** `bash devops/compose/integration-day.sh`
  ([Integration day](#integration-day-9-december)).
- **The parts:** [Web app](#web-app), [API and workers](#api-and-workers), [Object storage](#object-storage).
- **Elsewhere:** monitoring has its own guide ([monitoring.md](monitoring.md)); so do backups and restores
  ([runbooks/backup-restore.md](runbooks/backup-restore.md)).

**Containers have no fixed names** (since OPS-12): Compose calls them `skillforge-<service>-1`. Use the service
name, from the repo root: `docker compose exec postgres ...`, `docker compose logs postgres`, `docker compose ps`.

The ports listen on `127.0.0.1` only, so nothing is reachable from your network. All values in `.env.example`
are for local development only; staging and production get theirs from the secret store.

## Prerequisites
Docker Desktop (Windows, macOS) or Docker Engine (Linux), with Compose v2: `docker compose version`. The
scripts are bash: on Windows, run them in Git Bash.

## Start
From the repo root:

```
cp .env.example .env      # once; .env is gitignored
docker compose up -d      # starts postgres and redis, in the background
docker compose ps         # both should say "healthy" after a few seconds
```

Without `.env`, compose stops with `POSTGRES_PASSWORD ... copy .env.example to .env`. Change the ports in `.env`
if 5433 or 6379 are taken.

**On the first start** (an empty data volume), postgres runs `devops/compose/postgres-initdb/10-skillforge.sh`:
1. It enables `vector` (pgvector). This always happens.
2. If `data/db/` is checked out, it applies Data Engineering's SQL in their order: `data/db/init/*.sql`,
   `schema-draft.sql`, `knowledge_views.sql`, `roles-local.sql`.
   - That gives the `knowledge` schema, the `knowledge.knowledge_chunks` view and the read-only role
     `skillforge_ai_reader`.
   - On a branch without `data/`, Docker creates an empty `data/db/` folder (Git ignores it), and only step 1
     runs.

It doesn't run again on later starts. To pick up new SQL, reset the data (below).

## Stop

```
docker compose stop       # stop; keep containers and data
docker compose down       # remove the containers; keep the data volumes
```

## Reset the data
Needed after Data Engineering changes anything in `data/db/`, or after a failed first start:

```
docker compose down -v    # removes the containers AND the volumes (skillforge_pgdata, skillforge_redisdata)
docker compose up -d      # fresh database, init runs again
```

This deletes everything in the local database and Redis. Nothing outside your machine is affected.

## Connect
`<POSTGRES_PASSWORD>` is the value in your `.env` (`skillforge_dev` unless you changed it).

| Who | Setting |
|---|---|
| Data Engineering (owner of the `knowledge` schema) | `DATABASE_URL=postgresql+psycopg://skillforge:<POSTGRES_PASSWORD>@localhost:5433/skillforge`. The same as `data/.env.example` |
| AI, reading the knowledge store (read-only, like production; the `worker` service does this) | `SKILLFORGE_VECTOR_STORE=pgvector`<br>`SKILLFORGE_PGVECTOR_DSN=postgresql://skillforge_ai_reader:<password>@localhost:5433/skillforge` (the local password is in `data/db/roles-local.sql`; `AI_READER_PASSWORD` in `.env`)<br>`SKILLFORGE_PGVECTOR_TABLE=knowledge.knowledge_chunks` |
| AI tests (`pytest -m pgvector`, which create `public.skillforge_test_*` tables) | `SKILLFORGE_PGVECTOR_DSN=postgresql://skillforge:<POSTGRES_PASSWORD>@localhost:5433/skillforge` |
| Backend, from your machine (`api` and the workers use `postgres:5432`) | `DATABASE_URL=postgresql+psycopg://skillforge:<POSTGRES_PASSWORD>@localhost:5433/skillforge` |
| Anyone, Redis | `REDIS_URL=redis://localhost:6379/0` |

From another compose service, use the hosts `postgres:5432` and `redis:6379` instead of `localhost`.

A psql shell, without installing anything:

```
docker compose exec postgres psql -U skillforge -d skillforge
docker compose exec redis redis-cli
```

## Troubleshooting
- **`docker exec skillforge-postgres ...` says `No such container`:** the container has had no fixed name since
  OPS-12; it is `skillforge-postgres-1`. Use `docker compose exec postgres ...` from the repo root instead.
- **Port 5433, 6379, 3000, 8000 or 9000 is already allocated:** something else on your machine uses it. Stop it,
  or pick another port in `.env` (`POSTGRES_PORT`, `REDIS_PORT`, `WEB_PORT`, `API_PORT`, `S3_PORT`).
- **postgres keeps restarting or never becomes healthy:** read `docker compose logs postgres`. A `skillforge:`
  line shows which `data/db/` file failed. Fix it (or ask Data Engineering), then reset the data.
- **`POSTGRES_PASSWORD` required:** you have no `.env`. Run `cp .env.example .env`.
- **`environment variable "OPENROUTER_API_KEY" not set` (or similar) when the workers start:** the worker's key
  is a compose secret, and compose needs its variable to exist. Use the scripts (they set it), or
  `export OPENROUTER_API_KEY=` (empty: fake mode) first. Never put the key in `.env`.
- **`unable to prepare context: path "./backend" not found`:** this checkout has no `backend/`. Use the scripts
  (they fetch the pinned commit), or set `SKILLFORGE_BACKEND_SRC` to a folder with Backend's code.
- **A worker is `unhealthy`:** `docker compose logs worker` (or `compile-worker`). The health check prints why:
  `docker inspect --format '{{json .State.Health}}' skillforge-worker-1`. Docker doesn't restart a container
  for being unhealthy; `docker compose restart worker` does.
- **`integration-check.sh` fails with "not within N s" after the laptop slept:** Docker's VM sleeps with it, so
  the jobs and the check's clock stop together, and the check's wait has run out by the time they wake. Seen
  once: the object store's 30-second log line stopped for 9 minutes. Check for such a gap with
  `docker compose logs objectstore | grep "ring update"`, then run the check again.
- **`worker` unhealthy after the laptop slept** ("one worker entry has lost its details"): the worker's Redis
  entry expired while the machine slept longer than `RQ_WORKER_TTL`, and RQ re-created it without its host and
  pid. It still runs jobs, but nothing can tell which container it belongs to. `docker compose restart worker`.

## Web app
The `web` service builds Frontend's Next.js app (`frontend/`) with `devops/docker/web.Dockerfile`. It's in the
`web` profile, so a plain `docker compose up` doesn't build it and still works on branches without
`frontend/`.

```
docker compose --profile web up -d --build                  # the web app alone (its /api calls then fail)
docker compose --profile api --profile web up -d --build    # with the API
docker compose --profile web logs -f web
```

- **Open** `http://127.0.0.1:3000` (change the port with `WEB_PORT` in `.env`).
- **Rebuild after a frontend change** (`--build`): the image holds a production build, not the dev server. For
  fast edit-and-reload work, Frontend's `npm run dev` in `frontend/` is still the tool.
- **How the browser reaches the API:** same-origin. The browser calls `/api/...` on the web app's own origin
  (the only one its CSP allows, `connect-src 'self'`), and the Next.js server forwards it to the API
  (Frontend's rewrite in `frontend/apps/web/next.config.ts`).
  - The target is `API_INTERNAL_URL`, `http://api:8000` in compose: a service name, because the Next.js
    server runs in the compose network, not in your browser.
  - A standalone Next.js build fixes its rewrites at build time, so it is a **build arg**: changing it needs
    `--build`.
  - Outside compose, Frontend's `npm run dev` on your machine uses Frontend's default target,
    `http://127.0.0.1:8000`: the API published by `--profile api`.
  - `NEXT_PUBLIC_API_BASE_URL` is fixed **empty** in compose and no longer read from `.env`; delete an old line.
    Frontend's API client prefixes it to every call (`lib/api/client.ts`). Any absolute URL there would be a
    second origin, and Frontend's own CSP (`connect-src 'self'`) blocks that in the browser. An old
    `.env` line (`http://localhost:8000`, the earlier default) would have broken every call.
  - The `compose` workflow checks both: `/api/:path*` goes to `http://api:8000/api/:path*`, and the browser
    code holds no API origin (`devops/compose/web-rewrite-check.js`).
- **The site's own origin** (`NEXT_PUBLIC_SITE_URL`, P0-8): canonical links, `robots.txt` and the sitemap use it.
  Next.js inlines it at build time, so it is a build arg too, and Frontend's production build fails without it.
  compose gives `http://localhost:3000` (set `NEXT_PUBLIC_SITE_URL` in your shell or `.env` to change it);
  `devops/deploy/compose.production.yaml` gives the host's `PUBLIC_BASE_URL`, else the staging origin. Every build
  is `noindex` unless it is built with `NEXT_PUBLIC_INDEXABLE=true`, which nothing in `devops/` sets.
- **The image** (`skillforge-web:local`):
  - three stages: dependencies, build, runtime;
  - it runs Frontend's standalone Next.js server as the non-root `node` user, on port 3000;
  - the standalone server doesn't serve `.next/static` or `public/` on its own, so the image copies them next
    to it;
  - local `.env*` files and Frontend's tests (`**/test`, `*.test.ts(x)`) are never sent to the build
    (`devops/docker/web.Dockerfile.dockerignore`). Tests are excluded because the pinned Frontend commit's
    `apps/web/test/` imports vitest, which `package.json` doesn't install, so `next build` failed type-checking
    them ([For Frontend](#for-frontend)).

## API and workers
Backend's API and its two workers, plus AI's model cache, from one Dockerfile
([The Python images](#the-python-images)):

```
export OPENROUTER_API_KEY=                                         # empty: fake mode (see Secrets)
docker compose --profile api --profile worker up -d --build        # everything Backend needs
docker compose --profile api --profile worker logs -f api worker compile-worker
docker compose --profile api up -d --build                         # the API alone: runs are queued, nothing runs them
```

`backend/` comes from this checkout. On a branch without it (DevOps, `main` today), the scripts use the
commit releases pin (`devops/release/sources.env`), exported by `devops/demo/fetch-sources.sh` to
`.demo/src/backend`; by hand: `SKILLFORGE_BACKEND_SRC=./.demo/src/backend`.

### migrate and api
- **Migrations:** `migrate` runs `alembic -c backend/alembic.ini upgrade head` and exits. `api` and both
  workers start only after it exits with 0, and it runs on every `up`. A failed migration leaves them stopped:
  `docker compose --profile api logs migrate`.
- **Open** `http://127.0.0.1:8000/health` (the Backend head serves `/docs` only with `DEBUG=true`). Port: `API_PORT`.
- **Rebuild after a backend change** (`--build`): the image holds the code, not a live mount.
- The API mounts the `artifacts` volume **read-only**: it serves the files the compile worker writes.
- The API mounts the `models` volume **read-only** too, with `HF_HUB_OFFLINE=1`: in real LLM mode it embeds text in
  the request (the registry gap check on `POST /design-runs` and on answers, registry search, publishing). With
  `--profile worker` (or production) it starts after `model-init`; with `--profile api` alone it starts without
  the model, and fake mode never needs it. See [Model cache](#model-cache).
- **Logs rotate** for `web`, `api`, `worker` and `compile-worker`: Docker's json-file driver, at most 3 files of
  10 MB per container (`x-logging` in `compose.yaml`), so a long integration day can't fill the disk.
  `docker compose logs` and monitoring's `ai-metrics` read them as before. The one-shot services and the data
  stores keep Docker's default.

### worker (RQ)
- **What it runs:** `rq worker --with-scheduler skills`. That is design runs (Backend gives each job 900 s) and
  benchmark runs; `--with-scheduler` re-queues Backend's delayed retries.
- **Before it starts**, `devops/docker/worker_check.py` checks the embedding model offline (the `models` volume,
  read-only, `HF_HUB_OFFLINE=1`) and logs the LLM mode in one line:
  `worker: LLM mode FAKE: no model is called; ...` or `worker: LLM mode LIVE: OpenRouter, OPENROUTER_API_KEY is set`.
  With an empty cache it exits 1 with a message naming model-init, and restarts until the cache is filled.
- **Retrieval** reads DE's `knowledge.knowledge_chunks` through DE's read-only role
  (`SKILLFORGE_VECTOR_STORE=pgvector`). It's opened lazily, so fake mode never queries it.
- **Health:** `worker_health.py rq`. A worker of this container (same hostname, pid alive) is registered in
  Redis, and its heartbeat is younger than `RQ_WORKER_TTL` (90 s).
- **AI's rate limits are per process:** the provider sees worker processes × the limits.

### compile-worker
- **What it runs:** `python -m backend.app.worker`. It takes queued compile jobs from PostgreSQL (no Redis
  queue) and runs each in a subprocess with a 300 s limit, up to 3 attempts. Then it writes the files to
  `/artifacts` and, with `PACKAGE_STORAGE_ENABLED=true`, uploads `package.zip` to `skillforge-packages`.
- **It never calls a model**, so it doesn't get the OpenRouter key (see [Secrets](#secrets)).
- **Health:** `worker_health.py compile`. The worker process is running and PostgreSQL answers. Backend's
  worker has no heartbeat, so a loop that is alive but stuck isn't detected ([For Backend](#for-backend)).

### Both workers
| | `worker` | `compile-worker` |
|---|---|---|
| User | 10001 (`app`), non-root | the same |
| Root filesystem | writable, for the secret (see [Secrets](#secrets)); as uid 10001 it can write only `/tmp`, `/var/tmp` and its volumes | read-only; `/tmp` is a tmpfs |
| Capabilities | none (`cap_drop: ALL`, `no-new-privileges`) | the same |
| Limits | 2 GB memory, 2 CPUs, 256 processes | 1 GB, 1 CPU, 128 processes |
| Restart | `unless-stopped` | the same |
| Logs | json-file, rotated at 10 MB, 3 files | the same |
| Waits for | `migrate` (exit 0), `redis` (healthy), `model-init` (exit 0), `objectstore-init` (exit 0, only with that profile) | `migrate`, `redis`, `objectstore-init` (only with that profile) |
| Writable volumes | `artifacts` (`models` read-only) | `artifacts` |
| Secret | `openrouter_api_key` | none |

**Package storage** (`PACKAGE_STORAGE_ENABLED`, default `false`): `true` only together with
`--profile objectstore`; `integration-day.sh` and `DEMO_STORAGE=1` set both. Download links are presigned for
`S3_PUBLIC_ENDPOINT` (default `http://127.0.0.1:<S3_PORT>`), a URL **your browser** can reach: the API signs
for that host, never for `objectstore:8333`.

### When a worker dies
Shown by `integration-check.sh --kill` ([Evidence](#evidence)):

- **The RQ worker** (killed mid-design-run, `SIGKILL`; a crash or an OOM kill looks the same):
  1. Docker restarts it within seconds (`restart: unless-stopped`).
  2. The dead worker's job stays in RQ's started registry until its heartbeat expires (90 s).
  3. The next registry sweep (`--maintenance-interval 60`; an idle worker sweeps between Redis waits of
     `RQ_WORKER_TTL - 15` = 75 s) moves it to the failed registry with `AbandonedJobError`.
  4. Backend's failure callback marks the design run `failed`, `error_code` `worker_failure`. It's **not
     retried**: the user starts it again. Nothing half-written stays behind, because the run's spec version is
     saved in the same transaction that completes it.
  - Measured: 155 s from the kill to `failed`. With RQ's defaults (420 s TTL, 600 s interval), the same takes
    7 to 17 minutes, so compose sets both.
- **`docker compose stop worker`** (`SIGTERM`): RQ stops taking jobs, and the running one may finish for 60 s
  (`stop_grace_period`); after that it is killed and fails the same way.
- **The compile worker** (killed mid-job, executor subprocess and all):
  1. Docker restarts it; the job stays `running`, attempt 1.
  2. Once the job is older than 330 s (Backend's 300 s limit + 30 s), Backend's stuck-job recovery
     (`recover_stuck_jobs`, on the worker's loop) re-queues it, 10 s later.
  3. Attempt 2 runs and completes; the package is uploaded once. After 3 failed attempts the job fails for good.
  - Measured: completed 343 s after the kill, on attempt 2. A dead compile worker delays a job by about 5.5
    minutes and loses nothing.

### Secrets
- **The OpenRouter key** is the only secret, and only `worker` and `api` get it: both call models in live mode
  (the api analyses and screens each request itself, in the request). `compile-worker` makes no model calls and
  doesn't get it. Compose copies it from the shell's `OPENROUTER_API_KEY` (the Codespaces secret) into
  `/run/secrets/openrouter_api_key` inside those containers. The images' entrypoint
  (`devops/docker/worker-entrypoint.sh`) exports it to the container's main process.
  - It's never in `.env`, `compose.yaml`, a host file or `docker inspect`; `demo.sh` refuses an `.env` with it.
  - **Unset**, compose refuses to create `worker` and `api`. **Empty** means fake mode, with no key: compose may still
    create the secret file, empty (it does on the GitHub runner, and CI checks it is empty), and the entrypoint
    exports only a non-empty key. The scripts export it empty unless you choose live mode.
  - **That's why `worker`'s root filesystem is writable** (Alertmanager's too, in monitoring): compose refuses an
    environment secret in a read-only container ("`file` is the sole supported option"), and a `file:` source
    would leave the key in a file on the host. The image's files belong to root, so the worker (uid 10001)
    still can't change its code or packages. CI recreates the worker with a dummy key and checks the file
    arrives, `docker inspect` doesn't show it, and the mode stays FAKE.
  - **A changed key needs a recreate:** compose doesn't see a new secret value as a change.
    `docker compose up -d --force-recreate worker`. Switching fake to live does recreate it (its settings
    change).
- **Why not the compile worker** (the task asked for both): it never calls a model, and least privilege says a
  process that doesn't need a key doesn't hold one. If Backend's compile path ever calls a model, add
  `secrets: [openrouter_api_key]` to it.
- **Local placeholders**, not secrets: `POSTGRES_PASSWORD`, `JWT_SECRET_KEY` (Backend refuses one under 32
  bytes), `S3_ACCESS_KEY` / `S3_SECRET_KEY`, `AI_READER_PASSWORD`, all in `.env.example`.

### LLM mode
Fake by default everywhere in compose: `SKILLFORGE_PIPELINE=fake` (AI's FakePipeline, the canned examples in
`ai/examples/`) and `SKILLFORGE_LLM_BACKEND=fake`. Live mode is `DEMO_LLM_MODE=live` with the key set (the
scripts), or `SKILLFORGE_PIPELINE=real SKILLFORGE_LLM_BACKEND=litellm` by hand (AI accepts only `litellm` or
`fake`). **Model calls cost money on
the key**; the integration check refuses to run unless the worker logged FAKE.

`SKILLFORGE_LLM_BACKEND` goes to the worker and to the api (same variable, same fake default): the api calls
models itself, in the request (the analysis and safety screening on `POST /design-runs`, the spec screening on
`POST /runs`), so in live mode both get `OPENROUTER_API_KEY`, as a secret ([Secrets](#secrets)). Both also embed
with the local model ([Model cache](#model-cache)).

## The Python images
`devops/docker/python.Dockerfile` builds every Python image from the repo root through an allow-list
(`python.Dockerfile.dockerignore`), with `backend/` as the named build context `backend`
(`SKILLFORGE_BACKEND_SRC`). It replaces `api.Dockerfile` and `worker.Dockerfile`. Targets:

| Target | Image | Used by |
|---|---|---|
| `api` | `skillforge-api` | `migrate`, `api` |
| `worker` (the last stage: the default) | `skillforge-worker` | `model-init`, `worker`, `compile-worker` |
| `ai` | `skillforge-ai` | monitoring's `ai-metrics`, `ai-test-events` (AI only, no `backend/`) |
| `backend-tests` | `skillforge-backend-tests` | CI only: Backend's tests that need `ai/` |

- **One environment for Backend and AI:** the API imports AI too, because `POST /design-runs` builds the
  pipeline. The two locks are merged:
  1. AI's lock (`uv export --locked --extra pgvector`), hash-checked, `--no-deps`.
  2. Backend's lock on top, hash-checked. Where both pin a package, Backend's version wins: anyio, boto3,
     botocore, certifi, psycopg, psycopg-binary, pydantic, pydantic-core, s3transfer, typing-inspection.
  3. `uv pip check`: every installed package's requirements are met (152 packages). A conflict fails the build.
- **`ai/` is installed as a package**, the `skillforge` distribution: an editable install, built with hatchling
  from `ai/pyproject.toml`, whose `.pth` file puts `/app/ai` on the path. So `core` and `evaluation` import with
  no `PYTHONPATH` and no `sys.path` code (CI checks with `python -I`).
  - It's editable because AI finds `prompts/`, `examples/` and its data through `Path(__file__)`, which a
    wheel wouldn't keep.
  - The build tools are hash-pinned in `devops/docker/ai-build-requirements.txt`, resolved with AI's own
    `exclude-newer` date.
- **What's in it from `ai/`:** `core/`, `evaluation/` (benchmark jobs import it; it was excluded before),
  `prompts/`, `examples/`, `ops/`, `tests/fixtures/`. Never `evaluation/*/runs/`, `.env*`, caches.
- **From `backend/`:** `app/`, `migrations/`, `alembic.ini`, the lock; never `tests/` or `.env*`. Backend's code
  is at `/app/backend`, imported as `backend.app…` (`PYTHONPATH=/app`).
- **Runs as** the non-root user `app` (uid 10001). No `.env`, venv or model is ever copied in.

### Model cache
AI's retrieval and the registry gap check embed text with a local model (`local/BAAI/bge-small-en-v1.5`, about
66 MB), pinned in `ai/core/llm/models.yaml` by repo, revision, file and sha256.

- **`model-init`** runs `python -m core.llm.local_embed download` into the `models` volume (`skillforge_models`,
  `SKILLFORGE_MODEL_CACHE=/models`). It's idempotent (a second run downloads nothing) and it's the only writer;
  a file that doesn't match its sha256 makes it fail, and then neither the worker nor (with the worker profile
  or in production) the api starts.
- **Who reads it:** the `api` and the `worker`, read-only, with `HF_HUB_OFFLINE=1`: a missing model fails at
  once and is never downloaded inside a request or a job.
- **For Data Engineering:** when DE's workers join compose, they mount the same `models` volume read-only, with
  `HF_HUB_OFFLINE=1` and `SKILLFORGE_MODEL_CACHE=/models`.
- **A new model pin** goes into a new folder in the same volume: run `model-init` again.
- **Reset the cache:** `docker compose --profile worker down`, `docker volume rm skillforge_models`, then `up`.

## Object storage
S3-compatible object storage for Data Engineering's pipeline (`data/docs/object-storage.md`) and Backend's
packages: the buckets `skillforge-raw`, `skillforge-clean` and `skillforge-packages`, and the write-once
`skillforge-ledger` ([below](#the-ledger-bucket)). It's in the `objectstore` profile, so a plain `docker compose up`
doesn't start it.

```
docker compose --profile objectstore up -d --build      # the store, then objectstore-init (plus postgres and redis)
docker compose --profile objectstore logs objectstore-init
docker compose --profile objectstore run --rm objectstore-init smoke   # the boto3 calls DE's storage/s3.py makes
```

- **Settings** (`.env`, from `.env.example`): `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_PORT`. Data Engineering's
  code reads `S3_ENDPOINT=http://127.0.0.1:9000` (`http://objectstore:8333` from another compose service) and
  the same two keys. **The store refuses to start while either key is empty**: SeaweedFS without credentials lets
  anyone in. An `.env` made before OPS-12 lacks them; copy the three lines from `.env.example`. The ledger's own
  key, `S3_LEDGER_ACCESS_KEY` and `S3_LEDGER_SECRET_KEY`, is required the same way ([below](#the-ledger-bucket)).
- **`objectstore-init`** runs on every `up`, changes nothing when everything is already there, and writes no object:
  - it creates the four buckets if they are missing;
  - it sets one lifecycle rule on `skillforge-raw`: objects expire **35 days** after upload. That's the safety net
    behind Data Engineering's daily job, which deletes raw pages at 30 days and clears their database rows first
    (`data/docs/object-storage.md`, section 4);
  - it sets the ledger's no-delete policy, then turns on versioning there;
  - it reads the rule, the policy and the versioning back from the store, and fails if one isn't what it set, or
    if any other bucket has a lifecycle rule;
  - it checks what the ledger key may do (below).
- **Expiry is not on time.** The store's maintenance worker runs the lifecycle job once a day, so an object can
  outlive its 35 days by up to a day. To run it now:
  `echo 's3.lifecycle.run-shard -shards 0-15 -s3 localhost:18333 -refresh 1s -runtime 30s' | docker compose exec -T objectstore weed shell -master=localhost:9333`
- **Only the S3 port is published**, on `127.0.0.1`. The store's admin UI (12535, no password), master (9333) and
  filer (8888) stay inside the container.
- **Data** is in the `skillforge_objectdata` volume. `docker compose down -v` without the profile leaves the
  store and this volume alone; `docker compose --profile objectstore down -v` removes them too (the buckets are
  then gone).

### The ledger bucket
`skillforge-ledger` holds one JSON file per event, `ledger/<yyyy>/<mm>/<event_id>.json`, and is **write-once**: a
file, once written, is never deleted, and the bytes first written under a key are never lost. A versioned bucket.

- **Its own key**, `S3_LEDGER_ACCESS_KEY` and `S3_LEDGER_SECRET_KEY` (`.env.example`). It may put and get in this
  bucket and nothing else: no list (of objects or versions), no delete, no other bucket, no change to the bucket's
  policy, versioning or settings. It can get an old version by its `VersionId`. The
  `objectstore` service gives it to SeaweedFS as a second identity (`ledger-writer`, in an identity file it writes
  at every start). The store refuses to start while either value is empty, equal to `S3_ACCESS_KEY`, or holds a
  character other than letters, digits and `_+/=.-`. An `.env` made before the ledger lacks them; copy the two
  lines from `.env.example`. To change the key, change `.env` and run `up -d` again: the store is recreated and
  the old key stops working (tested).
- **How to write:** every PUT sends `If-None-Match: *` (boto3: `put_object(..., IfNoneMatch="*")`). When the key
  already exists, the store answers **412 PreconditionFailed** and keeps the first file. Treat a 412 as "already
  written": get the file and compare. The same bytes mean a retry of the same event; different bytes mean two
  events claimed one `event_id`, which is a bug to report, never to overwrite. Tested with 32 writers putting the
  same new key at once, 200 rounds: exactly one 200 per key, every time.
- **What the store enforces, and what it doesn't:**
  - **Delete: refused**, for every key and to the admin key too: single and batch deletes, deletes of a version
    (`?versionId=`), and a plain delete, which in a versioned bucket would add a delete marker. It's a bucket
    policy (`LedgerNoDelete`: `s3:DeleteObject`, `s3:DeleteObjectVersion`), because SeaweedFS's `Write` permission
    includes delete. Only the admin key can remove the policy, and the next `objectstore-init` puts it back.
  - **Overwrite: refused (412) when the writer sends `If-None-Match: *`; kept as history when it doesn't.**
    SeaweedFS 4.53 can't be made to require the header: it stores a policy condition on `s3:if-none-match` but
    doesn't evaluate it (such a policy refused every put, with the header or without). So a PUT or a copy without
    the header still succeeds and becomes the **current** version. Versioning keeps the original as a prior version,
    which the policy keeps anyone from deleting. Nothing is lost, but a reader that gets the key without a
    `VersionId` sees the newer bytes. The rule for the writer stands: always send the header, and review has to
    check it. To see a key's history, the admin key lists its versions (`list_object_versions(Prefix=key)`, oldest
    last). A key with more than one version means someone wrote without the header.
  - **Expiry: none.** `objectstore-init` fails if the ledger gets a lifecycle rule, which could expire current or
    old versions past the policy.
- **`objectstore-init` checks the key on every `up`**, without writing an object: it can get from the ledger (a
  missing key answers NoSuchKey), it can start a multipart upload there (aborted at once), and it is refused a
  delete, a list, a list of versions, a policy or versioning change, and any read or write in the other three
  buckets.
- **Evidence:** [devops/objectstore/evidence/2026-12-12-ledger/](objectstore/evidence/2026-12-12-ledger/README.md).
  To check a new SeaweedFS version, run `objectstore-init ledger-check 16 50` against a **scratch** project, never
  the main one: it writes files that can't be deleted. Backup and restore keep every version
  ([backup-restore.md](runbooks/backup-restore.md#the-ledger-bucket-12-december-2026)).

**Why SeaweedFS, not MinIO** (OPS-12, 28 November 2026): MinIO's community edition has been source-only since
October 2025: no binaries, no images. Its repository was archived on 25 April 2026, and its last release
(`RELEASE.2025-10-15T17-29-55Z`) gets no more fixes. SeaweedFS is Apache-2.0, maintained, publishes official
images, and implements the S3 calls and lifecycle expiry we use. Image: `chrislusf/seaweedfs:4.53`, pinned by
digest. Trivy (0.76.0, HIGH and CRITICAL) found one HIGH on it: CVE-2026-78661, in `golang.org/x/net` v0.61.0
inside `weed` (an HTML-parsing denial of service, fixed in 0.62.0); acceptable for a store bound to
`127.0.0.1`, and a reason to move to the next release that is two weeks old and clean.

## Integration day (9 December)
Every department's code in one stack, with one command, in a codespace or on a laptop:

```
bash devops/compose/integration-day.sh
```

It's `devops/demo/demo.sh` with three things set:
- the object store on, so compiled packages are uploaded (`PACKAGE_STORAGE_ENABLED=true`);
- fake LLM mode, unless you set `DEMO_LLM_MODE=live`;
- `backend/` and `frontend/` at the commits releases pin (`devops/release/sources.env`).

It builds, starts every service, seeds a demo project, prints the health table, then runs the end-to-end check
(`devops/compose/integration-check.sh`, about a minute). The first build takes about 5 minutes; later ones
reuse the cache.

| Command | What |
|---|---|
| `bash devops/compose/integration-day.sh` | Build, start, check. Safe to run again. |
| `… check` | The end-to-end check again (steps 0 to 4 in [Evidence](#evidence)). |
| `… check --kill` | Plus the crash tests (steps 5 and 6): about 7 minutes. Kills workers: not while someone demos. |
| `… status` | The health table and the URLs (codespace URLs in a codespace). |
| `… logs [service...]` | The last 200 lines (`TAIL=500` for more), e.g. `logs api worker compile-worker`. |
| `… stop` | Stop everything; keep the data. |
| `… reset` | Delete the containers **and** volumes: database, Redis, packages, model cache. Asks first. |

To follow one service live: `docker compose logs -f worker`. Its first lines say the LLM mode.

**Ports** (all `127.0.0.1`; in a codespace, the Ports tab):

| Port | What | In a codespace |
|---|---|---|
| 3000 | web | the only port that may be made Public, by hand |
| 8000 | api (`/health`) | Private |
| 9000 | object store: package download links | Private |
| 5433, 6379 | postgres, redis | never forwarded |
| 3001 | Grafana (`DEMO_MONITORING=1`) | Private |

**What each team runs:**
- **Backend:** your branch's head instead of the pin: `SOURCES=heads bash devops/compose/integration-day.sh`,
  or one commit with `DEMO_BACKEND_REF=<branch or full SHA>`. Watch
  `… logs api worker compile-worker`. A design run that ends `failed` / `worker_failure` means a worker died
  under it ([When a worker dies](#when-a-worker-dies)).
- **Frontend:** `DEMO_FRONTEND_REF=<branch or SHA>`, then open port 3000. API calls go through `/api` on the same
  origin; a 500 on `/api/...` means the API is down: `… logs api`.
- **AI:** `ai/` comes from the checkout. To try the AI branch, in your own codespace:
  `git fetch origin AI && git checkout FETCH_HEAD -- ai`, run the command, and `git checkout HEAD -- ai` after.
  Live mode only by agreement (it spends the demo key): `DEMO_LLM_MODE=live`.
- **Data Engineering:** your `data/db/` SQL is applied on the first start only; after a change, `… reset` and run
  again. Check the reader role with
  `docker compose exec postgres psql -U skillforge_ai_reader -d skillforge -c 'SELECT count(*) FROM knowledge.knowledge_chunks'`.
- **DevOps:** run `… check --kill` once before people join, and keep `… status` open.

In a codespace, see [Codespaces](#codespaces): machine size, ports, and where download links point.

## Codespaces
Integration day runs in a GitHub codespace with the same one command as on a laptop. Each person works in their
own codespace, and each forwarded port is Private, so only its owner can open it.

**1. Create one.** On github.com: SkillForge-app/SkillForge → **Code** → **Codespaces** → **⋯** → **New with
options**. Pick the branch integration day runs from (`DevOps` until it's merged into `main`) and the
**2-core** machine (8 GB RAM, 32 GB disk), the smallest. Or from a terminal:
`gh codespace create -R SkillForge-app/SkillForge -b DevOps -m basicLinux32gb`. The first start runs
`devops/demo/post-create.sh`: uv, the sources and the images. Wait for "post-create: done" in the creation log
before the next step. Create it the day before: the first creation is slow. Settings, quota and who pays:
[docs/devops/demo-codespaces.md](../docs/devops/demo-codespaces.md).

**Machine size: 2-core (8 GB) is enough; teams don't need a bigger one.** Two measurements added up:

| | Measured | Where |
|---|---|---|
| The editor server and the dev container, before the stack | about 2.5 GB | a real 2-core codespace (demo-codespaces.md, "Measured") |
| The integration-day stack running (api, worker, compile-worker, web, objectstore, postgres, redis) | about 0.7 GB | Docker Desktop, 8 Dec 2026 |
| A from-scratch build's peak, above that | about 1.3 GB more | Docker Desktop, 8 Dec 2026, `--no-cache`, sampled every 3 s |
| Monitoring (`DEMO_MONITORING=1`) | about 0.4 GB | [monitoring.md](monitoring.md) |
| **Peak in a codespace: build, or stack plus monitoring** | **about 3.6 to 4.5 GB of 8** | |
| Disk: the dev container (3.4 GB), images (about 4 GB: api and worker share theirs), build cache (about 4.2 GB), monitoring images (2.7 GB) | about 14 GB of 32 | `docker builder prune` frees the cache |

The whole stack hasn't run in a real codespace yet: `… check` there is the first time. Two cores make the
first build slower than on a laptop; later runs reuse the cache. Pick 4-core only to build faster.

**2. The one command,** in the codespace's terminal:

```
bash devops/compose/integration-day.sh
```

It's the same as on a laptop ([Integration day](#integration-day-9-december)), with one difference: package
download links point at the codespace's forwarded port 9000 (below), not `127.0.0.1:9000`.
`… status` prints this codespace's URLs.

**3. Open the ports.** VS Code's **Ports** tab (or the URLs `… status` prints): the globe icon opens a port in
the browser, and GitHub asks you to sign in the first time. They are all Private: only you.

| Who | Port | What |
|---|---|---|
| Frontend, everyone | 3000 | the web app. The API is under `/api` on the same origin. The only port that may be made Public (right-click → **Port Visibility**), by hand, for a demo to others; set it back after. |
| Backend, AI | 8000 | the API directly: `/health`, `/docs`. Keep Private. |
| DevOps | 3001 | Grafana, with `DEMO_MONITORING=1 bash devops/compose/integration-day.sh` ([monitoring.md](monitoring.md)). Keep Private. |
| Backend, Frontend | 9000 | package downloads (below). Keep Private, never Public. |
| | 5433, 6379 | postgres, redis: never forwarded. Use `docker compose exec` ([Connect](#connect)). |

**Package downloads (port 9000).** In a codespace, `devops/demo/demo.sh` sets
`S3_PUBLIC_ENDPOINT=https://${CODESPACE_NAME}-9000.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}`, so the API signs
download links for that host. An `S3_PUBLIC_ENDPOINT` already set in your shell wins.
- **Does the signature survive GitHub's forwarder?** SigV4 signs the host. The object store (SeaweedFS) accepts
  the link's host in the `Host` header or in `X-Forwarded-Host`, and refuses the link when neither carries it.
  Tested with a pinned SeaweedFS and a simulated forwarder: both headers download (HTTP 200), and dropping the
  host gets 403. GitHub doesn't document which header carries the host to the codespace, so it hasn't been
  confirmed in a real codespace yet: `… check` there does (below). The compose workflow tests both cases on
  every run (`CHECK_S3_DIRECT`, in the worker job), so a SeaweedFS update can't break them unnoticed.
- **In a browser:** open port 9000 once from the Ports tab, so GitHub signs you in to it (the page itself
  answers `AccessDenied`: that's fine). Then download links open directly. A link expires after 15 minutes.
- **From the codespace's terminal:** a Private port needs the codespace's token:
  `curl -H "X-Github-Token: $GITHUB_TOKEN" -o package.zip "<link>"`. `integration-check.sh` does this itself
  in a codespace, so `… check` is the real test: run it once in your codespace before people join.
- **If a download gets 403 `SignatureDoesNotMatch` in a real codespace:** the forwarder handed the host on in
  some other way. Sign the links for the codespace itself instead:
  `S3_PUBLIC_ENDPOINT=http://127.0.0.1:9000 bash devops/compose/integration-day.sh`. Then download from the
  codespace's terminal, or in VS Code desktop connected to the codespace (it forwards 9000 to your own
  `127.0.0.1:9000`). Not in a browser-only codespace. Then tell DevOps: the lasting fix is a download route
  through the web app's `/api` (an API endpoint that streams the package), which is Backend's code.

**Reset.**
- The data (database, Redis, packages, model cache): `bash devops/compose/integration-day.sh reset` (asks
  first), then the command again.
- After the codespace stopped (30 minutes idle by default) and started again: run the command again. The images
  and volumes are kept. A `worker` that comes back `unhealthy` is the
  [after-sleep case](#troubleshooting): `docker compose restart worker`.
- Everything: delete the codespace (github.com → **Codespaces** → **⋯** → **Delete**) and create a new one.
- Stop a codespace you're done with (**⋯** → **Stop codespace**): it bills core-hours while it runs.

## The demo
`bash devops/demo/demo.sh` runs this stack with every profile for a demo, in GitHub Codespaces or on a laptop.
Integration day uses it. Its own settings: `DEMO_STORAGE=1` (object store and package upload),
`DEMO_LLM_MODE`, `DEMO_BACKEND_REF` / `DEMO_FRONTEND_REF`, `DEMO_MONITORING=1`; `demo.sh verify [--kill]` runs the
integration check. Guide: [docs/devops/demo-codespaces.md](../docs/devops/demo-codespaces.md).

## Images
The postgres, redis and objectstore images, the web image's Node base and the Python base are pinned by digest
(the multi-arch index, amd64 + arm64), each to a release at least two weeks old. The S3 tools image
(`devops/docker/s3tools.Dockerfile`) uses the same Python base; its boto3 is pinned by hash in
`devops/objectstore/requirements.txt`. To update one:
1. Pick a tag at least 14 days old.
2. Take its digest from Docker Hub (`docker buildx imagetools inspect <image>:<tag>`).
3. Change `compose.yaml`; for pgvector, change `.github/workflows/data.yml` too. For Node, change
   `NODE_IMAGE` in `devops/docker/web.Dockerfile`, in step with `frontend/.nvmrc`. For Python, change
   `PYTHON_IMAGE` in `devops/docker/python.Dockerfile` and in `devops/docker/s3tools.Dockerfile`.
4. Open a PR. The `compose` workflow checks it.

## The compose workflow
`.github/workflows/compose.yml`, on PRs into every department branch and `main` that touch the stack, `ai/`'s
code or lock, or `devops/`. Not a required check. Jobs:

- **stack:** postgres and redis healthy, with pgvector and DE's `data/db/` applied.
- **web:** the image builds, answers with its static assets as non-root, and forwards `/api/*` to the api
  service with no API origin in the browser code.
- **api:** the Python images' pins (base digest, uv sha256s, every `FROM` the base or an earlier stage,
  `worker` the last stage, the build tools hash-pinned); the image builds, migrates, answers on `/health`, sends
  no `server` header, trusts proxy headers only from compose's subnets (OPS-11), runs as non-root.
- **worker** (about 17 minutes):
  1. `integration-day.sh` (the whole stack, then the end-to-end check);
  2. both images are non-root, hold no `.env`, and import `ai/` with `python -I`; the four app services
     rotate their logs;
  3. `check --kill`;
  4. Backend's 8 AI integration tests in the `backend-tests` image, against a `skillforge_test` database: it
     needs exactly "8 passed" (a broken `ai/` would make them skip);
  5. Backend's benchmark worker tests, when `ai/evaluation/harness/` exists (AI-16, on the AI branch today);
  6. integration day again with codespace-style download links (signed for
     `https://ci-codespace-9000.app.github.dev`) and GitHub's forwarder simulated: the link's host in `Host`,
     then in `X-Forwarded-Host` only (both download), then missing (403);
  7. the model cache works offline, and an empty one fails with the model-init message.

`backend/` and `frontend/` come from the checkout when it has them (a PR into Backend or Frontend tests its own
code), else from the pinned commits (`devops/compose/ci-sources.sh`). To test another branch: Actions → compose
→ Run workflow, with `backend-ref`, `frontend-ref`, `ai-ref` or `data-ref` set to it (e.g. `ai-ref: AI` runs the
benchmark worker tests).

## Evidence
Recorded on 7 December 2026, on Docker Desktop (Linux VM). Setup:
- **The stack:** every profile plus the object store, with `PACKAGE_STORAGE_ENABLED=true` and fake LLM mode
  (no key, so no model call was possible).
- **The code:** Backend `6401120` and Frontend `4259274` (the pins).
- **The ports:** shifted to 13000 (web), 18000 (api) and 19000 (S3), so the run didn't touch the default stack.

The output of `integration-check.sh --kill`, shortened:

```
== 0. the stack is up, in fake LLM mode, with package storage on
PASS: api, worker, compile-worker, web and objectstore healthy; LLM mode FAKE; storage on; links signed for http://127.0.0.1:19000
== 1. the browser's path: web (http://127.0.0.1:13000) -> /api rewrite -> api
PASS: project d6c01a04-… created through http://127.0.0.1:13000/api, read back from the API at http://127.0.0.1:18000
== 2. a design run through RQ (queue skills) and the worker
00:22:29 Successfully completed backend.app.services.design_runs.execute_start_job('6a24561c-…') job in 0:00:01.870784s
PASS: design run 6a24561c-… completed by the RQ worker: spec version 27541977-… (v1)
== 3. a compile run through the compile worker
PASS: compile run 1ab5bebd-… completed (job: completed, attempt 1)
== 4. the package is in SeaweedFS; an admin's presigned link downloads it from this machine
stored: skillforge-packages/d6c01a04-…/1ab5bebd-…/1b4f840c…/package.zip (6850 bytes)
link: http://127.0.0.1:19000/skillforge-packages/…/package.zip?<signature> (expires in 900 s)
download: HTTP 200, 6850 bytes
files: .claude/agents/ai-engineer.md, .claude/commands/build-eval-set.md, …, .claude/skills/ai-engineer/SKILL.md, CLAUDE.md
PASS: package downloaded from http://127.0.0.1:19000 with sha256 1b4f840cdf0be6c9...; no token: 401; changed link: 403
== 5. the RQ worker is killed mid-job
design run ed54ad09-…: running, its job waiting on the project row's lock (pipeline done, spec not yet saved)
killed 7 /app/.venv/bin/python /app/.venv/bin/rq worker --with-scheduler --maintenance-interval 60
worker healthy again after 7 s
design run ed54ad09-…: failed after 155 s, error_code worker_failure: Design execution failed unexpectedly.
StartedJobRegistry cleanup: 132931f1-… Moved to FailedJobRegistry, due to AbandonedJobError
PASS: killed mid-job: worker restarted by Docker; run ed54ad09-… failed (worker_failure), nothing half-written, not retried
== 6. the compile worker is killed mid-job (recovery waits for the 300 s limit + 30 s)
compile run eca705c3-…: job ebe218a7-… running, attempt 1, executor waiting on the artifacts lock
killed 7 python -m backend.app.worker
killed 354 /app/.venv/bin/python -m backend.app.compilation_executor ebe218a7-…
compile worker healthy again after 7 s; job: running, attempt 1
00:30:58 [WARNING] skillforge.job_recovery: Recovered stuck job ebe218a7-…, attempt 1
00:31:12 [INFO] skillforge.worker: Executor finished for job ebe218a7-…
PASS: killed mid-job: compile worker restarted; job recovered after its time limit, retried, completed on attempt 2, package stored
integration check: passed (with the crash tests)
```

Repeated on the final images (with log rotation, and `worker`'s writable root for its secret), 22:43-22:52
UTC: every step passed again. The design run failed (`worker_failure`) 156 s after the kill, and the compile
run completed on attempt 2, 340 s after the kill.

How the check catches a job in flight:
- **Step 5** holds the project's row lock, so the design job is stuck after the pipeline but before its spec is
  saved.
- **Step 6** holds a lock on the `artifacts` table, so the compile executor is stuck before writing.
- **The kills:** `SIGKILL` of the worker processes; the lock is released after the kill.

The same day, in the images:
- Backend's 8 AI integration tests passed (`test_ai_pipeline_integration`, `test_pipeline_budget`,
  `test_real_pipeline_integration`, about 4 s).
- With the AI branch's `ai/` (`59ce578`), those 8 and the benchmark worker's 9 tests passed (17 passed).
- `python -I` imports `core` and `evaluation` from the installed `skillforge` distribution, in both images,
  as uid 10001.

## For Backend
Things DevOps can't change in `backend/` (OPS-03 doesn't touch it):
1. **`app/benchmark_worker.py` puts `ai/` on `sys.path` itself.** The images install `ai/` as a package, so drop
   that code; it would point at the wrong folder in an image.
2. **The compile worker has no heartbeat.** Its health check can only see that the process runs. A timestamp
   written each loop (a Redis key or a row) would let the check catch a stuck loop.
3. **Call AI's `install_json_logs`** at worker start-up (`core.ops.logs`), so monitoring's `ai-metrics` reads the
   pipeline's events from Docker's logs (devops/monitoring.md).
4. **No admin bootstrap:** an admin is a user promoted in SQL (the integration check does this). A management
   command (`python -m backend.app.admin create`) would do for staging.
5. **A `backend/.dockerignore`** is not needed for compose (DevOps's allow-list decides), but would keep other
   builds from sending `tests/` and `.env*`.
6. **The API needs AI's code just to construct the pipeline** in `POST /design-runs`. If the route only queued the
   job, the API image wouldn't need `ai/` at all.

## For Frontend
**Before Frontend merges into `main`: hand the DevOps files back.** Commit `4259274` (6 December, the same-origin
`/api` proxy) changed four files DevOps owns. OPS-03 now carries what was right in them:

| File | Frontend's change | In OPS-03 |
|---|---|---|
| `devops/docker/web.Dockerfile` | build args `API_INTERNAL_URL=http://api:8000`, `NEXT_PUBLIC_API_BASE_URL=` (empty), both as `ENV` | the same lines; the header comment reworded |
| `compose.yaml` | web build args `API_INTERNAL_URL: ${API_INTERNAL_URL:-http://api:8000}`, `NEXT_PUBLIC_API_BASE_URL: ${NEXT_PUBLIC_API_BASE_URL:-}` | `API_INTERNAL_URL` the same; `NEXT_PUBLIC_API_BASE_URL` fixed to `""`, not read from `.env` (see [Web app](#web-app): an absolute URL breaks under Frontend's CSP) |
| `.env.example` | `NEXT_PUBLIC_API_BASE_URL=` (empty), `# API_INTERNAL_URL=http://api:8000` | the line removed, with a comment on the rewrite and `API_INTERNAL_URL` |
| `devops/compose.md` | `NEXT_PUBLIC_API_BASE_URL` and `API_INTERNAL_URL` bullets | rewritten in [Web app](#web-app), with the `npm run dev` default; not the "set an absolute URL to bypass the proxy" option (the CSP blocks it) |

The Frontend branch also changes three other files outside `frontend/`:
- **The root `.gitignore`.** It adds the Node outputs (`.next/`, `out/`, `build/`, `coverage/`, ...) for the
  whole repo, and `frontend/.gitignore` has only `.agents/`.
- **A new root `README.md`.** It describes the repository as Frontend's; DevOps owns the root (CODEOWNERS
  `*`).
- **A stray file, `ks` followed by an invisible character (U+F022).** It was committed in `e237e04`
  (5 November) and is 1,005 lines of `git log --stat` terminal output.

OPS-03 changes the same lines (the web build args, the Dockerfile's build stage, the `.env.example` web block,
the guide's Web app section), and DevOps has changed `.gitignore` too. Once DevOps is on `main`, these files
conflict unless Frontend's side goes back to the merge base.

**What Frontend runs, on its branch, before the PR into `main`** (a normal commit; no history rewrite):

```
git fetch origin
base="$(git merge-base HEAD origin/main)"
# 1. The Node ignores Frontend needs, in Frontend's own folder (paths relative to frontend/):
printf '%s\n' 'node_modules/' '.next/' 'out/' 'build/' 'coverage/' '.vercel/' '*.tsbuildinfo' \
  'npm-debug.log*' 'yarn-debug.log*' 'pnpm-debug.log*' >> frontend/.gitignore
git add frontend/.gitignore
# 2. The DevOps-owned files back to the merge base, so Frontend's side of the merge doesn't touch them:
git checkout "${base}" -- compose.yaml devops/compose.md devops/docker/web.Dockerfile .env.example .gitignore
# 3. The two files that don't belong at the root:
git rm README.md "$(printf 'ks\357\200\242')"
git status   # nothing else outside frontend/ changes
git diff --stat "${base}" -- . ':!frontend'   # must print nothing
git commit -m "chore(frontend): hand DevOps-owned files back (now in OPS-03)"
```

Then the same-origin proxy reaches `main` through DevOps (OPS-03), and Frontend's merge has no conflict in
these files. Until OPS-03 is on `main`, a web image built from `main` has no `API_INTERNAL_URL` build arg, so
`/api` would go to Frontend's localhost default: merge OPS-03 (DevOps into `main`) first, then Frontend.

**Also:**
1. **`apps/web/test/` imports `vitest` and `@testing-library/react`**, which `package.json` doesn't list, so
   `next build` fails type-checking them. Add them as devDependencies (or exclude `test/` in `tsconfig.json`).
   Until then the web image's build doesn't send tests at all.

## For AI
1. **`evaluation.harness` (AI-16) is on the AI branch only.** Until AI is merged into `main`, benchmark jobs fail
   with `No module named 'evaluation.harness'` in an image built from `main`'s `ai/`. With the AI branch's `ai/`,
   the benchmark worker's 9 tests pass in the image (`ai-ref: AI`).

## For Data Engineering
This stack is the one local database for every department. Your `DATABASE_URL` (`data/.env.example`) points
at it.
- **First start:**
  - Your `data/db/` SQL is applied in place: `init/*.sql`, `schema-draft.sql`, `knowledge_views.sql`,
    `roles-local.sql`.
  - You don't apply anything by hand.
- **After changing that SQL:** reset the data (`docker compose down -v`, then `up -d`), because the init runs
  only on an empty volume.
- **Test a SQL change before it merges:** run the `compose` workflow with `data-ref` set to your branch.
- **Tell DevOps when the names or the order of the `data/db/` files change:** the init script lists them.
- **The worker reads `knowledge.knowledge_chunks` as `skillforge_ai_reader`** with the password in
  `roles-local.sql`: tell DevOps if either changes (`AI_READER_PASSWORD`).
- **Once you have migrations:** give us one entry point (e.g. `data/db/local-init.sql`), and the script will
  run that instead of the list.
