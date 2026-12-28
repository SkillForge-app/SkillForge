# Draft GitHub issues for DE-01 to DE-16

Status: **drafts, 30 November 2026, updated 1 December. No issue was opened.** One per task, with the fields of `.github/ISSUE_TEMPLATE/task.yml`. "What" and
"Done when" are quoted from [de-task-plan.pdf](de-task-plan.pdf). Department for all: **Data Engineering**. Label: `task`. Title format: `<TASK-ID>: <title>`.

**Where the work is** (it changes what a reviewer can see):
- **main:** merged (pull request #32, merge commit `1295db5`).
- **open PR:** pushed to `Data-Engineering`, in the open pull request, not merged.
- **local:** on a local branch of one machine, **not pushed**.

**[10 Dec]** What this file calls **open PR** or **local** is now on `main` (#52, #65, #82, #85, #98), except this file and the two notes on `fix/codespace-prep` and `fix/de-13-16-scope`, which come with the next documentation pull request.

"Current state" is read from the code and the documents. GitHub approvals and CI results were **not** checked. The Definition of Done boxes of the
template are left unticked: nothing here was deployed to staging (there is none), and there are no metrics or traces yet.

**Checked again on 10 December 2026, after pull requests #52 to #98:** notes marked **[10 Dec]** say what is no longer true.

| Issue | Done-when met? | Waiting on |
|---|---|---|
| DE-01 | not confirmed | Backend |
| DE-02 | **no** (1M not measured) | DevOps (no server before delivery) |
| DE-03 | half (documented; not on staging) | DevOps |
| DE-04 | yes, locally (Playwright missing) | DevOps |
| DE-05 | yes, locally | AI, Backend (rebuild, quarantine) |
| DE-06 | yes, locally | - |
| DE-07 | yes, locally | AI (confirm the scope) |
| DE-08 | policy yes; nothing collected from GitHub | DevOps |
| DE-09 | yes, as functions | DevOps (scheduler) |
| DE-10 | **no** | Backend, AI |
| DE-11 | **no** (nothing calls the checks) | DevOps |
| DE-12 | **no** | Frontend, Backend **[10 Dec: Frontend agreed to the five events on 8 December]** |
| DE-13 | **no** | Backend, owner |
| DE-14 | drill passed locally; nothing scheduled | DevOps |
| DE-15 | yes: reviewed with DevOps on 29 November, in the open PR (1M not measured) | owner or product side (a page forecast) |
| DE-16 | **no** (not started) | AI, Backend, DevOps |

## Open questions for Backend

One item each. No answer to any of them is written in the repository.

| Item | The question | Where it is written | Who is waiting |
|---|---|---|---|
| **PR #33** (evaluation tables; merged into `Backend`, not into `main`) | where `dataset_versions` and `run_datasets` live and who migrates them; the foreign key to `evaluation_runs.id`; who enforces "no completed run without a dataset version"; the `status`, model and prompt conflicts; who inserts versions; is #33 final | `proposals/de-10-datasets-v4-draft.md`, "Questions for Backend" (**open PR**) | DE (DE-10 cannot be applied); AI for who writes a run |
| **Quarantine tables** | approve the proposed tables and their migration, now with `quarantine_findings`; a database role for the AI reviewer **[10 Dec: on `main`. AI approved version 5 on three conditions (5 December), Backend has not; `quarantine_findings` is still not in the SQL; version 6 of the proposal adds it]** | `proposals/de-quarantine-injection-chunks.md`, "Open points" (**open PR**) | DE (the screening job); AI (Zaid, the reviewer); the rebuild |
| **BE-04 and DE-13** | what user data can reach DE; how a deletion request arrives; the agreed deletion time (the owner too); backups **[10 Dec: Backend answered the first on 2 December: domain names only]** | `proposals/de-13-user-data.md` (**main**) | DE (DE-13 cannot start) |

## Blocked: `screen_block` on `main` has no `source_hosts`

- **What:** AI decided that the screen of stored chunks calls `screen_block(chunk_text, source_hosts=[page_url])`. On `main` (and on `Data-Engineering`) the function is `screen_block(text, *, whole=False)`, so that call raises `TypeError`. Read from the code, not run.
- **Where it is:** AI added the parameter in commit `0c26aa9`, part of pull request #40, which is merged into `AI` and **not into `main`**.
- **Also:** `screen_block` and `rules_fingerprint` are not exported by `core.knowledge`; they are imported from `core.knowledge.injection_guard`.
- **Affects:** DE-05 (screening job, rebuild).
- **Waiting on:** AI, until #40's change reaches `main`.
- **[10 Dec]** Still true: `screen_block` on `main` has no `source_hosts`.

---

## DE-01: Data architecture and retention rules

- **Phase:** P0 · **Needs:** — · **Contract change:** Database schemas and migrations
- **What:** Data architecture: knowledge schemas (sources, documents, chunks, embeddings) and retention rules
- **Done when:** Reviewed by BE and AI
- **Acceptance:** written approval by Backend and AI of `data-architecture.md`, `db/schema-draft.sql` and `db/knowledge_views.sql`; no retention row left marked PROPOSED.
- **Current state (main; updates in the open PR):** schema draft, views and architecture document exist; review points of AI and Backend are recorded in the document. Part of the retention table is still PROPOSED. No migrations (the schema is a draft).
- **Waiting on:** Backend (confirm, and the PROPOSED rows), DevOps (the same rows).

## DE-02: PostgreSQL, pgvector and the HNSW index

- **Phase:** P0 · **Needs:** OPS-03 · **Contract change:** No
- **What:** PostgreSQL + pgvector setup and index strategy (HNSW)
- **Done when:** Similarity query under 100 ms on a 1M-chunk test set (local first, staging in P1)
- **Acceptance:** a measured 1M run with p50, p95, p99 (the percentile agreed beforehand), 10 rows returned in every counted case; then the same on staging.
- **Current state (main):** measured at 100k (met) and 500k (not met with a cold cache on a 7.7 GB laptop). **1M is estimated, not measured**, and DevOps has no server to run it before delivery. A note on what a later run needs is **local** (`fix/codespace-prep`, nothing run). **[10 Dec: it comes with the next documentation pull request]**
- **Waiting on:** DevOps (a server with enough RAM, none before delivery; staging).

## DE-03: Object storage layout and lifecycle

- **Phase:** P0 · **Needs:** OPS-03 · **Contract change:** No
- **What:** Object storage layout for raw pages, clean text and packages; lifecycle rules
- **Done when:** Layout documented; applied to staging storage in P1
- **Acceptance:** buckets and lifecycle rules applied on staging storage, and the S3 adapter passes its test plan there.
- **Current state (main; notes in the open PR):** layout documented; S3 and in-memory adapters and the daily jobs exist and are tested in memory. The 13-step test plan for `s3.py` on SeaweedFS was **not run**. **[10 Dec: the final package key and its retention rule were decided on 8 December (`object-storage.md`); the retention job is not written]**
- **Waiting on:** DevOps (object storage on `DevOps` is not in `main`; staging).

## DE-04: Crawling service

- **Phase:** P1 · **Needs:** OPS-09 · **Contract change:** No
- **What:** Crawling service: httpx and Playwright fetchers, robots.txt and terms checks, per-domain rate limits, identified user agent, retries
- **Done when:** Disallowed URLs are never fetched (tested)
- **Acceptance:** the compliance tests pass; a Playwright fetcher behind `PageFetcher` for pages that need JavaScript.
- **Current state:** httpx fetcher, robots.txt (RFC 9309), rate limits, retries and the user agent are on **main**, tested. **Playwright is not written.** On `main` and in the open PR, a source whose `robots.txt` cannot be reached is still recorded `robots_allowed = false` and is then never due for a re-crawl. The fix is **local**, not merged (`fix/fetcher-robots-state`). **[10 Dec: old: merged, it is on `main`]**
- **Waiting on:** DevOps (OPS-09, the scraping network).

## DE-05: Processing pipeline

- **Phase:** P1 · **Needs:** DE-04 · **Contract change:** Knowledge retrieval (Data Engineering + AI); Database schemas and migrations
- **What:** Processing pipeline: raw → clean → chunk → embed; idempotent, versioned jobs. Chunking and embedding settings are configurable so AI can tune them in AI-10 and AI-11
- **Done when:** Re-running a job gives the same output
- **Acceptance:** the idempotency tests pass; a change of extraction or chunk config can be rebuilt without pages disappearing from search.
- **Current state:** pipeline on **main**, idempotency tested. Two known gaps after an extraction change are **still open**; their tests are kept as example code in the rebuild design, to be written again when the rebuild is built (**open PR**). The re-fetch job before a rebuild is written, dry run by default, **never run against a site**, with no command and no scheduler (**local**, `fix/refetch-job`, not merged). **[10 Dec: old in one point: merged (#82), with the failed-site and `robots.txt` rules (#98). Still never run against a site, no command, no scheduler. Demo rows for `knowledge_chunks` were added (#85)]** The rebuild and the quarantine are **proposals** (**open PR**): no code, no SQL applied.
- **AI's decisions (Zaid), written into the proposals (**open PR**), not built:**
  - Temporary fetch failures at 5% or less, with no whole site failed: those pages **leave the live index at the swap**. Their URLs stay on the re-fetch list and they come back at a later re-crawl, which nothing runs yet. **[10 Dec: the re-fetch job applies the stop rules; the swap and the removal are not built]**
  - The screen of stored chunks calls **`screen_block`** (sentence by sentence), not `screen_text` on the whole chunk.
  - **Any finding** sends the **whole** chunk to quarantine.
- **Waiting on:** Backend and AI (Zaid) to approve the staging table and the quarantine tables; AI (Zaid) for the open questions of the re-fetch and rebuild proposals.

## DE-06: Provenance

- **Phase:** P1 · **Needs:** DE-05 · **Contract change:** No
- **What:** Provenance: URL, retrieval date, license and content hash stored with every chunk
- **Done when:** Every chunk traceable to its source
- **Acceptance:** `chunk_provenance` returns a source for every chunk; the check passes on staging data.
- **Current state (main):** the view and the check exist and are tested.
- **Waiting on:** nobody for the local part; staging.

## DE-07: Deduplication, language detection, quality filters

- **Phase:** P2 · **Needs:** DE-05 · **Contract change:** No
- **What:** Deduplication (MinHash), language detection, quality filters
- **Done when:** Duplicate rate reported per crawl
- **Acceptance:** the rate is reported for every crawl run, and AI confirms that language detection and quality filters are theirs.
- **Current state (main):** MinHash deduplication and `duplicate_rate` are tested. Language and quality come from AI's `extract_page` and are only stored (DE's reading).
- **Waiting on:** AI (confirm that reading).

## DE-08: Public skill corpus and licences

- **Phase:** P2 · **Needs:** DE-04 · **Contract change:** No
- **What:** Public skill corpus: collect public SKILL.md files, detect licenses, store metadata
- **Done when:** Only permissively licensed files used as examples
- **Acceptance:** a real GitHub client collects files and only the allowed licences are stored, with their attribution.
- **Current state:** licence policy and collector are on **main**, tested with a fake client; a fix that keeps a stored file when its licence is unknown right now is in the **open PR**. **[10 Dec: old: that fix is on `main`]** **Nothing talks to GitHub.**
- **Waiting on:** DevOps (OPS-09 and a token).

## DE-09: Domain knowledge cache and freshness

- **Phase:** P2 · **Needs:** DE-05 · **Contract change:** No
- **What:** Domain knowledge cache: reuse documents across skills, freshness rules, re-crawl schedule
- **Done when:** A second request in the same domain reuses the cache
- **Acceptance:** shown on staging: the second request starts no crawl; the re-crawl schedule runs by itself.
- **Current state (main):** `plan_domain`, `ensure_domain` and `due_for_recrawl` exist and are tested. Freshness thresholds are assumptions. Nothing schedules the re-crawl.
- **Waiting on:** DevOps (a scheduler).

## DE-10: Evaluation datasets

- **Phase:** P2 · **Needs:** AI-04 · **Contract change:** Database schemas and migrations
- **What:** Evaluation datasets: versioned benchmark sets and human labels
- **Done when:** Every evaluation run records its dataset version
- **Acceptance:** a run cannot be stored without a dataset version; releases cannot be changed; a place for human labels.
- **Current state:** a loader that verifies `dataset_sha256` is in the **open PR**. **[10 Dec: old: it is on `main`]** Tables are a **proposal** only. Backend's branch already has `evaluation_*` tables with a `dataset_version` column (read on `origin/Backend`, not on `main`).
- **Waiting on:** Backend (where tables live, the link to `evaluation_runs`), AI (roles of the files, who writes runs).

## DE-11: Data-quality checks and monitoring

- **Phase:** P3 · **Needs:** OPS-10 · **Contract change:** No
- **What:** Data-quality checks and pipeline monitoring (failures, volumes, freshness)
- **Done when:** Alert on failed or empty runs
- **Acceptance:** a forced failed run and a forced empty run reach the on-call channel without anyone starting the check by hand.
- **Current state:** checks, alert object and notifier interface on **main**; runbook and a logger rename in the **open PR**. **Nothing calls the checks, so nobody is alerted.** **[10 Dec: `python -m skillforge_data.daily --checks` calls them now, but nothing schedules it and the only notifier writes a log line]** No metrics or traces. The runbook's commands were not run.
- **Waiting on:** DevOps (OPS-10, how DE's alerts are sent).

## DE-12: Analytics events and dashboards

- **Phase:** P3 · **Needs:** BE-18 · **Contract change:** Analytics event schema (Data Engineering → Frontend, Backend)
- **What:** Analytics: event schema and dashboards (requests, success rate, cost, ratings)
- **Done when:** Dashboard used in the weekly review
- **Acceptance:** the schema approved by Frontend and Backend; events written; a dashboard used in a weekly review.
- **Current state:** a proposal only (latest version in the **open PR**). No table, no dashboard. **[10 Dec: the proposal is on `main`; Frontend agreed to the five events and the cost rule on 8 December; no `skill_taken_down` event]**
- **Waiting on:** Frontend and Backend (approval, open questions), AI (cost events).

## DE-13: Privacy, user deletion, retention

- **Phase:** P3 · **Needs:** BE-04 · **Contract change:** No (until a deletion path is designed)
- **What:** Privacy: personal data in requests, user data deletion, retention enforcement
- **Done when:** Deletion request removes user data within the agreed time
- **Acceptance:** a test deletion request removes the user's data from every store DE owns, within the written time.
- **Current state:** retention code for raw pages, superseded documents and crawl runs on **main**, not scheduled. **User deletion not started**; the agreed time is written nowhere. Scope note: **local** (`fix/de-13-16-scope`). **[10 Dec: still true for user data. Content removal requests are in scope (8 December, 7 days to answer) and `remove-url` is built]**
- **Waiting on:** Backend (what user data reaches DE, BE-04), owner (the deletion time), DevOps (scheduler, backups).

## DE-14: Scheduled pipelines, backup and restore

- **Phase:** P4 · **Needs:** OPS-12 · **Contract change:** No
- **What:** Production pipelines scheduled; database and vector backup and restore tested with DevOps
- **Done when:** Restore drill passed
- **Acceptance:** a restore drill done with DevOps on a production-like backup, vectors and index included; pipelines run on a schedule.
- **Current state:** the restore drill passed on **local throwaway databases** (main; changes in the open PR). No scheduler, no production backup, no drill at production size. **[10 Dec: those changes are on `main`; a command for the jobs exists, still not scheduled]** DevOps' OPS-12 is on `DevOps`, not on `main`.
- **Waiting on:** DevOps.

## DE-15: Capacity plan

- **Phase:** P4 · **Needs:** — · **Contract change:** No
- **What:** Capacity plan: storage, embeddings, crawl volume for the first 6 months
- **Done when:** Reviewed with DevOps
- **Acceptance:** DevOps' answers written into section 7, and the review recorded with its date.
- **Current state:** the plan and its model are on **main**. In the **open PR**: AI's inputs (a small sample), DevOps' answers in section 7, and the line "Reviewed with DevOps on 29 Nov 2026". **[10 Dec: all of it is on `main`]** **1M stays "not measured"**: DevOps has no server for it before delivery. By the plan's page counts the 750,000 chunk, 4.4 GB scenario is "medium". Page counts are assumptions (no traffic forecast).
- **Waiting on:** nobody for the review; the owner or product side for a forecast.

## DE-16: Optimizer data and experiment tracking

- **Phase:** P5 · **Needs:** AI-23 · **Contract change:** not known yet
- **What:** Data for the optimizer and experiment tracking (MLflow)
- **Done when:** Every optimizer run reproducible from stored data
- **Acceptance:** one real optimizer run reproduced from stored data only.
- **Current state:** **not started.** No optimizer and no MLflow found on any branch read. AI has its own experiment registry (AI-25, `origin/AI`); Backend has `evaluation_*` tables. Scope note: **local**.
- **Waiting on:** AI (AI-23), Backend (who stores a run), DevOps (MLflow service).
