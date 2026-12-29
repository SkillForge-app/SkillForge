# Data map of Data Engineering (privacy)

Status: **written on 2 December 2026 from the files of the branch `Data-Engineering` (commit `0c18b03`) and what the files say about other branches. Nothing was run to write it.**
**Updated on 5 December 2026** for the command that runs the jobs (`python -m skillforge_data.daily`) and for `remove-url`; the rest was not checked again.
**Updated on 10 December 2026** for the content removal decision of 8 December, and for the deny-list that the crawler and the re-fetch job now read by
themselves; the rest was not checked again.
Every claim names its file. Where I found nothing, it says **unknown**. This is a map, not a legal opinion: whether any number below is enough is not decided here.

## How to read the table: four different things

| Word | Means | Where I looked |
|---|---|---|
| **Designed** | a document says it | `data-architecture.md` ("Retention"), `object-storage.md`, `backup-restore.md`, `proposals/` |
| **Implemented** | code exists in the repository that does it | `skillforge_data/storage/jobs.py`, `storage/retention.py`, `storage/daily.py`, `pipeline/process.py` |
| **Scheduled** | something starts that code by itself, every day | `compose.yaml`, `.github/workflows/`, `devops/` |
| **Tried** | a test or a run showed it works | `tests/`, and the "Tested" sections of the documents |

**The most important result: nothing schedules any Data Engineering job.** `run_daily_jobs()` (`storage/daily.py`) and `run_daily_storage_job()` (`storage/jobs.py`)
are defined and tested, and the command `python -m skillforge_data.daily` (`skillforge_data/daily.py`; `runbook.md`, "Run the jobs") calls them and `run_checks()`, **but nothing starts that command**. Without `--apply` it deletes nothing. Scheduling it is DevOps's (DE-14).
The only schedules in the repository are Dependabot, CodeQL and Trivy (`.github/`), and none of them runs our code. So **every "implemented" retention rule below waits for someone to run it.**

## The stores

"Personal data" here means data about a person. DE's tables hold **public web content only** (`data-architecture.md`, "Personal data"; `proposals/de-13-user-data.md`): no table has a user id, an email or a user's request.
A public page can still name a person, and **no code looks for that**: I searched `skillforge_data/` for personal-data handling (names, emails, redaction) and found none.
How many such pages are in the data: **unknown** (not measured).

| Store | What is kept | Personal data? | Retention that is written | Code that enforces it | Scheduled? | Tried? |
|---|---|---|---|---|---|---|
| `knowledge.sources` | page URL, host, type, licence, robots flags | public URLs; a URL can contain a name: **unknown** how often | "never fetched, or not fetched for 12 months": delete (`data-architecture.md`) | **none for age.** `DELETE FROM knowledge.sources` is run only by the licence withdrawal of a `skill_md` file (`corpus/collector.py`) and, for one URL on request, by `remove-url` (`takedown.py`) | no | no |
| `knowledge.source_domains` | pair (source, skill domain name) | no (domain names from a fixed list) | none of its own; goes with its source (`ON DELETE CASCADE`) | by the cascade only | no | cascade: not found tested here |
| `knowledge.documents` | fetch time, HTTP status, hashes, licence, **page title (up to 200 characters)**, `screening` (AI's rule codes, positions, hashes: no text), object keys | the title comes from a public page and can name a person | current: while the source exists. **Superseded: 90 days** | `delete_superseded_documents` (`storage/retention.py`). **Age is counted from `fetched_at`**, not from the moment it was superseded (the schema has no such column; written in the file) | **no** | yes: `tests/test_retention.py`, in-memory storage, throwaway database |
| `knowledge.chunks` | **the text of the page**, cut in passages, with sections and concepts | **yes, possible**: it is page text | an old version's chunks: deleted when the new version is stored. An inactive chunk config: **7 days** after the swap | the first: `pipeline/process.py` (same transaction as the new version), runs **when a page is processed**, so it depends on a re-crawl, which nothing schedules. The second: **"no job does this yet"** (`data-architecture.md`) | no | the first: pipeline tests (not re-run for this map) |
| `knowledge.embeddings` | one vector per chunk, model name, domains | a vector made from page text; whether text can be recovered from it: **unknown** | with its chunk (`ON DELETE CASCADE`) | by the cascade | no | see chunks |
| `knowledge.crawl_runs` | start and end, status, user agent, settings, counters, **an `error` text** | the `error` text is an exception message; what it can contain (a URL, for example) was **not checked** | **12 months** (365 days from `started_at`; a running run is kept) | `delete_old_crawl_runs` (`storage/retention.py`) | **no** | yes: `tests/test_retention.py` |
| Raw pages (object storage, bucket `skillforge-raw`) | the HTML, PDF or Markdown as fetched, with metadata `source-url`, `crawl-run-id`, `fetched-at` | **yes, possible** | **30 days from the first upload** (`object-storage.md`); a re-fetch of the same bytes does not extend it | `expire_raw` (`storage/jobs.py`): database first, object after the commit | **no** (see below for the bucket rule) | yes with an in-memory store. **Against SeaweedFS: not run**: the test plan in `object-storage.md` section 6 says "not run: nothing in this section was tried by DE" |
| Raw pages: the 35-day bucket rule | the same objects | | **35 days** after upload, as a safety net | **SeaweedFS itself**, a lifecycle rule created by DevOps' `objectstore-init` | **yes, but only where that service runs**: it is in `compose.yaml` on the **`DevOps` branch** (`object-storage.md`: "It is not on `main` yet"). I checked: `compose.yaml` on `origin/main` and on `origin/Data-Engineering` has no SeaweedFS. No production storage exists | DevOps wrote that an object with a past expiry date was deleted by a manual lifecycle pass on a probe bucket (`devops/runbooks/backup-restore.md` on `origin/DevOps`). **35 real days were not waited for** (`object-storage.md`). Expiry runs once a day, so an object can live up to a day longer |
| Clean text (bucket `skillforge-clean`) | the text from AI's `extract_page()` | **yes, possible** | until a newer version replaces it. Other extraction versions of a live document stay until a rebuild removes them (**"TODO"** in `storage/jobs.py`) | the pipeline deletes the old object when the new one is stored (`pipeline/process.py`); `sweep_orphans` deletes objects no row points to, **24 hours** old, and keeps the clean text of a live document | **no** | in-memory only |
| Logs | page URLs and exception text in log lines of the crawler, the pipeline and the jobs (`logger.warning("robots.txt of %s ...")`, `"crawl of %s failed"`, ...), and the alert events of `monitoring/` (numbers and ids only, by its own comment) | URLs and exception messages; same question as for `error` | **90 days** (`data-architecture.md`, "Crawl and pipeline logs") | **none.** The code writes to Python's logging; where the logs go and who deletes them is **unknown**: no file I read says | no | no |
| Backups | `pg_dump` of schema `knowledge` (so all the rows above), and the object buckets if DevOps backs them up | the same as the rows | **not written** for the backups themselves. `backup-restore.md`: "raw expires after 30 days, so its backup is short-lived" | none | **no**: "Backups are manual (before a demo), with no schedule, because there is no production" (`capacity-plan.md`) | the drill on a throwaway database (`backup-restore.md`): schema and vectors only. A real restore was **not** done |

Not covered because they are not DE's tables: the user's request, accounts and design runs (Backend), the analytics events (`proposals/de-12-analytics-events.md`, a proposal), the evaluation tables (`proposals/de-10-...`), and the packages bucket (DevOps and Backend).

## What a person can and cannot rely on today

1. **Raw pages:** after 30 days they should be gone, but **only if someone runs the job** (`python -m skillforge_data.daily --retention --apply`). Where the SeaweedFS rule exists (the `DevOps` branch, local), 35 days is the backstop. Nowhere is there both a scheduler and a production store.
2. **Superseded documents and old crawl runs:** the same: the function exists, is tested, and the command calls it; nothing runs the command.
3. **Sources and logs:** the retention periods are written and **no code applies them**.
4. **A restore resets the clock.** DevOps' restore cannot keep an object's `LastModified`, so after a restore a raw page counts its 30 and 35 days **from the restore** and can live longer than 30 days from its real first upload. The original time is in the backup's manifest and **no step uses it** (`object-storage.md` section 6; **open: DevOps, DE**).
5. **Backups keep what was deleted** until the backups expire. No backup retention is written. Whether a deletion must also reach backups is question 8 of `proposals/de-13-user-data.md`: **open**.

## The crawler

- It sends `User-Agent: SkillForgeBot/0.1 (+https://github.com/SkillForge-app/SkillForge; knowledge collection for agent skills)` (`USER_AGENT` in `crawler/fetcher.py`; `data-architecture.md`, "Crawler identity").
- It reads and obeys `robots.txt` for the product token `SkillForgeBot` (RFC 9309; `crawler/robots.py`). `tests/test_robots_rfc9309.py` exists. It waits `min_interval` = 1 second between two requests to one host (`FetchConfig`).
- It has a **host** deny-list (`FetchConfig.denylist`, "terms of service review: manual decision"). Nothing in the repository fills it. A second list, of single removed URLs, is described below.
- Public pages can name private persons. A request to remove content is **in scope** since 8 December (below).

## Removing one URL

`python -m skillforge_data.takedown URL --deny-list FILE --audit FILE` (`takedown.py`; `docs/remove-url.md`) removes one URL: with `--apply` it deletes the `sources` row and adds the sha256 of the URL to a deny-list file; without it it is a dry run. The raw and clean objects go later, at the orphan sweep, **if the job runs**. **Since 10 December the crawler and the re-fetch job read that file by themselves** (path: `SKILLFORGE_DENY_LIST`), once when they start, and do not run without it. The pipeline and the GitHub collector do not check it, and nothing builds a crawler in production yet. It was tried only on throwaway databases, not on real data, a real store, or during a running crawl. Takedown requests are in scope since 8 December (next section).

## Content removal requests (decision of 8 December 2026, Zaid)

Question 9 of `proposals/de-13-user-data.md` is **closed**.

| Point | Decision |
|---|---|
| What a content owner can ask | that their pages are removed from the knowledge index, and that any skill that copies from them is reviewed |
| How they ask | the GitHub issue template **"Content removal request"**. No personal e-mail addresses |
| Time to answer | **7 days** |
| The page that explains it | written by Omar; DE links it to DE-13 |

**On our side** a request is carried out with `remove-url` (above). **The crawler and the re-fetch job read what it writes** (10 December). On 10 December the
issue template was not yet in `.github/ISSUE_TEMPLATE/` on `main`. Who reviews the skills is not said.

## What I could not find (unknown)

- Whether the crawled data contains personal data, and how much.
- What the `crawl_runs.error` text and the log lines can contain besides a URL.
- Where the logs are written, and who deletes them after 90 days.
- Any retention period for backups, or a rule for deleting from backups.
- Whether text can be recovered from an embedding.
- Any schedule for `python -m skillforge_data.daily` (DE-14 says it waits for DevOps).
- How a **user data** deletion request would reach DE, and the agreed time for it: both **open** in `proposals/de-13-user-data.md` (content removal requests are answered above). Backend's answers of 2 December (request text does not reach DE; their own deletion is not complete) are recorded in `proposals/de-13-user-data.md`.
- Whether a licence or legal review of storing page text was done: no file says so.
