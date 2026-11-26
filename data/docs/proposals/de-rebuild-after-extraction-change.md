# Design: rebuild stored pages after an extraction change

Status: **draft, version 3, 26 November 2026. Design only: no code, nothing applied.** It includes AI's decisions (Zaid, relayed on 25 and 26 November). Points that still depend on someone are marked **open**.
Trigger: AI's PR #40 (`EXTRACTION_VERSION` 2, still open), which changes `ExtractConfig.fingerprint()` and therefore `chunk_config_hash`. The same procedure serves any new `chunk_config` (a changed setting, a new `pipeline_version`) or `embedding_version`.

## Decisions (AI, Zaid)

| # | Decision | Where |
|---|---|---|
| D1 | Pages whose raw HTML has expired (30 days) are **fetched again before the rebuild**. Only a page that **cannot be fetched (404 or blocked)** leaves search, and the rebuild report gives the **count and the URLs**. | steps 2 and 7, "The report" |
| D2 | Search is served by **one version** (`active_config`). **Both versions may be in the database during the rebuild** (staging). | steps 5 and 7 |
| D3 | Pages **rejected under v1 are screened again** with the v2 rules. | "Rejected pages" |
| D4 | The rebuild runs on a **Codespace with 8 cores and 32 GB**, or on one machine with a **different `COMPOSE_PROJECT_NAME`**, and needs a **tested backup and restore** (OPS-12). | "Where it runs" |
| D5 | The **staging table needs the approval of Backend and Zaid**. | "The staging table" |

D1 now agrees with `ai/docs/ai/extraction.md` of PR #40 (line 77 at head `2a00a70`: expired pages "are re-fetched first"). An earlier version of this design said that expired pages leave search without being fetched; that is replaced.

## What exists today

- `knowledge.active_config`: one row (`chunk_config_hash`, `embedding_version`, `updated_at`). Both retrieval views join it. The pipeline inserts it on the first run; **nothing ever updates it, and there is no rebuild code**.
- The verdict (`quality_ok`, `quality_reasons`, `screening`) is stored **once per document**, not per config, and the views filter on it.
- Raw HTML lives 30 days from its first upload. **The normal pipeline does not upload raw again for unchanged content** (`pipeline/process.py` returns before the upload), so a normal re-crawl does not bring an expired raw page back.
- The clean text cannot replace the raw HTML for an extraction change: it is the output of the old extraction.
- `scripts/restore_drill.py` has run on small throwaway databases only. There is no production backup and no real restore (`backup-restore.md`).

## Where it runs (D4)

A second stack with its own database, loaded from a backup of the live one. The live stack keeps serving search from v1.

| Option | Note |
|---|---|
| Codespace, 8 cores, 32 GB | A separate machine: no name or port clash. **May cost money: the owner approves before one is started.** How the dump and the raw pages get there, and whether page content may be copied to it: **open (DevOps)** |
| The same machine, another `COMPOSE_PROJECT_NAME` | Volumes get the new prefix, so the database is separate. **Not enough by itself:** `compose.yaml` fixes `container_name: skillforge-postgres`, so a second stack cannot start; the ports (`POSTGRES_PORT`, `REDIS_PORT`) must differ too. The change is **open (DevOps)** |

Capacity was not measured. **Needed first:** a backup and a restore really tried on the real data layout, with DevOps (OPS-12).

## Order of work

The re-fetch needs a running crawler and the copy needs a quiet database, so they come one after the other.

**0. Prepare.** The merged AI code is installed in the second stack and its fingerprint equals the documented one. The restore drill passed.

**1. Count.** Run `count-pages-without-raw.sql` with `as_of` set to the planned copy date: `needs_refetch` counts the visible pages of step 2's list; rejected pages without raw HTML come on top.

**2. Re-fetch (the live crawler keeps running, old code).** The list: current documents, accepted or rejected, whose raw page is missing or will be 30 days old before the copy. Robots.txt, rate limits and the identified user agent apply as always. The request is **not conditional** (no ETag/Last-Modified), or the answer is 304 with no body.

| Fetch result | What happens |
|---|---|
| 200, same content hash | upload the raw page and record it on the document: `record_document_version()` with the raw key sets `raw_object_key` and clears `raw_deleted_at`. **The normal pipeline does not do this: a small DE job, not written** |
| 200, other content | the normal old pipeline: a new version with v1 chunks, raw stored, visible as usual |
| 404 (and 410), or `blocked` (robots.txt, deny-list) | **cannot be fetched**: recorded with URL and reason. It stays in search until the switch and leaves it then |
| another failure (timeout, 5xx, 429, `too_large`) | not "404 or blocked", so not a reason to lose the page: retried; still failing, it **blocks the switch** until it succeeds or the owner accepts the URL (**open: Zaid**) |

Repeat until only the last two kinds remain. How long it takes depends on the number of pages per host and the rate limits; not measured.

**3. Last pass, then freeze.** Run the list once more for pages that expired meanwhile. Then **stop the crawler and the pipeline workers**: from this moment until the switch nothing writes the live `knowledge` schema. **Search keeps working.** Also stop the daily storage job until the raw pages are copied, so none expires in between (a delay of the 30 day rule by hours: **open, owner**).

**4. Copy.** The live `knowledge` schema (staging table and quarantine tables included) and the raw pages it points to. The copy of the raw pages is deleted after the switch.

**5. Rebuild in the second stack,** one document per transaction, for every current document: accepted, rejected and duplicates. The old chunks stay; the new ones are stored beside them under the new hash, where the views do not show them (D2).

- Boilerplate first: `site_boilerplate` per host with the new code over the host's raw pages.
- Input is the raw HTML, the canonical URL and the document's own `fetched_at` as the retrieval date. A rebuild is not a fetch and does not use the "unchanged" shortcut.
- The new verdicts, titles, signatures and clean-text keys go to the staging table, not to `documents` yet.

**6. Check** the report and a few searches. Someone says go.

**7. Switch.** In one transaction: apply the staged values to `documents`, make the duplicate decisions again, and update the `active_config` row. A reader sees the old set or the new set. How the rebuilt rows reach the database that serves search: **open (DevOps, Backend, Zaid)**, none tried:

- **A.** load the new chunks, embeddings and staged values into the live database next to the old ones (invisible: their hash is not active), then switch there. Backend's tables are not touched. Both versions are then in the **live** index for a while: is that allowed by D2, and does filtered search suffer (**AI**)?
- **B.** point search at the rebuilt database. It is shared with Backend, so their tables must move too, or `knowledge` must live apart.

**Never** restore the whole database over the live one: Backend's rows written since the backup would be lost.

**8. Start the workers with the new code only.** Keep the old chunks 30 days for a rollback, then delete them (that job does not exist), and delete the raw copy.

**The guard (DE code, not written).** Inside its write transaction the pipeline reads `active_config` and writes nothing if its config or embedding version is not the active one. It stops a forgotten old worker after the switch.

## The four cases

| # | Today | Handled by |
|---|---|---|
| 1 | Nothing reprocesses stored pages after the fingerprint changes | step 5 |
| 2 | An accepted page crawled again gets new chunks that stay invisible | live workers keep the old code until the freeze; after the switch the new set is the active one |
| 3 | A page whose content changed under the new config loses its old chunks and shows none | old code only before the freeze, nothing written during it, and the guard after |
| 4 | A rejected page with the same content counts as "unchanged" | step 5 for the rebuild; the fix below for the normal pipeline |

## Rejected pages (D3)

- Step 2 fetches rejected documents without raw HTML too, and step 5 screens every rejected document again, whatever the reason.
- A rejected document that cannot be fetched stays rejected. It is counted separately.
- **The normal pipeline needs a fix** (`skillforge_data/pipeline/process.py`, `_find_document`, lines 227-242). A rejected page counts as done when `status = 'cleaned'` and `pipeline_version` matches; the chunk config is not looked at, and a rejected page has no chunk that would record it.
  - Shown by `tests/test_rebuild_gaps.py::test_a_rejected_page_is_screened_again_under_a_new_config` (`xfail`).
  - Workaround without a schema change, not tested: raise `pipeline_version` with the AI upgrade. `record_document_version()` does not update it for an unchanged document, so a page still rejected would be screened on every crawl.
  - A real fix records the config that gave the verdict: a column is **open (Backend)**.

## The staging table (D5)

One row per `(document_id, target chunk_config_hash)`: fetch result, state (done, failed), the new and the previous verdict and values, error, attempts. It is the source of the report and of resuming.

**Not built until Backend and Zaid approve it.** It changes neither `knowledge_views.sql` nor the `chunk_config` CHECK.

## The report

| Number | Meaning |
|---|---|
| target | current documents |
| needed re-fetch; fetched same, fetched changed | step 2 |
| **cannot be fetched (404 or blocked)** | **leave search at the switch: count and URLs** (D1), by reason |
| still failing for another reason | must be **0**, or each accepted by the owner |
| processing done, pending, failed | failed must be **0** before the switch |
| accepted to rejected | leave search at the switch, by URL and reason: a real verdict of the new code |
| rejected to accepted | appear |
| chunk count, old and new | a large difference is a reason to stop and look |

## If it fails in the middle

- The served version changes only in step 7, so search keeps working before it.
- Step 2 can be repeated: pages already stored are skipped.
- One document, one transaction in step 5: running it again does only what is pending.
- A failing document is retried a limited number of times, then stays failed and blocks the switch.
- Abort: drop the second stack and start the live workers again with the old code.
- Rollback after the switch: restore the previous verdicts and point `active_config` back, within the 30 days. Pages stored after the switch have only new chunks: freeze and rebuild them with the old code first.

## Assumptions (change any of them)

- "Both versions may be in the database (staging)" means the database the rebuild writes to. Whether the live database may hold both is the question of step 7.
- 410 is treated like 404.
- The embedding model does not change in this rebuild.
- Ingestion may stop from the copy to the switch. Its length is not measured.

## Open points

**Zaid:** the other fetch failures; whether both versions may be in the live database (step 7); the staging table; boilerplate for hosts with few pages; a deadline.
**Backend:** the staging table; how the new set reaches the database next to your tables; whether any shared environment holds real data today.
**DevOps:** OPS-12; Codespace or second stack, cost, data transfer; `container_name`; who schedules and watches the jobs.
**Owner:** the Codespace cost; stopping the storage job for the copy.

## Before this can be built

OPS-12, the approval of D5, the re-fetch job, the guard, the fix of `_find_document`, the rebuild job and its report. Tests of cases 3 and 4 exist (`tests/test_rebuild_gaps.py`, `xfail`).
