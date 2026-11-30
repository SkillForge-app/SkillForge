# Plan for what is left of DE-08 to DE-16, aligned with the task plan

Status: 17 November 2026, refreshed 21 and 22 November 2026 (on 22 November the table and the differences below were brought into line with the status section; rewritten on 21 November, after the text of `de-task-plan.pdf` was pasted in; I still cannot open the PDF itself).
A plan, not code. Estimates are mine (working days, one person, with tests and docs), so they are **assumptions**. Anything not from the PDF
text, the code or the docs is marked "assumption".

**Corrections to the first version of this file.** (1) The PDF's last phase is **P5 = DE-16 only**; this file used "P5" for DE-11 to DE-16, which was wrong.
(2) **DE-16 needs AI-23, not DE-10.** DE-10 needs AI-04 (the seed benchmark). (3) The first version left out DE-08 (the collector) and DE-10.
(4) Go-live checks of the PDF: crawler compliance tests pass and every chunk has provenance (DE-04, DE-06); backups restored and data deletion works (DE-13, DE-14).

## Status of 22 November 2026 (the table below now agrees with it)

- **PR #32** (`Data-Engineering` into `main`, one big PR) is open. **CI is green**; it waits for approval from AI and Data Engineering. While it is under review only fixes the user explicitly authorises are pushed (22 November: the robots.txt rules as RFC 9309, the 512 KB limit, validators after processing, the CodeQL fix); other new work stays in local commits.
  The PR changes the contracts `db/knowledge_views.sql` and `db/schema-draft.sql`: label `contract-change`, review from Backend.
- **The `ai_real` tests ran on 21 November: 7 passed, 0 skipped** (`p6-progress.md`). They stay deselected by default.
- **DE-10:** AI-04 is on main (seed benchmark 1.0.0, PR #25). Done: `skillforge_data/datasets/` (the loader that verifies `dataset_sha256` the way AI does, 17 tests, also on the real files). Proposal v3 (Backend's reply: a separate schema is accepted if `runs` points to Backend's run by ID); tables **not applied**.
  Note: the 30 labelled requests are ground truth for the Request Analyzer, **not** human labels; human labels will be a later MINOR release (AI's data card).
- **DE-12:** proposal v4 (the five events from Frontend's reply, `platform` required, `source` api or worker, `event_id` idempotency, `actor_key` options; the new SQL and queries are **not tried**), marked as a **contract that needs FE and BE approval**. Backend asked to review the proposals before a pull request. No table.
- **DE-08, DE-11, DE-13, DE-14, DE-15:** done as planned in the 17 November round (collector with a fake client, monitoring checks, retention job, restore drill, capacity plan). The real GitHub client, the notifier, a scheduler and a production backup wait for DevOps.
- **DE-05:** the adapter has no pip extra any more (dependency confusion), Python is `>=3.11.5`, and `docs/ai-install.md` says how to install AI's code from the path.

What each department still has to give us:

| Department | Needed |
|---|---|
| AI | approve PR #32; answers in `proposals/de-10-datasets.md` (who writes runs, storage of files, the human-label release) and de-05 and de-09; AI-23 for DE-16 |
| Backend | review of the contract section of PR #32 (`chunk_config` CHECK, 4 view columns); answers on proposals de-04, de-05, de-09, de-10, de-12 and de-13 (what user data reaches DE, the deletion time); BE-18 for events |
| Frontend | the events they send and the questions of the weekly review (DE-12) |
| DevOps | OPS-09, OPS-10, OPS-12, a scheduler, production object storage, the model cache volume and the optional `ai_real` CI job, MLflow, a staging |
| Owner | open one GitHub issue per task, decide on a type checker, and the agreed deletion time |

## The state of each task against its "Done when"

| Task | "Done when" (PDF) | Needs | Our real state (from code and docs) | What is missing | Build now |
|---|---|---|---|---|---|
| DE-08 | only permissively licensed files used as examples | DE-04 | policy done: `licensing.py`; **the collector is done** with a fake client (`skillforge_data/corpus/`; a stored file is kept when its licence is unknown right now) | the **real GitHub client** (it needs a token and OPS-09): nothing talks to GitHub yet | the real client waits for OPS-09 |
| DE-10 | every evaluation run records its dataset version | AI-04 | the **loader** is done (`skillforge_data/datasets/`, it verifies `dataset_sha256` like AI does); **no tables applied** | the tables (proposal `proposals/de-10-datasets.md` v3, a separate `evaluation` schema) wait for Backend and AI | tables only after Backend and AI answer |
| DE-11 | alert on failed or empty runs | OPS-10 (OpenTelemetry collector, logs, metrics, traces, alerts) | **done as code**: `skillforge_data/monitoring/` (checks, an alert object, a notifier interface), `crawl_runs` with status and counters, duplicate rate per crawl | **metrics and traces do not exist** (only `logging`); no real alert path or notifier | wiring to OPS-10 |
| DE-12 | dashboard used in the weekly review | BE-18; the schema is a **contract** (producer DE; consumers FE and BE) | proposal v4 only (no table) | the table, the shared writer and the dashboards wait for FE and BE approval of the contract | no table until FE and BE approve |
| DE-13 | a deletion request removes user data within the agreed time | BE-04 (auth) | the retention job is done (`storage/retention.py`, `storage/jobs.py`: raw expiry, orphan sweep, superseded documents and `crawl_runs`); knowledge tables hold public content only | **user-data deletion** is unknown (what user data reaches DE, and the agreed time, are not written anywhere) | `proposals/de-13-user-data.md` waits for Backend |
| DE-14 | restore drill passed | OPS-12 | storage job `run_daily_storage_job()` (and `run_daily_jobs()`); `due_for_recrawl` for a scheduler; the **restore drill** ran on a throwaway database | **no scheduler and no production backup**; scheduled prod pipelines and backup and restore of the database **and the vectors** with DevOps | the scheduler and real backups wait for DevOps |
| DE-15 | reviewed with DevOps | - | benchmark numbers exist (`de-02-benchmark.md`, 1M **estimated**); storage layout documented; `capacity-plan.md` written | the review with DevOps | the review |
| DE-16 | every optimizer run reproducible from stored data | AI-23 | config fingerprints, `chunk_config_hash`, `embedding_version`, `pipeline_version` exist and describe how data was made | optimizer data tables, MLflow, the rule for keeping data a run used | design after AI-23 is known; **P5, after launch** |

For the finished tasks (DE-01 to DE-07, DE-09) see "Differences from the PDF" below: two of them are not fully met either.

## Differences from the PDF

1. **DE-02 is not met.** Done when: "similarity query under 100 ms on a 1M-chunk test set (local first, staging in P1)". The 1M data was generated but the HNSW index
   could not be built on this machine (7.7 GB RAM): the 1M numbers in `de-02-benchmark.md` are **estimated, not measured**. The 100 ms target is met only on smaller sets. And there is no staging.
2. **DE-03: "applied to staging storage in P1"** is not met: the layout is documented and coded (S3 adapter, in-memory storage), nothing runs on real object storage (MinIO needs DevOps).
3. **DE-04:** the Playwright fetcher is **not written** (only the `PageFetcher` interface; httpx only). Needs OPS-09 for a scraping network. "Disallowed URLs are never fetched (tested)" is met.
4. **DE-08 lacks the real GitHub client** (see the table). The policy and the collector (with a fake client) are complete.
5. **DE-07:** duplicate rate per crawl is met. Language detection and quality filters are AI's (`extract_page`) and only stored by us; I read the task that way (p2-progress.md) and asked AI to confirm.
6. **There is no type checker in `data/`.** The PDF's Definition of Done says "lint and type checks"; `pyproject.toml` has `ruff` and `pytest` only (no mypy or pyright). Adding one is a choice for the owner (assumption: mypy, 1 to 2 days to get a clean run on the code; AI's `ai/pyproject.toml` already uses mypy with the pydantic plugin, so it would match).
7. **Metrics and traces do not exist yet** (the Definition of Done asks for "logs, metrics and traces for new jobs"). We have logs and `crawl_runs` counters only. It depends on OPS-10.
8. **Staging deployment** (also in the Definition of Done) is not possible: no staging yet (OPS-06 in the PR template).
9. **There are no GitHub issues for our tasks.** The Definition of Done says "PR linked to an issue", and the PR template has `Closes #`. Someone must open one issue per task (DE-04 to DE-16) before the PRs.
10. **Go-live check "backups restored and data deletion works"** is open: DE-13 and DE-14 are not done.

## Order (assumption) and size

This is the plan of 17 November. Rows 1 to 5 (DE-11, DE-13, DE-15, DE-08 with a fake client, the DE-14 drill) are **done**; DE-10 and DE-12 are proposals; DE-16 waits for AI-23.

| Order | Task | Unblocked now? | Estimate (assumption) | Waits for |
|---|---|---|---|---|
| 1 | DE-11 checks, alert interface | yes | 3 days | OPS-10 for the real notifier |
| 2 | DE-13 retention job; user-data questions | the job yes | 2 days + answers | BE-04, Backend (deletion time, user data) |
| 3 | DE-15 capacity plan | yes | 2 days | DevOps review |
| 4 | DE-08 collector | with a fake client yes | 3 days | OPS-09 for the real client |
| 5 | DE-14 restore drill, then schedules | the drill yes | 3 days + 3 | OPS-12, DevOps |
| 6 | DE-10 datasets | proposal only | 1 day + 3 | AI-04, Backend, AI |
| 7 | DE-12 analytics | proposal only | 1 day + 3 | BE-18, FE, BE |
| 8 | DE-16 optimizer data, MLflow | no | 3 + 4 | **AI-23**, DevOps (MLflow service) |

Reason: DE-11 first because the other jobs report through it; DE-13 and DE-15 shape what DE-14 schedules and how big the backups are; DE-10, DE-12 and DE-16 wait for other departments, so the proposals go out early.
About 25 to 30 days in all, about 13 of them not blocked by anyone (assumption).

## Per task: what to build now, what waits

- **DE-08:** collector package `skillforge_data/corpus/` with a `GitHubClient` interface (search `SKILL.md`, fetch file, fetch repo licence), policy from `licensing.py`, idempotent, rate-limited; counts refused files without storing their content. Waits: the real client needs OPS-09 and a token (a secret: DevOps).
- **DE-10:** tables (dataset, dataset_version, item, label, eval_run with `dataset_version_id`), versioned and immutable once released. Needs AI-04's format first. Labels are human data: who may write them is a question for AI.
- **DE-11:** checks (failed run, empty run, no successful run for N days, sudden volume drop), `Alert` + `Notifier` interface, structured log events. Later: metrics and traces with OPS-10.
- **DE-12:** event schema as a **contract** (versioned, no personal data, anonymous actor id), `analytics` schema, views for the weekly review. Ask FE and BE for the review's questions first.
- **DE-13:** retention job (documents 90 days, `crawl_runs` 12 months; the DB first, then the files), then user-data deletion once Backend says what user data can reach us. The agreed time is unknown.
- **DE-14:** drill on a throwaway database inside the existing container (dump, restore, compare counts, check the HNSW and a similarity query); then a scheduler and real backups with DevOps. HNSW rebuild time is part of the drill (assumption: it is slow on a large set).
- **DE-15:** `capacity-plan.md` with formulas from measured numbers, three scenarios, inputs needed from AI and DevOps.
- **DE-16:** run record (dataset version, data snapshot as document hashes, `chunk_config_hash`, `embedding_version`, code version, seed, metrics). **Documents are deleted by retention** (documents after 90 days when superseded), so "reproducible" needs a rule for what a run keeps: ask AI. MLflow is heavy: keep it in an optional extra, like `ai`.

## Dependencies in one place

| On | What we need | Tasks |
|---|---|---|
| DevOps | OPS-09 (scraping network), OPS-10 (collector, alerts), OPS-12 (backups), a scheduler, prod object storage, the MLflow service, a staging | DE-04 (Playwright), DE-08, DE-11, DE-14, DE-16 |
| Backend | answers on proposals de-04, de-05, de-09; BE-04 (auth) and what user data reaches DE; BE-18 (analytics) | DE-13, DE-12 |
| AI | AI-04 (seed benchmark), AI-23 (optimizer), confirm `host_boilerplate` and DE-07's scope | DE-10, DE-16 |
| Frontend | the questions of the weekly review | DE-12 |
| Owner | open one GitHub issue per task; decide on a type checker; the agreed deletion time | all |
