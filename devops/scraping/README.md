# Scraping network (OPS-09)

Data Engineering's crawler (`data/skillforge_data`: the fetcher, robots.txt, the re-fetch job, the daily jobs) in
its own containers, on its own networks, with its own credentials. An overlay on `compose.yaml`, which it does not
change: `compose.scraping.yaml` at the repo root.

**Done when "Crawlers isolated from API servers":** on 2026-12-08 every isolation check passed on a stack started
from nothing, with the real API running next to it ([evidence](#evidence)). From the crawler, the API, Redis, the
workers' network, the object store's admin ports and the model API hosts can't be reached. Private, loopback and
link-local addresses and the host are refused. A public URL (through DE's own fetcher), Postgres (as its own role)
and the object store (with its own key) work. From the API's network, and from inside the API container, the
crawler's names don't resolve and its addresses don't answer. `.github/workflows/scraping.yml` runs the same checks
on every PR into DevOps that touches these files.

| File | What it is |
|---|---|
| `../../compose.scraping.yaml` | The overlay: the services and networks below |
| `scraping.sh` | The entry point: `secrets`, `up`, `check`, `down` |
| `crawler.Dockerfile` (+ `.dockerignore`) | Targets `crawler` (DE's package + httpx, psycopg, boto3) and `proxy` (the egress proxy and the S3 relay) |
| `requirements.in`, `requirements.txt` | The crawler image's packages, hash-pinned, released before 2026-11-24 |
| `proxy/egress_proxy.py`, `proxy/denylist.txt` | The crawler's only way to the internet: refuses non-public addresses (SSRF) and the model API hosts |
| `proxy/relay.py` | The crawler's only way to the object store: one port (S3) |
| `crawler/entrypoint.sh` | Builds `DATABASE_URL` and the S3 key variables from the crawler's secret files |
| `crawler/schedule.py` | DE-14's daily retention job, on a schedule |
| `init/db-init.sh`, `init/s3-init.sh` | One-shot setup of the crawler's database role and S3 identity |
| `checks/isolation_check.py` | Checks run inside the crawler (`--crawler`, `--ready`) and on the API's network (`--peer`) |
| `checks/inspect_check.py` | Checks run from the host (`docker inspect`, secrets in no config or log) |
| `evidence/2026-12-08-local/` | The outputs of the run below |
| `.github/workflows/scraping.yml` | CI: build, start, isolation checks, on PRs into DevOps |

## The layout

| Service | Networks | What it is |
|---|---|---|
| `crawler` | scraping, scraping-data | DE's package. Run on demand (`docker compose ... run --rm crawler <command>`). Its default command is the readiness check (database, object store, proxy), which `up` runs once |
| `crawler-schedule` | scraping, scraping-data | The same setup, running `python -m skillforge_data.daily --retention` once a day ([schedule](#the-daily-retention-job-de-14)) |
| `scraping-proxy` | scraping, **scraping-egress** | The only scraping service with a route to the internet |
| `scraping-s3-relay` | scraping-data, default | Forwards port 8333 (S3) to `objectstore`, and nothing else |
| `postgres` (compose.yaml's) | default, **+ scraping-data** | Joins the crawler's data network; nothing else about it changes |
| `scraping-db-init`, `scraping-s3-init` | default | One-shot, on every `up`: the crawler's role and S3 user, from the secret files |

| Network | Kind | Members |
|---|---|---|
| `scraping` | `internal`, no host address | crawler, crawler-schedule, scraping-proxy |
| `scraping-data` | `internal`, no host address | crawler, crawler-schedule, postgres, scraping-s3-relay |
| `scraping-egress` | bridge | scraping-proxy only |
| `default` (compose.yaml's) | bridge | api, worker, compile-worker, web, redis, postgres, objectstore, the relay and the two init jobs. **Never the crawler** |

The API, the workers, the web app and Redis are on `default` only, so they share no network with the crawler.
Postgres is the one service on both sides, and the relay is the one way to the object store.

## What it isolates

Each row is checked on every `scraping.sh check`: "in" means by `isolation_check.py` inside a crawler container,
"peer" from `default` (the API's network), "out" by `inspect_check.py` from the host.

| What | How | Checked |
|---|---|---|
| The API, workers, web, Redis | No shared network. Their names don't resolve from the crawler, and their addresses have no route | in: 11 compose names don't resolve. TCP to every running container on `default` by its address fails with "unreachable", including the real API (`:8000`), Redis, Postgres's `default` address and the object store's S3 and filer ports. A refusal (RST) would count as a failure, because it means the packet arrived. peer: `crawler`, `crawler-schedule`, `scraping-proxy` don't resolve, and their addresses time out. Redis and Postgres answer the same probe, which shows it can connect at all. Run once from a probe container on `default` and once **inside the api container**. out: app services are on no scraping network |
| The internet, directly | `internal` networks: no default route, no outside DNS | in: no default route; TCP to 1.1.1.1:443 and 8.8.8.8:53 is unreachable; `example.com` doesn't resolve; UDP DNS to 8.8.8.8 gets ENETUNREACH |
| SSRF: private, link-local and loopback addresses | Everything goes through `scraping-proxy`. It allows `CONNECT` and plain `GET`/`HEAD` on ports 80 and 443. It resolves the name, refuses it unless **every** address is public, then connects to an address it checked, so a second DNS answer can't change the target. Refused: 10/8, 172.16/12, 192.168/16, 100.64/10, 127/8, 169.254/16, 0/8, multicast, reserved, fc00::/7, fe80::/10, ::1, also as IPv4-mapped, NAT64, 6to4 or Teredo IPv6. Also refused: single-label names (compose service names) and anything in `SCRAPING_PROXY_DENY_CIDRS`. Each redirect hop is a new request, checked again | in: 47 requests get the proxy's own 403 (`X-SkillForge-Proxy: denied`). They cover 169.254.169.254 (HTTP and CONNECT), 169.254.170.2, fd00:ec2::254, metadata as NAT64 and as IPv4-mapped, each private range, 100.64.0.1, 127.0.0.1, 0.0.0.0, ::1, `localhost`, `2130706433`, `0x7f000001`, the names `postgres`/`api`/`redis`/`objectstore`, every `default`-network container by address, ports 22 and 8333, POST, credentials in the URL, and `host.docker.internal`/`gateway.docker.internal` (which resolve on Docker Desktop) |
| The host | The two internal networks are made with `com.docker.network.bridge.inhibit_ipv4`, so the host has no address on them. The proxy refuses the host's private addresses (above); its public ones go in `SCRAPING_PROXY_DENY_CIDRS` | in: on `default` and `scraping-egress`, 10 ports on the gateway address are unreachable. On the two internal networks, 10 ports on a free address of the subnet are unreachable. Through the proxy, the host's address on all four networks gets 403. out: both internal networks have `inhibit_ipv4=true` and no gateway. **Found by these checks:** without `inhibit_ipv4`, an internal network still has a gateway address on the host, and the host answered there on every port tried (RST). Anything the host serves on 0.0.0.0, such as sshd, a local database or a Docker API on 2375, would have been reachable |
| The model API hosts | `proxy/denylist.txt`: `openrouter.ai`, `anthropic.com`, `openai.com` and every name under them, refused before any DNS lookup. The crawler holds no key for them anyway | in: CONNECT to `openrouter.ai`, `api.anthropic.com`, `api.openai.com`, `eu.openrouter.ai` gets 403 |
| The object store's admin side | SeaweedFS's master (9333) and filer (8888, 18888, 19333) accept anyone who can reach them: they can read and write every bucket and change the S3 users. The crawler is on no network with `objectstore`. It reaches `scraping-s3-relay`, which forwards 8333 only | in: 9333, 8888, 18888, 19333 on the relay are closed; the object store's own address is unreachable |
| Database rights | Its own role, `skillforge_crawler` (`init/db-init.sh`): `SELECT, INSERT, UPDATE, DELETE` on every **table** in schema `knowledge`, `SELECT` on its **views**, `CONNECT`, `USAGE` on `knowledge`. Nothing else: not a superuser, no CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS, no CREATE anywhere, no TRUNCATE, no role membership (any is revoked), at most 10 connections | in: writes `knowledge.crawl_runs` through DE's own `start_crawl_run` and `finish_crawl_run`, then deletes the row (rolled back). It has no table or view outside `knowledge`. 13 statements are refused: CREATE TABLE in `knowledge`/`public`, CREATE SCHEMA, TRUNCATE, DROP, INSERT through `knowledge_chunks`, reading `pg_authid`, SET ROLE to the owner and to `skillforge_ai_reader`, CREATE ROLE, ALTER ROLE SUPERUSER, COPY TO PROGRAM, `pg_read_file` |
| Object store rights | Its own S3 user, `skillforge-crawler`, with policy `skillforge-crawler` (`init/s3-init.sh`): list `skillforge-raw` and `skillforge-clean`, get/put/delete their objects. Those are the only buckets DE's code uses (`storage/base.py`). The admin key in `.env` is not changed | in: put, get, list and delete in both buckets through DE's `S3Storage`. Refused (AccessDenied): put, get and list in `skillforge-packages`, create a bucket, delete a bucket, change the raw lifecycle, set a bucket policy |
| Credentials | Compose **file** secrets in `devops/scraping/.secrets/` (folder 0700, gitignored): `scraping_db_password`, `scraping_s3_access_key`, `scraping_s3_secret_key`. `entrypoint.sh` turns them into `DATABASE_URL`, `S3_ACCESS_KEY` and `S3_SECRET_KEY` for its process only. Never `environment:`, which `docker inspect` shows. Not env-sourced secrets, because compose copies those into the file system, which a read-only root refuses | in: `/run/secrets` holds exactly those 3 files. No `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, `OPENROUTER_API_KEY`, `REDIS_URL` or admin S3 key is in the environment. out: none of the 3 values is in any container's `docker inspect` or any container's log (the whole project, 13 containers) |
| The container | Non-root (uid 10001), read-only root file system (only `/tmp`, a tmpfs, is writable), `cap_drop: ALL`, `no-new-privileges`, not privileged, no published port, no host folder, no Docker socket. 1 GiB memory (no swap), 1 CPU, 128 processes. The proxy: 128 MiB, 0.5 CPU; the relay: 64 MiB, 0.25 CPU | in: uid, `CapEff`/`CapBnd` 0, `NoNewPrivs` 1, writes refused in 8 folders, cgroup `memory.max`/`pids.max`/`cpu.max`. out: the same from the config, and the only mounts are the 3 secret files |

**What it does not isolate:**
- **The open web is reachable by design**, on ports 80 and 443, through the proxy. A crawled page can make the
  crawler fetch any public URL.
- **The host's public address.** On a server with a public IP, add it to `SCRAPING_PROXY_DENY_CIDRS` (for example
  `203.0.113.7/32`). The proxy can't find it by itself.
- **Model hosts by IP address.** The denylist matches names. An IP literal of a model host is a public address, so
  it is allowed. The crawler has no key for those hosts.
- **The kernel** is shared with the host: plain Docker, not gVisor or a VM.
- **Postgres** is reachable on 5432 (it has to be), with a password: the role's rights are the limit. The crawler
  can write every table in `knowledge`, embeddings and `active_config` included, because DE's jobs write them. A
  finer split needs DE ([below](#what-data-engineering-needs-to-change)).
- **Bucket names.** The crawler's key can list bucket names (SeaweedFS allows `ListBuckets` to any user), but not
  the contents of `skillforge-packages`.
- **NAT64 and Teredo** IPv6 addresses are always refused, even when they embed a public IPv4 address (Python does
  not count those ranges as global). That matters only on an IPv6-only host with NAT64; these networks are IPv4.

## The daily retention job (DE-14)

`crawler-schedule` runs `python -m skillforge_data.daily --retention` every day at `SCRAPING_DAILY_AT` (UTC,
default `03:30`), as `skillforge_crawler`, through the proxy and the relay like the crawler.

| Setting (`.env` or the shell) | Default | Meaning |
|---|---|---|
| `SCRAPING_RETENTION_APPLY` | `false` | **Exactly `true`**: pass `--apply` (DE's job really deletes). `false` or unset: a dry run, which DE's command rolls back. Any other value (`yes`, `1`, `True`) is refused: the scheduler exits before running anything, so a typo can't switch deletion on, or quietly leave it off |
| `SCRAPING_DAILY_AT` | `03:30` | `HH:MM`, UTC |
| `SCRAPING_JOB_TIMEOUT` | `3600` | Seconds before a run is stopped (SIGTERM, then SIGKILL 30 s later); recorded as exit 124 |

- **Logs:** one JSON line per event (`"event": "scraping.schedule"`: `waiting` with the next run, `run` with the
  mode and command, `done` with the exit code). DE's own `daily.step` lines pass through unchanged.
- **Health:** `unhealthy` if the scheduler stops (no heartbeat for 120 s) or **the last run failed**. It stays that
  way until the next successful run, so a failed night shows in `docker compose ps` and in monitoring.
- **Credentials:** each run goes through `entrypoint.sh`, which reads the secret files again. After
  `scraping.sh secrets --rotate` and `scraping.sh up`, the next run uses the new values without a restart.
- **Run it now:** `docker compose -f compose.yaml -f compose.scraping.yaml run --rm crawler-schedule python
  /opt/scraping/schedule.py --once`.
- Only `--retention` is scheduled, as DE asked. `--checks` and `--storage` are not ([below](#what-data-engineering-needs-to-change)).

## How to run

Needs bash, Docker with compose v2 and `python3` (or `python`) on the host. On Windows, use Git Bash. From the repo
root, with `.env` in place (`cp .env.example .env`):

```bash
bash devops/scraping/scraping.sh secrets   # once: the crawler's 3 secret files (kept; --rotate makes new ones)
bash devops/scraping/scraping.sh up        # build; start postgres, objectstore, the scraping services; readiness check
bash devops/scraping/scraping.sh check     # the isolation checks -> devops/scraping/out/check/ (gitignored)
bash devops/scraping/scraping.sh down      # remove the scraping services (postgres, objectstore and networks stay)

# A DE command in the crawler's container:
docker compose -f compose.yaml -f compose.scraping.yaml run --rm crawler python -m skillforge_data.takedown --help
```

`up` is the same as `docker compose -f compose.yaml -f compose.scraping.yaml --profile objectstore --profile
scraping up -d --build`, then it waits for the init jobs, the readiness check and the scheduler's health. The
`scraping` profile also turns on `objectstore` and `objectstore-init`, which the crawler needs. With the API up
(`--profile api`), `check` also runs the API-side probe inside the api container.

**After changing the networks** (for example when this branch first meets a stack started without it), compose may
ask for the networks to be recreated: `docker compose -f compose.yaml -f compose.scraping.yaml down`, then `up`
again (no `-v`: the data stays).

**Rotation:** `scraping.sh secrets --rotate`, then `scraping.sh up`. The init jobs set the new password and
re-create the S3 user with the new key; the old ones stop working at once.

**CI:** `.github/workflows/scraping.yml` runs `secrets`, `up` and `check` on PRs into DevOps that touch these files,
`compose.yaml`, DE's package or `data/db/`. It uses throwaway credentials and needs no repository secret. Not a
required check. The results go to the run's summary page. CI doesn't build the API (it would need `backend/`), so
a stand-in web server on `default` (`scraping-api-standin`, port 8000) takes the API's place there. Locally, the
real API was used as well (below).

## Evidence

`evidence/2026-12-08-local/`: Docker 29.9.3 (Docker Desktop, WSL2 kernel 6.18), compose v5.7.0, project
`skillforge-ops09`. The stack was started from nothing (`down -v`, new secrets), with the API running from the local
`skillforge-api:local` image, healthy.

| Part | Result | File |
|---|---|---|
| Inside the crawler | **150/150 passed**: container 5, no path 68, needed 3, proxy refuses 47, works 6, db refuses 14, s3 refuses 7 | `crawler.jsonl` |
| From `default` (probe container) | **9/9 passed** | `peer.jsonl` |
| From inside the **api** container | **9/9 passed** | `peer-api.jsonl` |
| From the host | **33/33 passed**: inspect 26, secrets 7 | `inspect.jsonl` |
| DE-14 retention, once, dry run | exit 0; `daily.step` `retention`, `mode: dry-run`, `ok: true` | `schedule-once.log` |
| `SCRAPING_RETENTION_APPLY=yes` | refused, nothing run | `schedule-bad-flag.log` |
| `SCRAPING_RETENTION_APPLY=true` | `--apply` passed; `mode: apply`, `ok: true` (an empty database: nothing to delete) | `schedule-apply-flag.log` |
| The timed run, after a live rotation | scheduled for 17:18 UTC, then all 3 secrets were rotated and `up` re-run (`crawler-schedule` was not recreated). At 17:18:00 it ran with the new credentials: exit 0, next run the following day, healthy | `schedule-timed.log` |
| The proxy's decisions | One JSON line each, host and port only (no paths). Covers every check run since the proxy last started (three) | `proxy.log` |

The addresses the checks probed are in `targets-crawler.json` and `targets-peer.json`. None of the secret values
appears in any evidence file: each was searched for before the files were saved.

A Linux runner differs from Docker Desktop in one way: the host is the runner itself, not a VM. The "host" checks
are the same; CI is where they run on Linux.

## What Data Engineering needs to change

Nothing in `data/` was changed. For the crawler to run in production here, DE needs to:

1. **Add a crawl command.** Only `daily` and `takedown` have a `main` today. The crawl itself (`crawler/run.py`) and
   the re-fetch job (`refetch.py`) are library functions. Once there is, say, `python -m skillforge_data.crawl ...`,
   it runs as `docker compose ... run --rm crawler python -m skillforge_data.crawl ...`, and DevOps can schedule it
   next to retention.
2. **Playwright (the TODO in `crawler/fetcher.py`).** The crawler image doesn't install Playwright or a browser:
   nothing imports them today. Before the Playwright fetcher lands, tell DevOps, because it needs the package, a
   pinned browser, and **the proxy passed to the browser** (`proxy={"server": "http://scraping-proxy:3128"}` at
   launch). Chromium does not read `HTTPS_PROXY`. Without it, the browser has no way out at all (it fails closed).
3. **A new third-party import** fails the image build: the build imports every `skillforge_data` module. Add the
   package to `devops/scraping/requirements.in` (DevOps regenerates the hashes), or ask DevOps to.
4. **Proxy refusals as a fetch cause** (optional). Today, an HTTPS URL the proxy refuses raises
   `httpx.ProxyError` (cause `network`). A refused plain-HTTP URL comes back as an HTTP 403 with the header
   `X-SkillForge-Proxy: denied` (cause `http_status`, 403). A cause such as `egress_denied` would separate "the
   network policy refused it" from "the site refused us". URLs on ports other than 80 and 443 are refused too.
5. **The role in staging and production.** `init/db-init.sh` creates `skillforge_crawler` locally, as
   `data/db/roles-local.sql` does for `skillforge_ai_reader`. Staging and production need the same role from a
   migration or ops script, with the password from the secret store. If DE would rather own these grants, a
   `data/db/roles-crawler.sql` could replace the SQL in `db-init.sh`.
6. **Narrower rights** (optional). The role can write every `knowledge` table because the crawler, the pipeline
   and the daily jobs all run as it. If some steps (embedding, `active_config`) should run as another identity,
   tell DevOps which tables each step writes. A new table in `knowledge` is granted at the next `up`. A table in
   another schema needs a change here.
7. **Other daily steps.** Only `--retention` is scheduled. If `--checks` (the data-quality checks) or `--storage`
   should run on a schedule too, say when.
