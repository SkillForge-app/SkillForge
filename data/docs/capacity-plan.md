# DE-15: capacity plan for the first 6 months

Status: draft of 17 November 2026, **model re-run on 29 November with AI's inputs** (section 6), **reviewed with DevOps on 29 November** (section 7, "Done when": reviewed with DevOps). Written for DevOps and the owner.
The numbers come from `bench/capacity_model.py` (pure arithmetic: change a constant, run it, copy the table). Every input is marked
**measured** (from `de-02-benchmark.md`, a development laptop with 7.7 GB RAM) or **assumption** (my guess; replace it when AI or DevOps answers).
Nothing here was measured above 500,000 chunks: the 1M index could not be built on that machine. The "large" scenario is therefore an
**extrapolation**, not a result.

## 1. Inputs

| Input | Value | Source |
|---|---|---|
| Tables per chunk (`chunks` + `embeddings` + their ordinary indexes) | 3.3 KB (3.3 GB per 1M) | **measured** (benchmark, 1M rows; chunk text there is about 400 characters) |
| HNSW index per vector (`m=16`, `ef_construction=64`) | 1.95 KB (195 MB per 100k, 977 MB per 500k) | **measured** at 100k and 500k; the same per-vector size at 1M is **assumption** |
| Vector | 384 floats = 1,536 bytes | contract (`vector(384)`), included in the 3.3 KB |
| Extra text of a real chunk | +0.7 KB | **assumption**: written for a 180 word chunk (AI's `target_words`), about 700 characters more than the benchmark's. AI's measured chunks are about 120 words, so this is probably high; **not changed** |
| Raw HTML per page | 100 KB | **assumption** (no real crawl has been measured) |
| Clean text per page | 20 KB | **assumption** |
| Chunks per page | **15** (sensitivity: 27) | from AI-10, **a small sample** (section 6); was 10 |
| Share of pages that change per month | 10% | **assumption** |
| Raw page retention | 30 days | agreed (`object-storage.md`) |
| Refresh window of a web page | 30 days (90 for SKILL.md and repo files) | `freshness.py` (**assumption** in the docs, agreed 30 days) |
| Superseded documents kept | 90 days | retention table (agreed with AI); not enforced yet |
| Per-host pause between requests | 1 second (`FetchConfig.min_interval`), more if robots.txt says | code |
| Local embedding speed | **9** chunks per second per worker, extraction included | from AI-11, **one laptop run of 222 chunks** (section 6); was 30 |
| Dump size / table size | 0.5 | **assumption** (compressed `pg_dump`; indexes are not dumped) |
| Growth | linear over 6 months | **assumption** |

## 2. The formulas

```
chunks            = pages × chunks_per_page
tables_bytes      = chunks × (3.3 KB + 0.7 KB)
hnsw_bytes        = chunks × 1.95 KB
database_bytes    = tables_bytes + hnsw_bytes + superseded_rows          (superseded_rows = changed_pages_per_month × 3 × 2 KB, small)
ram_for_search    ≈ hnsw_bytes + 0.5 GB          (the index must be cached or queries are dominated by disk reads: benchmark section 4.2)
raw_bytes         = (new_pages_per_month + changed_pages_per_month) × raw_page_bytes      (30-day retention)
clean_bytes       = pages × clean_page_bytes     (one current clean text per page; the old one is deleted when replaced)
requests_per_day  = (pages + new_pages_per_month) / 30
download_per_month= (pages + new_pages_per_month) × raw_page_bytes          (no 304 savings counted: the upper bound)
embedding_hours   = chunks_to_embed / 9 / 3600           (first load: all chunks; later: new + changed pages × chunks_per_page)
dump_bytes        = tables_bytes × 0.5
```

## 3. Three scenarios at the end of month 6 (all sizes are GB unless said otherwise)

The page counts are **assumptions**: the project has no traffic forecast yet. "Pages" means current sources.
The two tables are the output of `python bench/capacity_model.py` on 29 November, copied as printed.

**15 chunks per page, 9 chunks per second per worker**

| | small | medium | large |
|---|---|---|---|
| pages | 5,000 | 50,000 | 500,000 |
| chunks | 75,000 | 750,000 | 7,500,000 |
| tables_gb | 0.3 | 3.0 | 29.8 |
| hnsw_gb | 0.1 | 1.4 | 13.9 |
| db_gb | 0.4 | 4.4 | 44.0 |
| ram_gb | 0.6 | 1.9 | 14.4 |
| raw_gb | 0.1 | 1.3 | 12.7 |
| clean_gb | 0.1 | 1.0 | 9.5 |
| objects_gb | 0.2 | 2.2 | 22.3 |
| requests_per_day | 194.4 | 1,944 | 19,444 |
| download_gb_month | 0.6 | 5.6 | 55.6 |
| embed_first_load_h | 2.3 | 23.1 | 231.5 |
| embed_month_h | 0.6 | 6.2 | 61.7 |
| dump_gb | 0.1 | 1.5 | 14.9 |

**27 chunks per page, 9 chunks per second per worker (sensitivity)**

| | small | medium | large |
|---|---|---|---|
| pages | 5,000 | 50,000 | 500,000 |
| chunks | 135,000 | 1,350,000 | 13,500,000 |
| tables_gb | 0.5 | 5.4 | 53.6 |
| hnsw_gb | 0.3 | 2.5 | 25.1 |
| db_gb | 0.8 | 7.9 | 79.0 |
| ram_gb | 0.8 | 3.0 | 25.6 |
| raw_gb | 0.1 | 1.3 | 12.7 |
| clean_gb | 0.1 | 1.0 | 9.5 |
| objects_gb | 0.2 | 2.2 | 22.3 |
| requests_per_day | 194.4 | 1,944 | 19,444 |
| download_gb_month | 0.6 | 5.6 | 55.6 |
| embed_first_load_h | 4.2 | 41.7 | 416.7 |
| embed_month_h | 1.1 | 11.1 | 111.1 |
| dump_gb | 0.3 | 2.7 | 26.8 |

**What changed from the 17 November table** (10 chunks per page, 30 chunks per second), for 15 chunks per page:

| Row | small | medium | large |
|---|---|---|---|
| chunks | 50,000 → 75,000 | 500,000 → 750,000 | 5,000,000 → 7,500,000 |
| tables_gb | 0.2 → 0.3 | 2.0 → 3.0 | 19.8 → 29.8 |
| hnsw_gb | 0.1 (same) | 0.9 → 1.4 | 9.3 → 13.9 |
| db_gb | 0.3 → 0.4 | 2.9 → 4.4 | 29.4 → 44.0 |
| ram_gb | 0.6 (same) | 1.4 → 1.9 | 9.8 → 14.4 |
| embed_first_load_h | 0.5 → 2.3 | 4.6 → 23.1 | 46.3 → 231.5 |
| embed_month_h | 0.1 → 0.6 | 1.2 → 6.2 | 12.3 → 61.7 |
| dump_gb | 0.1 (same) | 1.0 → 1.5 | 9.9 → 14.9 |

Pages, raw pages, clean text, object storage, requests and download did not change.

How to read it:
- **Medium is now close to 1M chunks (750,000), and that was not measured.** The DE-02 benchmark measured 500,000; the 1M index build did not finish. With 27 chunks per page medium is 1.35M, **above** 1M. The medium numbers are an extrapolation, and the 17 November statement that medium is the measured 500k case **no longer holds**.
- **Large is beyond anything measured.** 7.5M to 13.5M chunks means 14 to 25 GB of index that must stay in RAM, a build that takes many hours (the 1M build was estimated at **more than 5 hours** with 1 GB `maintenance_work_mem`; it needs about 2.1 GB per million vectors to build in memory), and a restore that rebuilds it. Before choosing "large", measure 1M on a machine with enough RAM and decide on partitioning or a smaller vector type. I did not design that here.
- **Crawl load is small in every scenario.** Even large is about 19,000 requests a day (one every 4.4 seconds on average); the per-host pause only matters if many pages sit on few hosts: 1,944 pages from one host take about 32 minutes at one request per second.
- **Embedding is now a real limit:** a full pass of medium is about 23 hours on one worker (42 with 27), large about 10 days (17 with 27).
- **Query time:** the benchmark gave p50 about 30 ms warm at 500k and an **estimate** of 45 to 90 ms at 1M with the index fully cached (not demonstrated). The target "under 100 ms at 1M" (DE-02) is **not shown** yet.

## 4. What is sensitive (change one input, the result moves most)

1. **Chunks per page**: every table, the index, the embedding time and the RAM scale with it. Ask AI.
2. **Pages**: the product decides. Ask the owner or the product side for a first-6-months forecast.
3. **Raw page size**: only the object storage and the download change; a 300 KB average triples raw storage and download.
4. **Embedding speed**: decides how long a re-embedding takes when AI changes the model or the chunk config (every chunk of the old config is rebuilt).

## 5. Rebuilds cost extra space and time

A new chunk config or embedding version creates a second full set of chunks and embeddings next to the old one. AI decided on 29 November that v1 is kept **7 days** after the swap
(`proposals/de-rebuild-after-extraction-change.md`; the retention table in `data-architecture.md` says the same). **Plan for up to 2× the database size during a rebuild** (assumption: both sets complete at once), and the index build time of section 3.

## 6. AI's inputs (received, used from 29 November)

| Question | Answer used | Where it comes from, and how weak it is |
|---|---|---|
| Chunks per page | **15**, sensitivity **27** | AI-10 (`extraction-2026-10-25`): **8 real pages chosen by hand**, 214 chunks (median 14.5, mean 26.75; one FAQ page alone has 128) |
| Chunk size | target 180 words, about **120 words** per chunk | the same report (page medians 112 to 166) |
| Embedding speed | **9 chunks per second** per worker, extraction included | AI-11 (`recall-2026-11-01`): `bge-small-en-v1.5` ONNX on a **laptop CPU**, 222 chunks in 24.3 s |
| How often a rebuild happens | **one now** (#40), then **one or two a quarter** after launch | AI |
| Load, for the handover | **tens of skills a day**, **5 to 10 queries** per skill, **k = 5** | AI; **there is no real forecast** |

**Read these with care:**
- **The sample is small.** Eight hand-picked pages and one timing run on a laptop. Real sites can differ in both directions; measure again on the first real crawl.
- **Both were measured before `EXTRACTION_VERSION` 2** (#40), which keeps sentences that version 1 removed. Not measured again.
- **A rebuild** costs one `embed_first_load_h` of section 3: medium about 23 hours on one worker (42 with 27 chunks per page). One or two a quarter means 23 to 46 hours (42 to 83) of one worker each quarter, if medium is reached.
- **Query load is small on average:** if "tens" means 10 to 90 skills (**DE's reading**), that is 50 to 900 queries a day, each returning 5 passages. Peaks and concurrent queries were **not** measured.

Still needed from AI: pages and chunks **per skill and per domain** (this turns the page counts into a forecast), the speed on the **target machine**, and whether a GPU or a hosted embedding is planned.

## 7. DevOps' answers

As received, relayed by the owner. DE did not run or check any of them.

- Budget and limits: no cloud. The demo runs on GitHub Codespaces (7.9 GB RAM, measured 2.9 GB used by the full stack), with a laptop as backup. Small and medium fit; large does not.
- 1M benchmark: no server available to run it before delivery. The DE-02 1M target stays "not measured".
- Object storage: SeaweedFS (Apache-2.0, S3-compatible), not MinIO (MinIO's community edition is archived and unpatched). Optional objectstore compose profile, with the 35-day rule on raw/ applied and tested (#46). No production storage yet.
- Backup and restore (OPS-12, #46): pg_dump -Fc scripts under devops/backup/. Drill on a seeded 20k-chunk project with HNSW: dump 5.2 s and restore 9.0 s for a 43 MB dump, with every table compared. Backups are manual (before a demo), with no schedule, because there is no production.
- Egress: OPS-09 isn't built. Crawls run directly from the local or Codespaces environment, with the per-host pause.
- Redis: agreed, not needed in these numbers.

**Which scenario is the 750,000 chunk, 4.4 GB database one?** By this plan's own definition it is **medium**: section 3 defines the scenarios by their
page counts (small 5,000, medium 50,000, large 500,000 pages, all assumptions), and 750,000 chunks and 4.4 GB are the medium column at 15 chunks per
page. **A rule that places another number of pages, chunks or gigabytes in a scenario is not written.** So "small and medium fit" is read against
these columns; whether DevOps used the same ones is not written either. The same medium scenario at 27 chunks per page is 1,350,000 chunks and
7.9 GB, and both are above the 500,000 chunks that were measured.

Reviewed with DevOps on 29 Nov 2026

## 8. Needed from Backend / the owner

A forecast of crawled domains and pages for the first 6 months, and the agreed retention numbers marked PROPOSED in `data-architecture.md` (they change the object storage and superseded-document numbers).

## 9. What is not in the numbers

WAL and replication overhead, table bloat, `pg_dump` of object storage, logs (90 days), Redis, the packages bucket (Backend's), the analytics tables (DE-12), the evaluation datasets (DE-10), and MLflow (DE-16).
