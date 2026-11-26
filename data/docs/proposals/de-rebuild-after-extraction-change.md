# Design: rebuild stored pages after an extraction change

Status: **draft, version 2, 26 November 2026. Design only: no code, no SQL, nothing applied.** It includes AI's decisions (Zaid, relayed on 26 November). Points that still depend on someone are marked **open**.
Trigger: AI's PR #40 (`EXTRACTION_VERSION` 2, still open), which changes `ExtractConfig.fingerprint()` and therefore `chunk_config_hash`. The same procedure serves any new `chunk_config` (a changed setting, a new `pipeline_version`) or `embedding_version`.

## Decisions (AI, Zaid)

| # | Decision | Where in this design |
|---|---|---|
| D1 | A page whose raw HTML has expired **leaves search**, and the rebuild report **counts** it. v1 and v2 chunks are **not mixed in one index**. | "Pages with no raw HTML", "Where it runs" |
| D2 | Pages **rejected under v1 are screened again** with the v2 rules. | "Rejected pages" |
| D3 | The rebuild runs on a **Codespace with 8 cores and 32 GB**, or on one machine with a **different `COMPOSE_PROJECT_NAME`**, and needs a **tested backup and restore** (OPS-12). | "Where it runs" |
| D4 | The **staging table needs the approval of Backend and Zaid**. | "The staging table" |

**How DE reads "not mixed in one index" (open: Zaid to confirm).** `embeddings_hnsw_cosine_idx` is one index over the whole `embeddings` table. So the v2 chunks are built in a **separate database** (the second stack of D3), not next to v1 in the live one. If only "search never shows both" was meant, `active_config` already gives that, and version 1 of this design (building in place) would be enough.

**Difference from PR #40's text (open: Zaid).** `ai/docs/ai/extraction.md` in that PR says that documents whose raw HTML has expired are **fetched again before** the re-chunk. D1 replaces that: the rebuild does not fetch them. That file is AI's to change.

## What exists today

- `knowledge.active_config`: one row (`chunk_config_hash`, `embedding_version`, `updated_at`). Both retrieval views join it. The pipeline inserts it on the first run; **nothing ever updates it, and there is no rebuild code**.
- The verdict (`quality_ok`, `quality_reasons`, `screening`) is stored **once per document**, not per config, and the views filter on it.
- Raw HTML lives 30 days from its first upload. A later fetch of unchanged content does not upload it again (`pipeline/process.py` returns before the upload).
- The clean text cannot replace the raw HTML for an extraction change: it is the output of the old extraction. (`backup-restore.md` says it can stand in for the raw page; that holds for re-embedding only.)
- `scripts/restore_drill.py` has run on small throwaway databases only. There is no production backup and no real restore (`backup-restore.md`).

## Where it runs (D3)

A second stack with its own database, loaded from a backup of the live one. The live stack keeps serving search from v1 the whole time.

| Option | Note |
|---|---|
| Codespace, 8 cores, 32 GB | A separate machine: no name or port clash. **May cost money: the owner approves before one is started.** It needs the dump and the raw objects; how they get there, and whether page content may be copied to it: **open (DevOps)** |
| The same machine, another `COMPOSE_PROJECT_NAME` | Volumes get the new prefix, so the database is separate. **Not enough by itself:** `compose.yaml` fixes `container_name: skillforge-postgres`, so a second stack on the same machine cannot start; the ports (`POSTGRES_PORT`, `REDIS_PORT`) must also differ. The change is **open (DevOps)**. Two sets of data on one machine need the disk space |

Whether the capacity is enough was not measured. Embedding time and index build time decide it (`de-02-benchmark.md`).

**Needed first:** a backup and a restore that were really tried on the real data layout, with DevOps (OPS-12). Until then the rebuild does not start.

## Order of work

**0. Prepare.** The merged AI code is installed in the second stack and its fingerprint equals the documented one. The restore drill passed. Count the pages that will leave search (below) and show the number to Zaid and the owner **before** going further.

**1. Freeze ingestion.** Stop the live crawler and pipeline workers. **Search keeps working.** From here until the switch nothing writes the live `knowledge` schema, so the copy cannot fall behind and no page changes under the rebuild (case 3 of the table below). How long this takes is not measured. Running ingestion during the rebuild and catching up afterwards: **open**, not designed.

**2. Copy.** Back up the live `knowledge` schema (including the staging table and any quarantine table), restore it into the second stack.

**3. Empty the old set in the copy.** Delete all chunks (embeddings go with them) **in the copy only**, after checking that the connection is not the live database. The index of the copy then holds v2 only.

**4. Rebuild**, one document per transaction, for every current document: accepted, rejected and duplicates.

- Boilerplate first: compute `site_boilerplate` per host with the new code over the raw pages that still exist. Hosts with very few left: **open (AI)**.
- Input is the raw HTML, the canonical URL and the document's own `fetched_at` as the retrieval date. A rebuild is not a fetch: it does not call `record_document_version()` and does not use the "unchanged" shortcut.
- Verdicts, titles, signatures and clean-text keys are written to the staging table, then applied to `documents` in the copy; duplicate decisions are made again.

**5. Check** the report and a few searches in the copy. Someone says go.

**6. Put the new set into service**, `active_config` and chunks together in one step, so a reader sees the old set or the new set. How: **open (DevOps and Backend)**, and not tried:

- point search at the new database. It is shared: Backend's tables must move with it, or `knowledge` must live apart; or
- restore only the `knowledge` schema into the live database in one transaction. Search then waits while the index is built (hours at large sizes).

**Never** restore the whole database over the live one: Backend's rows written since the backup would be lost.

**7. Start the workers with the new code only.** Keep the old database or dump 30 days for a rollback.

**The guard (DE code, not written).** Inside its write transaction the pipeline reads `active_config` and writes nothing if its config or embedding version is not the active one. It stops a forgotten old worker after the switch.

## The four cases

| # | Today | Handled by |
|---|---|---|
| 1 | Nothing reprocesses stored pages after the fingerprint changes | step 4 |
| 2 | An accepted page crawled again gets new chunks that stay invisible | nothing is crawled between the freeze and the switch; afterwards the new set is the active one |
| 3 | A page whose content changed under the new config loses its old chunks and shows none | the freeze (step 1) and the guard |
| 4 | A rejected page with the same content counts as "unchanged" | step 4 for the rebuild; the fix below for the normal pipeline |

## Pages with no raw HTML (D1)

An accepted, visible document whose raw object is expired or missing gets **no v2 chunks**. Its old chunks are not copied under the new fingerprint. After the switch it is not in search.

- The report gives the **count**, and DE proposes the list of URLs and hosts with it.
- **This can be a large share:** every page first uploaded more than 30 days ago, however often it was re-crawled since. That is why the count is taken in step 0.
- A page comes back when the normal crawler, with the new code, fetches it again with a full response (no ETag/Last-Modified for these URLs, or the answer is 304): it has no chunks under the new config, so the pipeline processes it. Scheduling that crawl after the switch: DE, not designed.

## Rejected pages (D2)

- In the rebuild, every rejected document with raw HTML is screened again, whatever the reason (`injection`, `extraction_error`, the rest).
- Rejected documents without raw HTML stay rejected until fetched again. They are counted separately.
- **The normal pipeline needs a fix for this** (`skillforge_data/pipeline/process.py`, `_find_document`, lines 227-242). A rejected page counts as done when `status = 'cleaned'` and `pipeline_version` matches; the chunk config is not looked at, and a rejected page has no chunk that would record it.
  - Shown by `tests/test_rebuild_gaps.py::test_a_rejected_page_is_screened_again_under_a_new_config` (`xfail`).
  - Workaround without a schema change: raise `pipeline_version` together with the AI upgrade. It is part of the comparison. It is not tested, and `record_document_version()` does not update `pipeline_version` of an unchanged document, so a page still rejected would then be screened on **every** crawl.
  - A real fix records the config that gave the verdict. Where (a new column, or the staging table): **open (Backend)** if it is a column.

## The staging table (D4)

One row per `(document_id, target chunk_config_hash)`: state (done, failed, no raw), the new verdict and other values, the previous verdict, error, attempts. It lives in `knowledge` and is the source of the report and of resuming.

**Not built until Backend and Zaid approve it.** It changes neither `knowledge_views.sql` nor the `chunk_config` CHECK. With a separate database it is no longer needed to hide verdicts from search; whether a file or log would then do instead of a table: **open (Zaid)**.

## The report

| Number | Meaning |
|---|---|
| target | current documents |
| done, pending, failed | failed grouped by reason |
| **visible now, no raw HTML** | **leave search at the switch (D1)**, with the URL list |
| rejected, no raw HTML | stay rejected until crawled again |
| accepted to rejected | leave search at the switch, by URL and reason |
| rejected to accepted | appear |
| visible now, failed | must be **0** before the switch: a processing error is not a reason to lose a page |
| chunk count, old and new | a large difference is a reason to stop and look |

## If it fails in the middle

- The live database is not written until step 6, so search keeps working.
- One document, one transaction: running the job again does only what is pending.
- A failing document is retried a limited number of times, then stays failed and blocks the switch.
- Abort: drop the second stack's database and start the live workers again with the old code.
- Rollback after the switch: return to the kept database or dump. Whatever was written after the switch is lost from it: freeze ingestion first.

## Open points

**Zaid:** the reading of "one index"; fetched again or not (PR #40's text); whether the staging table is still wanted; deadline; boilerplate for hosts with little raw HTML; removing a newly found real attack before the switch (see `de-quarantine-injection-chunks.md`).
**Backend:** the staging table; how the new set is put into service next to your tables; whether any shared environment holds real data today.
**DevOps:** OPS-12 backup and restore; Codespace or second stack, cost, data transfer; `container_name`; who schedules and watches the job.

## Before this can be built

OPS-12, the approvals of D4, the guard, the fix of `_find_document`, the rebuild job and its report. Tests of cases 3 and 4 exist (`tests/test_rebuild_gaps.py`, `xfail`).
