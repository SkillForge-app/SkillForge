# Data Engineering monitoring runbook (DE-11)

What each check of `skillforge_data/monitoring/` means and what to do. Written on 29 November 2026 from the code.
**None of the commands or queries here was run** (no database was started). Only the shape of the log lines was printed
from the real `LogNotifier`.

## What is wired today (read this first)

- **Nobody is alerted today.** No scheduler and no command calls `run_checks()`, and the only notifier that leaves the
  process is `LogNotifier`, which writes a log line. DE's checks are not in Prometheus or Alertmanager. The `page` and
  `ticket` below are what they **should** become when wired.
- The thresholds in `MonitoringConfig` are **assumptions**, not measured on real crawls.
- If the database cannot be reached before `run_checks()` is called, nothing in this module reports it.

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
