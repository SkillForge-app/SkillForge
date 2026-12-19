# Design: rebuild stored pages after an extraction change

Status: **draft, version 4, 29 November 2026. Design only: no code, nothing applied, none of it tried.** It includes AI's decisions (Zaid, relayed on 25, 26, 29 and 30 November) and rules recorded on 5 December (D9 to D12) 7 December (D13) and 8 December (D14). Where it says **DE's proposal**, nobody else has agreed. Points that still depend on someone are marked **open**.
Trigger: AI's PR #40 (`EXTRACTION_VERSION` 2, **merged into `AI` on 29 November, not into `main`**), which changes `ExtractConfig.fingerprint()` and therefore `chunk_config_hash`. The same procedure serves any new `chunk_config` (a changed setting, a new `pipeline_version`) or `embedding_version`.

## Decisions (AI, Zaid)

| # | Decision | Where |
|---|---|---|
| D1 | Pages whose raw HTML has expired (30 days) are **fetched again before the rebuild**. **Permanent** failure (404, 410, `robots.txt` forbids): the page is removed (exception: D12). **Temporary** (timeout, 5xx, 429, `robots.txt` unreachable): 3 attempts within 24 hours; then, above 5% of the pages that needed a re-fetch or with a whole site failed, the switch stops and goes to Zaid. | step 2, `de-refetch-job.md` |
| D2 | The **two versions are in the rebuild database only**. The live database stays on **v1 until the swap**. | steps 5 and 7 |
| D3 | Pages **rejected under v1 are screened again** with the v2 rules. | "Rejected pages" |
| D4 | The rebuild runs on a **Codespace with 8 cores and 32 GB**, or on one machine with a **different `COMPOSE_PROJECT_NAME`**, and needs a **tested backup and restore** (OPS-12). | "Where it runs" |
| D5 | The **staging table needs the approval of Backend and Zaid**. | "The staging table" |
| D6 | **v1 is kept 7 days after the swap.** | "v1 after the swap" |
| D7 | The rebuild job **screens every chunk with AI's `screen_block`** before the swap (30 November: sentence by sentence, not `screen_text` on the whole chunk); **any finding** sends the whole chunk to quarantine automatically. | step 6 |
| D8 | A page that still fails **temporarily** (5% or less, no whole site) is **removed from the live index at the swap**: its v1 does not stay, because search must not return v1 and v2 together. Its URL stays on the re-fetch list and it comes back as v2 at the first re-crawl (DE-09 schedule). v1 (7 days) is **for rollback only**. The number of such pages goes into the rebuild report. | "Pages removed at the swap" |
| D9 | `robots.txt` answered with **401 or 403 is permanent**. `robots.txt` not available for another reason (**429, over 512 KB, redirect problems**) is **temporary**, like a 5xx or a timeout (Zaid, recorded 5 December). | step 2, `de-refetch-job.md` |
| D10 | The **"whole site" rule applies only to a host with 3 or more pages that needed a re-fetch**. A host with fewer follows the rules of a single page (agreed with Zaid, 30 Nov, his review of PR #52). | step 2, `de-refetch-job.md` |
| D11 | The **5%** is of the pages that needed a re-fetch **in this rebuild**. The numerator is **only the temporary failures left after the 3 attempts**: permanent failures are not counted (Zaid, 5 December, his answer on the decisions). | step 2, `de-refetch-job.md` |
| D12 | A **host with 3 or more pages that needed a re-fetch**: when the site fails **temporarily**, or **all of those pages answer 404 or 410**, **stop, report, and delete nothing** (an exception to "404 and 410 mean the page is removed"). When **`robots.txt` forbids the whole site**: remove, and write it in the report. A host with fewer than 3 follows the rules of a single page (Zaid, 5 December, his answer on the decisions; the 3-page limit was already in his review of PR #52, 30 November). | step 2, `de-refetch-job.md` |
| D13 | 401 or 403 **on a page** is permanent for that page. For a host with 3 or more such pages, **all 401 or 403** also stops the switch, with nothing removed. **A mixed host does not stop it.** `robots.txt` is decided first (401 or 403 on it forbids the whole site: removed, with the reason), and what it removes is left out of the counts (Zaid, review of PR #82, 7 December). | step 2, `de-refetch-job.md` |
| D14 | A `robots.txt` rule that disallows **a page**: the page is removed for good, with the reason. A rule that disallows **the whole site**: the whole site is removed and recorded. Removed pages are not in the base of the 5% (Zaid, recorded 8 December). | step 2, `de-refetch-job.md` |

**D13 completes D12** (what D12 did not say). The re-fetch job applies D9 to D14; what it still reads on its own is in `de-refetch-job.md`.

D1 agrees with `ai/docs/ai/extraction.md`, line 77 on `AI` (expired pages "are re-fetched first").

## What exists today

- `knowledge.active_config`: one row (`chunk_config_hash`, `embedding_version`, `updated_at`). Both retrieval views join it. The pipeline inserts it on the first run; **nothing ever updates it, and there is no rebuild code**.
- The verdict (`quality_ok`, `quality_reasons`, `screening`) is stored **once per document**, not per config, and the views filter on it.
- Raw HTML lives 30 days from its first upload. **The normal pipeline does not upload raw again for unchanged content** (`pipeline/process.py` returns before the upload), so a normal re-crawl does not bring an expired raw page back. Uploading an existing key again does not restart its 30 days either.
- The clean text cannot replace the raw HTML for an extraction change: it is the output of the old extraction.
- `scripts/restore_drill.py` has run on small throwaway databases only.
- OPS-12 (#46) is merged into `DevOps`, **not into `main`**: backup, restore and a drill for the **local** stack (database and buckets). Read from `devops/runbooks/backup-restore.md`; not run by DE. There is still no production backup.

## Where it runs (D4)

A second stack with its own database, loaded from a backup of the live one. The live stack keeps serving search from v1.

| Option | Note |
|---|---|
| Codespace, 8 cores, 32 GB | A separate machine: no name or port clash. **May cost money: the owner approves before one is started**, and it must live 7 more days after the swap (D6). How the dump and the raw pages get there, and whether page content may be copied to it: **open (DevOps)**. Zaid also said "the dump later"; DE is not sure which dump is meant |
| The same machine, another project name | Volumes get the new prefix, so the database is separate. On `main`, `compose.yaml` still fixes `container_name: skillforge-postgres`, so a second stack cannot start; on `DevOps` that line is removed. Ports (`POSTGRES_PORT`, `REDIS_PORT`) must differ too |

Capacity was not measured. **Needed first:** a backup and a restore really tried on the data that will be rebuilt. OPS-12 notes that a restored object starts a **new expiry clock**: raw pages in the rebuild stack must be deleted by us, not left to age.

## Order of work

**0. Prepare.** The merged AI code is installed in the second stack and its fingerprint equals the documented one. The restore drill passed.

**1. Count.** Run `count-pages-without-raw.sql` with `as_of` set to the planned copy date: `needs_refetch` counts the visible pages without usable raw HTML; rejected pages without it come on top.

**2. Get the raw HTML (old code).** Details and open points: `de-refetch-job.md`.
- A raw object that **still exists** but would expire before the copy is **copied** to the rebuild's own storage. Fetching it again would not help.
- A raw object that is **gone** is re-fetched, without ETag or Last-Modified. Same hash: store the raw page and record it (`skillforge_data/refetch.py`: written, never run against a site). Other content: the normal old pipeline.
- Permanent and temporary failures and the stop rule: D1 and D9 to D12. Temporary failures under the stop rule: D8.
- The request asks for the original URL where one is known: the database keeps only the canonical one (**open: Zaid**).
- The rate limit lives in one process: the job runs **inside the crawler process, or not at the same time on the same hosts**.

**3. Last pass, then freeze.** Run the list once more for pages that expired meanwhile. Then **stop the crawler and the pipeline workers**: from this moment until the switch nothing writes the live `knowledge` schema. **Search keeps working.** Also stop the daily storage job until the raw pages are copied, so none expires in between (a delay of the 30 day rule by hours: **open, owner**). A temporary failure may need up to 24 hours more, inside or before the freeze (**open: Zaid**).

**4. Copy.** The live `knowledge` schema (staging table and quarantine tables included) and the raw pages it points to.

**5. Rebuild in the second stack,** one document per transaction, for every current document: accepted, rejected and duplicates. The v1 chunks stay; the v2 chunks are stored beside them under the new hash, where the views do not show them (D2).

- Boilerplate first: `site_boilerplate` per host with the new code over the host's raw pages.
- Input is the raw HTML, the canonical URL and the document's own `fetched_at` as the retrieval date. A rebuild is not a fetch and does not use the "unchanged" shortcut.
- The new verdicts, titles, signatures and clean-text keys go to the staging table, not to `documents` yet.

**6. Screen every v2 chunk (D7).** The job **imports** the function from the installed AI package (`from core.knowledge.injection_guard import screen_block, rules_fingerprint`). DE does not copy or rewrite the rules.
- Call it as `screen_block(chunk_text, source_hosts=[page_url])`: it splits into sentences and screens each. Without `source_hosts` every destination counts as another site.
- **Any finding** quarantines the **whole** chunk (`knowledge.quarantine_content`, from `de-quarantine-injection-chunks.md`: a proposal, **not applied**; AI's approval has conditions and Backend has not approved). No sentence is removed, so `chunk_id` and the embedding do not change.
- **Record** for every finding its `rule`, `sentence` and `sha256`, and with them `rules_fingerprint()` (16 hex digits) and the commit of the AI package: the fingerprint covers the patterns, not the code around them. Table changes: the quarantine proposal.
- **Needed first:** `screen_block` in `main` has **no `source_hosts` parameter** today (it does on `origin/AI`), so this call fails until AI's newer code is merged.
- Expect few findings: the same package already removed or rejected flagged text during the extraction.

**7. Check** the report and a few searches. Someone says go.

**8. Swap. DE's proposal**, so that the live database never holds two versions (D2):
1. take an OPS-12 backup of the live database;
2. in **one transaction** on the live database: load the v2 chunks and embeddings from the rebuild database, keep the previous document values, apply the staged values, make the duplicate decisions again, update `active_config`, carry over the quarantine rows, and delete the v1 chunks. That includes the pages with no v2 chunks (D8): they leave search here.

A reader sees the old set or the new set. Backend's tables are not touched (no reference to `knowledge.chunks` was found in `backend/` on `main`; other branches not checked). **Not tried:** how long this transaction takes with the HNSW index. **Never** restore the whole database over the live one: Backend's rows written since the backup would be lost.

**9. Start the workers with the new code only.**

**The guard (DE code, not written).** Inside its write transaction the pipeline reads `active_config` and writes nothing if its config or embedding version is not the active one. It stops a forgotten old worker after the switch.

## v1 after the swap (D6), DE's proposal

| Question | Answer |
|---|---|
| Where is v1 | in the **rebuild database** (it holds both versions): the v1 rows under the old `chunk_config_hash`, their embeddings, and the previous document values in the staging table. Plus the backup of step 8.1 as a second copy |
| How to go back | stop the workers; in one transaction on the live database: delete the v2 chunks, load the v1 chunks and embeddings from the rebuild database (same ids), restore the previous verdicts, point `active_config` back. Start the old code |
| What the way back costs | a data load, not a flip of one row. Its time was not measured. Pages stored after the swap have only v2 chunks and disappear from search: freeze and rebuild them with the old code first |
| Quarantine | a block made by the screening stays: going back must not bring quarantined text back |
| After 7 days | delete the rebuild database, the raw copy and the backup of step 8.1. No job does this; **who and when: open (DevOps)** |

**Not kept in the live index** (D8, 30 November): v1 is for rollback only. Keeping inactive v1 rows in the live database was the other reading; DE reads D8 as closing it.

## Pages removed at the swap (D8)

- **Which:** pages whose re-fetch still fails temporarily after the 3 attempts, when the stop rule of D1 did not fire. They have no raw HTML, so they have no v2 chunks.
- **At the swap** their v1 chunks are deleted with all the others. The `sources` and `documents` rows stay.
- **The way back for a page:** its URL stays on the re-fetch list, kept with the rebuild report, and the first re-crawl stores it as v2.
- **For going back (rollback):** their v1 chunks come back from the rebuild database with all the others, for 7 days.

**What the code on this branch does today, so "comes back at the first re-crawl" is not automatic yet** (read, not tried):

1. **Nothing runs the re-crawl schedule:** `due_for_recrawl()` exists and no job calls it.
2. **A source whose `robots.txt` could not be reached keeps the `robots_allowed` it had** (the fetcher reports nothing for it), so `due_for_recrawl()` still lists it. **A source already recorded `false` before this change stays `false`** and is never listed again: there is no clean-up step. A 401 or 403 on `robots.txt`, and a rule that forbids the URL, are recorded `false`.
3. A page is due only when its `fetched_at` is older than its window, so a page fetched shortly before the failure waits for the window.
4. A 304 answer would store nothing. Validators live in memory only today, so this needs a crawler that already holds them.
5. An accepted page with unchanged content is processed again under the new config (`_find_document` finds no chunks for it). A **rejected** one is not (case 4); it was not in search anyway.

**Removed URLs (10 December 2026): the rebuild must honour the list of `remove-url`.** A page removed on request must not come back: step 2 already
does (the re-fetch job reads the list and does not run without it). **Step 5 and the load of step 8 must also skip a removed URL** (the live database may
no longer hold it while the copy of step 4 still does). That code is not written.

## The four cases

| # | Today | Handled by |
|---|---|---|
| 1 | Nothing reprocesses stored pages after the fingerprint changes | step 5 |
| 2 | An accepted page crawled again gets new chunks that stay invisible | live workers keep the old code until the freeze; after the switch the new set is the active one |
| 3 | A page whose content changed under the new config loses its old chunks and shows none | old code only before the freeze, nothing written during it, and the guard after |
| 4 | A rejected page with the same content counts as "unchanged" | step 5 for the rebuild; the fix below for the normal pipeline |

## Rejected pages (D3)

- Step 2 gets the raw HTML of rejected documents too, and step 5 screens every rejected document again, whatever the reason. v1's rejections are not carried over.
- A rejected document that cannot be fetched stays rejected. It is counted separately.
- **The normal pipeline needs a fix** (`skillforge_data/pipeline/process.py`, `_find_document`, lines 238-253). A rejected page counts as done when `status = 'cleaned'` and `pipeline_version` matches; the chunk config is not looked at, and a rejected page has no chunk that would record it.
  - Shown by the second example in "Two known gaps, as example tests" below.
  - Workaround without a schema change, not tested: raise `pipeline_version` with the AI upgrade. `record_document_version()` does not update it for an unchanged document, so a page still rejected would be screened on every crawl.
  - A real fix records the config that gave the verdict: a column is **open (Backend)**.

## The staging table (D5)

In the rebuild database. One row per `(document_id, target chunk_config_hash)`: fetch result, state (done, failed), the new and the previous verdict and values, error, attempts. It is the source of the report, of resuming and of going back. One row for the whole run records the AI package commit and `rules_fingerprint()`.

**Not built until Backend and Zaid approve it.** It changes neither `knowledge_views.sql` nor the `chunk_config` CHECK.

## The report

| Number | Meaning |
|---|---|
| target | current documents |
| needed re-fetch; fetched same, fetched changed; raw copied | step 2 |
| **permanent failures** | **removed: count and URLs** (D1), by reason; a site stopped by D12 is reported and not removed |
| temporary failures after 3 attempts | count, **percentage of "needed re-fetch"**, whole sites; above 5% (D11) or with a failed site (D12), the switch stops |
| **removed at the swap for a temporary failure** (D8) | **count**, and the URLs (they stay on the re-fetch list) |
| processing done, pending, failed | failed must be **0** before the switch |
| accepted to rejected | leave search at the switch, by URL and reason: a real verdict of the new code |
| rejected to accepted | appear |
| screening | chunks screened, findings by rule and severity, chunks quarantined; `rules_fingerprint()` and the AI commit |
| chunk count, old and new | a large difference is a reason to stop and look |

## If it fails in the middle

- The served version changes only in step 8, so search keeps working before it.
- Step 2 can be repeated: pages already stored are skipped.
- One document, one transaction in step 5: running it again does only what is pending. Step 6 can be repeated.
- A failing document is retried a limited number of times, then stays failed and blocks the switch.
- Abort: drop the second stack and start the live workers again with the old code.

## Assumptions (change any of them)

- 7 days are calendar days counted from the swap.
- The embedding model does not change in this rebuild.
- Ingestion may stop from the copy to the switch. Its length is not measured.

## Open points

**Zaid:** `whole=False` for chunks with table rows, and a text flagged on one page only (quarantine proposal); the original URLs; the other failures (`de-refetch-job.md`); the staging table; boilerplate for hosts with few pages; a deadline.
**Backend:** the staging table; the quarantine tables; the one-transaction load next to your tables; whether any shared environment holds real data today.
**DevOps:** OPS-12 for the real data; Codespace or second stack, cost, data transfer; when `DevOps`' compose reaches `main`; who schedules and watches the jobs and deletes the rebuild database.
**Owner:** the Codespace cost, with 7 extra days; stopping the storage job for the copy.

## Before this can be built

The merge of the new AI code, OPS-12 on the real data, the approval of D5 and of the quarantine tables, what the re-fetch job still lacks (the original URLs, the raw copy, a first real run), the guard, the fix of `_find_document`, the rebuild and screening job with its report, the load and the way back. Cases 3 and 4 need their tests written with it (below).

## Two known gaps, as example tests

These two tests were in `data/tests/test_rebuild_gaps.py`, marked `xfail(strict=True, raises=AssertionError)`. The file was removed on 30 November 2026
because the data CI job fails on any skipped test, and an `xfail` is written to the JUnit report as skipped. **Both gaps are still open.**
**Write them again as normal tests (no `xfail`) when the rebuild is built.** They use `Env`, `A` and `B` of `tests/test_pipeline.py` and the fakes.

1. **Case 3.** A changed page processed under a config that is not active loses its old chunks and shows none: it leaves search.
2. **Case 4.** `_find_document` ignores `chunk_config_hash` for a rejected page: the same content counts as unchanged and is not screened again.

```python
from datetime import timedelta

import pytest
from fakes import T0, FakeExtract, fake_config, page_bytes
from test_pipeline import A, B, Env

NEWER = fake_config(version="2")          # the same pipeline after AI changed what a config produces


@pytest.fixture
def env(db):
    return Env(db)


def test_a_changed_page_stays_visible_while_the_new_config_is_not_active(env):
    env.run(A)
    assert len(env.chunk_ids()) == 3

    env.run(B, config=NEWER, at=T0 + timedelta(days=1))          # the content changed before active_config was switched

    assert env.chunk_ids() != [], "the page must still be in knowledge_chunks (old content or new)"


def test_a_rejected_page_is_screened_again_under_a_new_config(env):
    hostile = page_bytes(("an api doc sentence the old rules rejected",), title="API docs", reject=("injection",))
    assert env.run(hostile).status == "rejected"
    newer_rules = FakeExtract()
    env.extract = newer_rules                                     # the new AI code, same bytes as before

    env.run(hostile, config=NEWER, at=T0 + timedelta(days=1))

    assert newer_rules.calls == 1, "the new extraction code never saw the page"
```
