# Design: rebuild stored pages after an extraction change, without a page disappearing from search

Status: **draft, 26 November 2026. Design only: no code, no SQL, nothing applied.** Points that depend on someone else are marked **open**.
Trigger: AI's PR #40 (`EXTRACTION_VERSION` 2, still open), which changes `ExtractConfig.fingerprint()` and therefore `chunk_config_hash`. The same procedure serves any new `chunk_config` (a changed setting, a new `pipeline_version`) and, in a smaller form, a new `embedding_version`.

## What AI asks of DE

In `ai/docs/ai/extraction.md` **as changed by PR #40**: re-chunk and re-embed every current document under the new fingerprint, then switch `active_config`; documents whose raw HTML has expired (30 days) are fetched again first; re-chunk with the code that merged, not an earlier checkout of the PR branch. **No deadline is given** (the 30 days are the life of raw HTML). The version of that file before #40 only says "a new value means a new chunk set".

## What exists today

- `knowledge.active_config`: one row (`chunk_config_hash`, `embedding_version`, `updated_at`). Both retrieval views join it.
- The pipeline inserts the row on the first run (`ON CONFLICT DO NOTHING`). **Nothing ever updates it, and there is no rebuild code** and no job that deletes the chunks of an inactive config.
- The document's verdict (`quality_ok`, `quality_reasons`, `screening`) is stored **once per document**, not per config, and the views filter on `quality_ok`.

## The four cases

| # | Today | Handled by |
|---|---|---|
| 1 | Nothing reprocesses stored pages after the fingerprint changes | a rebuild job over every current document (step 2) |
| 2 | An accepted page crawled again gets new chunks that stay invisible | expected until the switch; the switch makes them visible (step 4) |
| 3 | A page whose content changed under the new config loses its old chunks, and the new ones are invisible: **it disappears** | until the switch, **only the old code writes live pages** (rule 1); the pipeline refuses to write under a config that is not active (rule 2) |
| 4 | A rejected page with the same content counts as "unchanged" and is never screened again | the rebuild takes **rejected documents too**, and does not use the "unchanged" shortcut |

## Two rules

1. **Two environments until the switch.** The extraction version is a constant of the installed AI code, so one process cannot produce both the old and the new chunks. The crawler and pipeline workers keep the **old** installation; the rebuild job runs in a separate one with the **new** code. Where it runs: **open (DevOps)**.
2. **A guard in the pipeline** (a code change in DE, not done): inside its write transaction the pipeline reads `active_config`; if its own config or embedding version is not the active one, it writes nothing and the page counts as failed (the old content stays). This also stops a forgotten old worker after the switch.

## Where the new verdicts wait

The rebuild must **not** write `quality_ok`, `quality_reasons`, `screening`, `status`, `title`, `minhash` or `clean_object_key` into `knowledge.documents` before the switch: a new rejection would hide the old, still active chunks at once.

Proposal: a **staging table** with one row per `(document_id, target chunk_config_hash)` holding the new verdict, the other values above, the state (done or failed), the error, the number of attempts, and the **previous** values (for a rollback). New chunks and embeddings go into `chunks` and `embeddings` under the new hash, where the views do not show them. The switch copies the staged values into `documents`.

- No view and no `chunk_config` CHECK changes. A new table in `knowledge` is still a schema change: **open (Backend)** to approve and to say who migrates it.
- The alternative, a verdict per config read by the views, would change `knowledge_views.sql` and needs AI and Backend. Not proposed.

## Order of work

**0. Prepare.** Merged AI code installed in the new environment; its fingerprint equals the documented one. Check free space and index size: during the rebuild the database holds two sets of chunks and embeddings. Record the target hash and the embedding version.

**1. Boilerplate.** Compute `site_boilerplate` per host with the new code over the host's stored raw pages, as one batch. Hosts with too few raw pages left: **open (AI)** whether extracting without it is acceptable.

**2. Rebuild in the background**, one document per transaction, for every current document (accepted, rejected and duplicates):

- Input is the **raw HTML**, with the document's canonical URL and its own `fetched_at` as the retrieval date. A rebuild is not a fetch: it does not call `record_document_version()` and does not move `fetched_at`.
- The clean text is **not** an input: it is the output of the old extraction, without the page structure and without the sentences the old screen removed.
- Raw expired or missing: fetch the page again with the normal crawler rules (robots.txt, rate limits) and **without** ETag/Last-Modified, or the answer is 304 with no body.
  - Same content hash: use these bytes. (The pipeline's "unchanged" path does not upload raw again, so the rebuild must keep them itself.)
  - Different content: hand the page to the **old** pipeline first (a new document version, visible as usual), then rebuild that version.
  - Cannot be fetched (gone, now disallowed, blocked): record it as failed with the reason. See "Losing a page".

**3. Catch up.** The old workers keep adding and replacing pages, so repeat step 2 for what is pending until little is left. A document is **pending** when it is current and has no successful staging row for the target, or the row says accepted but the chunks under the target hash are gone (an A to B to A change removes them).

**4. Switch.**

1. Stop the old workers (ingestion pauses; **search does not**).
2. Last catch-up.
3. Review the report (below). Someone says go.
4. **One transaction:** block writers of `knowledge.documents`; check again that nothing is pending (otherwise roll back); copy the staged values into `documents`; redo the duplicate decisions for pages whose verdict changed (a canonical page that becomes rejected promotes a duplicate; a newly accepted page is checked against the others); update the one `active_config` row (hash and embedding version). Commit. A reader sees the old set or the new set, never a mix.
5. Start workers with the new code only.

The pipeline's database role needs `UPDATE` on `active_config` and the staging table, or the switch has its own role: **open (Backend)**.

**5. After.** Keep the old chunks 30 days (retention table in `data-architecture.md`), then delete them with their staging rows and old clean-text objects. That delete job does not exist, and `active_config` keeps no history: it must record the switch time.

## Measuring progress

| Number | Meaning |
|---|---|
| target | current documents |
| done, pending, failed | as defined in step 3; failed grouped by reason |
| needs re-fetch | no raw object |
| accepted to rejected | **pages that will leave search at the switch**, listed by URL and reason (`extraction_error` included) |
| rejected to accepted | pages that will appear |
| visible now without a new result | must be **0** before the switch |
| chunk count, old and new | a large difference is a reason to stop and look |

One log event per batch, an alert when the job stops making progress (how DE raises alerts: **open (DevOps)**).

## If it fails in the middle

- `active_config` is untouched until the last transaction, so **search keeps working** at every earlier point.
- One document, one transaction: a crash leaves no half document. Running the job again does only what is pending.
- A failing document is retried a limited number of times, then stays "failed" and **blocks the switch**.
- **Abort:** delete the chunks and staging rows of the target hash. Nothing else was changed.
- A failed switch transaction rolls back whole; the old set stays live.
- **Rollback after a switch:** restore the previous verdicts from staging and point `active_config` back, within the 30 days. Pages stored after the switch have only new chunks and would disappear: rebuild them with the old code first.

## Rejected pages (injection and the rest)

All rejected documents are screened again with the new code (PR #40 narrows rules that rejected API and prompt documentation). The new verdict, whatever it is, is staged and applied at the switch. Rejected pages whose raw HTML expired are fetched again like the others. A page that was visible and is now rejected for `injection` stays visible until the switch: if a new rule catches a **real** attack, waiting is not acceptable. Removing such a page at once, before the switch: **open (AI)**.

## Losing a page

The goal is that no page disappears by accident. Two ways remain, and both are shown before the switch:

- the new code rejects a page that was accepted (a real verdict);
- a page cannot be fetched again and its raw HTML expired.

Default: **the switch does not happen** while a visible page has no new result, unless the owner accepts the listed URLs one by one. Whether old chunks may instead be kept for such pages: **open (AI)**; copying them under the new fingerprint would record something untrue, so this design does not do it.

## Open points

**AI:** deadline for the re-chunk; a newly found real attack before the switch; pages that cannot be fetched again; boilerplate for hosts with little raw HTML; whether retrieval quality suffers while the HNSW index holds two sets; telling DE before the next `EXTRACTION_VERSION` change, so raw HTML can be kept longer.
**Backend:** the staging table and its migration; the role that switches; whether any shared environment holds real data today.
**DevOps:** the second environment; who schedules and watches the job; disk space for two sets.

## Before this can be built

Tests that show cases 3 and 4 (`tests/test_rebuild_gaps.py`, marked `xfail`), the guard of rule 2, the staging table, the rebuild job, the switch, and the cleanup job. The rejection check in `pipeline/process.py` (`_find_document`) ignores `chunk_config_hash` for rejected pages; it needs fixing even without a rebuild job.
