# Data Engineering monitoring runbook (DE-11)

What each check of `skillforge_data/monitoring/` means and what to do. Written on 29 November 2026 from the code.
**None of the commands or queries here was run** (no database was started). Only the shape of the log lines was printed
from the real `LogNotifier`.

## What is wired today (read this first)

- **Nobody is alerted today.** A command calls `run_checks()` (see "Run the jobs"), but **nothing schedules it**, and the
  only notifier that leaves the process is `LogNotifier`, which writes a log line. DE's checks are not in Prometheus or
  Alertmanager. The `page` and `ticket` below are what they **should** become when wired.
- The thresholds in `MonitoringConfig` are **assumptions**, not measured on real crawls.
- If the database cannot be reached, `monitoring` itself reports nothing; the command logs the failed step and exits with 1.

## Run the jobs

One command, from `data/`. It runs once and ends.

```
python -m skillforge_data.daily [--storage] [--retention] [--checks] [--apply]
```

| Option | What runs | With `--apply` |
|---|---|---|
| `--storage` | `run_daily_storage_job`: raw pages older than 30 days, repair, orphan sweep | deletes |
| `--retention` | `run_daily_jobs`: **everything of `--storage`**, and also superseded documents (90 days) and crawl runs (12 months) | deletes |
| `--checks` | `run_checks` with `LogNotifier` | only reads, with or without it |

With none of the three, all three run.

**Environment:** `DATABASE_URL` (required, there is no default), and for `--storage` and `--retention` also `S3_ENDPOINT`,
`S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_REGION` (optional).

**Without `--apply` nothing is deleted (dry run).** The real functions run in a database transaction that is rolled back, and
the object store is only read. The rows they would change are **locked until the run ends**, and the database user needs the
same rights as for an apply. The log lines of the jobs themselves (`storage job: ...`, `... cleared the key`) look the same as
in a real run. So the **first line** of a dry run that has a deleting step starts with `DRY RUN:` and says that the changes are
rolled back, and the `daily.step` lines carry `mode`.

**Output:** one line per step on stderr, logger `skillforge.data.daily`, event `daily.step`, with the counts, `mode`, `ok`,
`started_at` and `seconds`. **Exit code** 0 when every step ran without an error, 1 otherwise. **An alert alone does not give 1**
(a check that crashes, or an alert that cannot be sent, does): whoever schedules `--checks` has to read the log for alerts.

**Before the first `--apply` on a store:** run the dry run and read `rows_cleared`. The repair step clears the key of every row
whose object is not found, so a store address or bucket that is wrong but answers would clear them all (read from
`storage/jobs.py`, not tried).

**When (scheduling is DevOps's: a cron job or a compose service; DE schedules nothing and none exists today):**

| How often | Command |
|---|---|
| once a day | `python -m skillforge_data.daily --retention --apply` (it includes the work of `--storage`) |
| every 15 minutes | `python -m skillforge_data.daily --checks` |

`LogNotifier` does not drop repeats: a problem that lasts is logged again at every run. Two runs at the same time were not
tried; the schedule should not start one while another still runs.

Tried on a temporary database with an in-memory object store (`tests/test_daily_entrypoint.py`). **Not tried:** a real S3 or
SeaweedFS store, the database roles of production, a large database.

## Run a crawl (`python -m skillforge_data.crawler`, 12 December 2026)

One crawl, once. From `data/`, or in the scraping stack (OPS-09, `compose.scraping.yaml`, on the `DevOps` branch):

```
python -m skillforge_data.crawler --urls urls.txt --domain legal/contracts --pipeline-version <version> [--skill-domain legal/contracts]
docker compose -f compose.yaml -f compose.scraping.yaml run --rm crawler python -m skillforge_data.crawler --urls /data/urls.txt --domain legal/contracts --pipeline-version <version>
```

- `--urls`: one URL per line, `URL<TAB>label` for a licence label of AI's `crawl_list()`; blank lines and `#` lines are skipped. `--domain` (repeat for more)
  and `--pipeline-version` are required: they are what `Crawler.run()` takes. Nothing else is configurable: the fetch settings are `FetchConfig()`'s.
- **Environment:** `DATABASE_URL` (the `crawler` service builds it from its secret), **`SKILLFORGE_DENY_LIST`** (the file of removed URLs: **without a readable
  one the crawl stops**, see `remove-url.md`; `compose.scraping.yaml` sets it to `/var/lib/skillforge/deny/deny-list.txt` and mounts that volume read-only), and
  `HTTP_PROXY`/`HTTPS_PROXY`, which httpx reads (the compose file sets them). The container's root is read-only and `compose.scraping.yaml` mounts **no folder for the URL
  file** (`--urls`): give it by a `docker compose run -v` mount, or on the standard input (`--urls /dev/stdin` with `run -T`; not tried). **Open (DevOps):** a mount for it.
- **What it does:** fetches every URL (robots.txt, rate limit, the removed URLs, the proxy) and writes the run to `crawl_runs` and the sources to `sources`.
  **It hands no page to the pipeline**: nothing is extracted, embedded or stored beyond that, because it has no `on_page` (and the image has no AI code to run one).
- **Output:** one JSON line per step (`event: crawl.step`): `read_urls`, `normalise`, `connect` (when `DATABASE_URL` is used), `crawl`. **Exit code 0** when the
  run ended `succeeded` or `partial`; **1** when a step failed or every page failed.
- **In the scraping image** `core.knowledge` has `normalise_url` and nothing else (OPS-09, #131: `devops/scraping/crawler/ai/knowledge__init__.py`). The command, the re-fetch job and `takedown` need only that: `data/tests/test_crawler_image_core.py` runs the three with a `core.knowledge` that has only `normalise_url` and records anything else asked.
- `proxy_denied` (`FetchResult.cause`): the egress proxy refused the request. Not a network error and not a 403 of the site. It is never tried again.
- **Not tried:** a run in the real image, with the real proxy and database (the fetcher was tried against `egress_proxy.py` on localhost).

## Priority and owner

| Severity in the code | Priority | Log level |
|---|---|---|
| `critical` | `page` | `ERROR` |
| `warning` | `ticket` | `WARNING` |

**Owner of every check: Data Engineering.** Hand over to DevOps for the database container, the network, the object
store or the scheduler; to AI when the error comes out of `extract_page()` or the embedding. Who is on call:
`devops/oncall.md` (on the `DevOps` branches, not on `main`).

## How to look

**The log.** Logger `skillforge.data.monitoring` (the other loggers of DE are still `skillforge_data.*`, so a logging setting for `skillforge_data` does not cover this one); the message is one JSON object. Events: `monitoring.alert`,
`monitoring.check` (one per check, with the **function** name, for example `failed_runs`) and `monitoring.run`.
The two last ones are `INFO`: they show only if the process logs `INFO`.

```
ERROR skillforge.data.monitoring {"check": "failed_run", "details": {"error": "<text>", "finished_at": "...", "pages_failed": 3, "run_id": "<id>"}, "event": "monitoring.alert", "key": "failed_run:<id>", "message": "crawl run <id> failed", "raised_at": "...", "severity": "critical"}
INFO skillforge.data.monitoring {"alerts": 1, "check": "failed_runs", "event": "monitoring.check"}
INFO skillforge.data.monitoring {"alerts": 1, "checks": 7, "critical": 1, "event": "monitoring.run", "notify_errors": 0}
```

(The level and logger prefix depend on how the process formats its logs.) The details can hold URLs from the run's
error text: do not paste them outside the team.

Other loggers that explain a failure: `skillforge_data.crawler`, `skillforge_data.pipeline`, `skillforge_data.storage`.

**The database** (from the repository folder, read only):

```
docker compose exec postgres psql -U skillforge -d skillforge
```

```sql
-- the last runs
SELECT id, started_at, finished_at, status, skill_domain, pages_fetched, pages_unchanged, pages_duplicate,
       pages_blocked, pages_failed, left(error, 300) AS error
FROM knowledge.crawl_runs ORDER BY started_at DESC LIMIT 10;
```

**Run the checks by hand** without sending anything (from `data/`, with `DATABASE_URL` set):

```python
import os, psycopg
from skillforge_data.monitoring import ListNotifier, run_checks

url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
with psycopg.connect(url) as conn:
    for alert in run_checks(conn, ListNotifier()).alerts:
        print(alert.severity, alert.check, alert.message, alert.details)
```

## Checks

### failed_run

- **Means:** a crawl run that finished in the last 24 hours has status `failed`: pages failed and no page was fetched,
  unchanged or blocked. Priority: **page**. One alert per run (`failed_run:<id>`), repeated while it is inside the 24 hours.
- **Check:** the alert's `error` (the first 200 characters) and `pages_failed`; the run's row above (`error` keeps the
  recorded failures). In the log: `skillforge_data.crawler` (`crawl of <url> failed`, `robots.txt of ... not reachable`),
  `skillforge_data.pipeline` (`processing failed for <url>`).
- **Do:** one host in every error: that site or its `robots.txt`. Every host: the network or DNS. A pipeline error:
  read the traceback; the database, the object store or `extract_page()`. Fix, then crawl the same list again.
- **Escalate:** network, database or object store: DevOps. An exception from AI's code: AI.

### empty_run

- **Means:** a run with status `succeeded` or `partial` finished in the last 24 hours with all five page counters at 0.
  In the code this is what a run given **no URLs** looks like. Priority: **page**.
- **Check:** the run's `skill_domain`, `config` and `started_at`; where its URL list came from (AI's `crawl_list()` or
  the caller).
- **Do:** find why the list was empty (wrong domain name, an empty or unreadable list, a filter), fix it, run again.
- **Escalate:** the list comes from AI: AI.

### stuck_run

- **Means:** a run is still `running` more than 6 hours after it started. The process probably died. Priority: **page**.
  It has no time window: **it repeats until the row is closed**, and no code closes it.
- **Check:** is the process alive? Do the counters of the row still change? The last log lines of that process.
- **Do:** a live, slow process (many pages on one host, a large `Crawl-delay`, which has no upper limit): wait, or stop
  it. A dead process: find why it died, then close the row by hand (**DE's proposal, not tried**, only after you are
  sure nothing is running):
  `UPDATE knowledge.crawl_runs SET status = 'failed', finished_at = now() WHERE id = '<run id>' AND status = 'running';`
  `failed_run` then reports it once more for 24 hours.
- **Escalate:** the process was killed or the machine restarted: DevOps.

### no_recent_success

- **Means:** no run with status `succeeded` **and at least one page** finished in the last 3 days. It also fires when
  there has never been one, for example on a new database. A `partial` run does not count. Priority: **page**.
- **Check:** `details.last_success`; the last runs: are there any at all? `partial` every time? empty?
- **Do:** no runs: the crawler is not being started (there is no scheduler in the code). Runs but `partial` or
  `failed`: follow `failed_run`; one URL that always fails keeps every run `partial`.
- **Escalate:** scheduling: DevOps.

### volume_drop

- **Means:** the latest finished run saw less than half of the median of up to 5 runs before it. Needs at least 3
  earlier runs and a usual volume of 10 pages or more. Priority: **ticket**.
- **Check:** `details.pages`, `usual`, `ratio`. **Compare like with like:** the check does not look at `skill_domain` or
  at the URL list, so a small run after large ones fires it. Then `pages_failed` and `pages_blocked`.
- **Do:** a shorter list on purpose: nothing to fix. Many blocked: a `robots.txt` change or an unreachable one
  (`blocked:` lines in `skillforge_data.crawler`). Many failed: as `failed_run`.
- **Escalate:** the list is AI's: AI.

### unprocessed_documents

- **Means:** current, accepted, non-duplicate documents (not `skill_md` examples) fetched more than 24 hours ago whose
  status is not `embedded`. Priority: **ticket**.
- **Check:** which and where they stopped:

  ```sql
  SELECT d.status, s.host, count(*), min(d.fetched_at) AS oldest
  FROM knowledge.documents d JOIN knowledge.sources s ON s.id = d.source_id
  WHERE d.is_current AND d.quality_ok AND d.duplicate_of IS NULL AND d.status <> 'embedded'
    AND s.source_type <> 'skill_md' AND d.fetched_at < now() - interval '24 hours'
  GROUP BY d.status, s.host ORDER BY count(*) DESC;
  ```

  Then the run's `error` and the `processing failed for <url>` lines.
- **Do:** fix the cause and process the page again (a new crawl of its URL).
- **Escalate:** embedding or extraction errors: AI. Disk or memory: DevOps.

### no_new_data

- **Means:** the freshness check: the newest `documents.fetched_at` is more than 7 days old. Silent on an empty
  database. Priority: **ticket**.
- **Check:** `details.newest`; the last runs. **A possible false alarm:** an HTTP 304 does not pass through the pipeline,
  so it does not move `fetched_at`. A long-lived crawler that only gets 304 for 7 days raises this
  (read from `crawler/run.py`, not observed).
- **Do:** no runs: start the crawler. Runs with only `pages_unchanged`: check whether they are 304s.
- **Escalate:** scheduling: DevOps.

The freshness windows per source type (`freshness.py`, used by `cache.py`) are not monitoring checks and raise nothing.

### monitoring_error

- **Means:** one of the checks crashed. The others still ran. **The monitor is partly blind.** Priority: **page**.
  Key: `monitoring_error:<function name>`.
- **Check:** `details.check` and `details.error`. All checks at once: the database or the connection. One check: its
  query against the schema (a column renamed or a migration not applied).
- **Do:** restore the connection, or fix the check, then run the checks by hand.
- **Escalate:** the database: DevOps. A schema change in `knowledge`: it is DE's own.

A notifier that fails is **not** a `monitoring_error`: it is only counted in `notify_errors` of `monitoring.run` and
listed in the returned report.

## Question for DevOps

AI's alerts link their runbook as a repository path with the alert name in lower case, for example
`ai/docs/ai/runbook.md#aibudgetexceeded`. When DE's checks get alert rules:

1. **What are the `alertname`s?** In the style of `AIBudgetExceeded` (for example `DEFailedRun`), or the check names
   used here (`failed_run`)?
2. **What is the anchor then?** The headings above give `data/docs/runbook.md#failed_run`. If the names become
   `DEFailedRun`, the headings must be renamed so that the anchor is `#defailedrun`.
3. How should DE's checks reach Alertmanager (metrics, a webhook, a scheduled job), and where do the rules live?
   `check_runbooks.py` reads only `ai/ops/alerts.yaml` and `devops/monitoring/rules/`, so it would not check this file
   until DE has rules there.

## Demo data for knowledge_chunks (integration only, **not for production**)

Twenty short chunks about non-disclosure agreements, domain `legal/contracts`, on the made-up host `demo.skillforge.invalid`. The text was
written for this demo; it is not legal advice. Licence recorded: `CC0-1.0`.

Integration day (9 December): the seed is loaded by hand by Mohanad after the stack is up (python -m skillforge_data.seed_demo --apply). Zaid will add it as an optional step (--seed-demo) to devops/compose/integration-day.sh after it is tried. Demo only: never in production; docker compose down -v removes it.

From `data/` (`pip install -e .` once), with `DATABASE_URL` set to the database to fill:

```
python -m skillforge_data.seed_demo                     # dry run: writes nothing
python -m skillforge_data.seed_demo --apply             # load; running it again changes nothing
python -m skillforge_data.seed_demo --remove            # dry run of the removal
python -m skillforge_data.seed_demo --remove --apply    # remove the demo rows, and only them
```

Exit code: 0 done, 1 no connection or no `DATABASE_URL`, 2 refused (nothing written).

- **No model and no internet are needed to load it:** the chunks and vectors are in `seed/legal_contracts_demo.json`. Searching with a new
  question still needs AI's embedding model, to embed the question.
- **An old Postgres volume must be recreated first.** The schema, the views and the role `skillforge_ai_reader` are installed only on an empty
  volume. From the repository root: `docker compose down -v`, then `docker compose up -d`. **This wipes all local data**, not only Data Engineering's.
- **The fixture belongs to one embedding version** (and one chunk config). The loader refuses when the pinned version is another, or when the
  database's `active_config` shows another version or config: those rows would be stored and never seen. After AI changes the model or the
  extraction, build it again: `python seed/build_fixture.py` (needs AI's package and the model, `ai-install.md`).
- **Do not mix it with crawled pages.** On an empty database the demo's config becomes the active one, so pages crawled afterwards are stored but
  **not shown**. A re-crawl or the re-fetch job would also try to fetch the demo URLs, which do not exist. Remove the demo first.
- **How AI's retriever reads it** (tried locally once, as `skillforge_ai_reader`): `SKILLFORGE_VECTOR_STORE=pgvector`,
  `SKILLFORGE_PGVECTOR_DSN=<the reader's connection string>`, `SKILLFORGE_PGVECTOR_TABLE=knowledge.knowledge_chunks`.
- **Not tried:** a Codespace, and a database that other services are using at the same time.

## Starter knowledge base (real-mode deployments, until a crawl fills it)

AI's 71 reviewed fixture passages (`ai/tests/fixtures/knowledge/passages.yaml`, version 1.1.0): summaries in our own words of
31 real pages, over the 10 seed domains. One page = one source and one document, one passage = one chunk. They are the passages
the Skill Architect can cite on a real-mode deployment before any crawl: an empty knowledge base gives designs with no
references and no sources (knowledge_unavailable).

**Nobody runs it by hand on staging or production:** `devops/deploy/deploy.sh` runs `--apply --if-empty` after each real-mode
deploy, then checks that the worker sees chunks (`worker_check.py --require-knowledge`). By hand, from `data/` (`pip install -e .`
once), with `DATABASE_URL` set to the owner role of the database to fill (the AI reader role is read-only):

```
python -m skillforge_data.seed_knowledge                          # dry run: writes nothing, prints the counts
python -m skillforge_data.seed_knowledge --apply                  # load; running it again changes nothing
python -m skillforge_data.seed_knowledge --apply --if-empty       # load only if knowledge_chunks shows no chunk at all
python -m skillforge_data.seed_knowledge --remove                 # dry run of the removal
python -m skillforge_data.seed_knowledge --remove --apply         # remove these rows, and only them
```

Exit code: 0 done (or dry run, or skipped by `--if-empty`), 1 no connection or no `DATABASE_URL`, 2 refused (nothing written).
The log line is one JSON object of counts (`pages_written`, `pages_unchanged`, `chunks_visible`); it never prints the
connection string.

- **No model and no internet are needed to load it.** The texts and vectors are in `seed/knowledge_passages.json` (about 0.9 MB;
  in the database about 71 rows of chunks and embeddings). Pipeline version `ai-fixture-passages-1`: `--remove` finds its rows by
  it, and keeps a source that another pipeline version also fetched.
- **Build it again when AI's passages or embedding model change** (`tests/test_seed_knowledge.py` fails when
  `passages.yaml` changed: it compares `source_sha256`): `python seed/build_knowledge_fixture.py`, with AI's package and the
  model (`ai-install.md`). It screens every page with AI's injection rules and stops on an error finding. Licence: AI's host
  rule (`licence_for_url`); 16 of the 31 pages are `unknown` (what is stored is our summary, never the page's text).
- **Remove it before the first crawl of that database.** On an empty database the seed's chunk config becomes the active one
  (`active_config` is created once and never switched: the rebuild job is TODO), so crawled pages would be stored but **not
  shown**; the re-fetch job would also fetch these real URLs over our summaries. `--remove --apply` also deletes the
  `active_config` row when no chunk of it is left, so the crawl then creates its own. After a crawl, `--if-empty` skips.
- **The loader refuses** (exit 2, nothing written) when the database's `active_config` is another config or embedding version
  (the demo's, or a crawl's), and when the fixture's embedding version is not the pinned one.

## The list of removed URLs (needed by every crawl and re-fetch)

`SKILLFORGE_DENY_LIST` is the path of the file `remove-url` writes (`remove-url.md`). A crawl or a re-fetch **stops with `DenyListError` when it is not set or
the file cannot be read**. Before the first crawl, where nothing was removed yet, create an empty file. **The file must be the same on every machine that
crawls, and be backed up: where it lives is open (DevOps).**

