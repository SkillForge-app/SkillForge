# Proposal: a re-fetch job before a rebuild

Status: **draft, 27 November 2026. A proposal only: no code was written.** It fills step 2 of `de-rebuild-after-extraction-change.md`.
Read from the code: `skillforge_data/crawler/` (`fetcher.py`, `run.py`, `robots.py`, `ratelimit.py`) and `pipeline/process.py`.

## Why a job is needed

For unchanged, already processed content the pipeline only refreshes the fetch time and returns **before** the raw upload (`process.py`). So a normal re-crawl does not bring an expired raw page back. AI decided that expired pages are fetched again before the rebuild.

## Which pages

Current documents (`is_current`), both kinds:

| Group | How to find it |
|---|---|
| visible pages without usable raw HTML | the rows that `count-pages-without-raw.sql` counts as `needs_refetch` (`raw_deleted`, `raw_never_stored`, `raw_over_30_days`), with `as_of` = the planned copy date |
| rejected pages without usable raw HTML | the same raw test on `quality_ok = false`; the count query does not include them |

Duplicates (`duplicate_of` set) are current documents too: they are not visible, but the rebuild processes them. The job takes them.
The database does not record the first upload, so the selection is approximate (see the limits in the query file). Listing the raw bucket is exact.

### Raw pages that still exist but will expire before the copy

**Fetching them again does not help.** The upload of an existing key is skipped and the object keeps its first upload time, so the 30 days still end on the same day. For these, copy the existing object into the rebuild's own storage instead (no request to the site). Only pages whose raw object is **gone** are re-fetched.

## What the job does for one page

1. Build a `HttpFetcher` with the crawler's `FetchConfig`. Call `fetch(url)` **without validators**, so the request is not conditional.
2. `ok`, same sha256 as `documents.content_hash`: put the raw object, then record it: `record_document_version()` with the same hash and the raw key sets `raw_object_key` and clears `raw_deleted_at` (it also sets `fetched_at`, `license` and `http_status`). Chunks are not touched.
3. `ok`, another hash: hand the page to the normal pipeline **with the old AI code** (a new version, v1 chunks, raw stored), with the source's domains and licence.
4. Anything else: record it (below).

Each run is a `crawl_runs` row, so the identified user agent, the counters and the errors are kept like any crawl.

**Which URL to request (open).** The database keeps only the canonical URL (`sources.url`). AI's `extraction.md` says to fetch the **original** URL and not the canonical one, because some servers answer 404 without the trailing slash. Asking for the canonical URL could therefore drop a page that exists. The originals are in the lists that were crawled (AI's `crawl_list()`): map them with `normalise_url(original) == sources.url`. For a URL with no original found, a 404 should not be trusted.

**Content can differ by bytes only.** A page with a timestamp or a token in its HTML gives a new hash on every fetch and becomes a new version. That is what a normal crawl does too.

## The fetcher's results

`Outcome` in `fetcher.py`. The decision is "a page that cannot be fetched (404 or blocked) leaves search"; the split of `blocked` and `failed` below is **DE's proposal**.

| Outcome | When the code gives it | Proposal |
|---|---|---|
| `ok` | HTTP 200 within the size limit | stored (steps 2 and 3). If the pipeline then fails, it **blocks the switch** |
| `not_modified` | HTTP 304 | cannot happen without validators; if it does, **blocks the switch** |
| `blocked`, "disallowed by robots.txt" | a rule forbids the URL; it is not requested | **leaves search** |
| `blocked`, deny-list | the host is on our list | **leaves search** |
| `blocked`, "robots.txt refused (401/403)" | the site refuses its rules; we treat the origin as disallowed | **leaves search** |
| `blocked`, "robots.txt unavailable (...)" | **temporary**: 5xx, timeout, too many redirects, over 512 KB; the origin is disallowed for 10 minutes | **retry later; blocks the switch** |
| `failed`, HTTP 404 or 410 | the page is gone (410 treated like 404) | **leaves search** |
| `failed`, other | timeouts and network errors, 429 and 5xx after the retries, `Retry-After` above `max_wait`, redirect without a target or more than 5, and **401, 403 or 451 on the page itself** | **retry later; blocks the switch** |
| `too_large` | over `max_bytes` (20 MB) | **blocks the switch** |

A redirect to another page (for example the home page for a removed article) ends as `ok` with other content: it becomes a new version of this source. The report should list pages whose final URL differs from the requested one.

"Blocks the switch" means: until it succeeds, or the owner accepts that URL by name.

## Politeness: rate and robots

| Rule | In the code today |
|---|---|
| at least 1 second between two requests to one host | `min_interval = 1.0`; a `Crawl-delay` in robots.txt raises it, with **no upper limit** |
| retries | 3, for 429, 500, 502, 503, 504 and network errors, doubling from 1 s, at most 60 s |
| `Retry-After` above 60 s | the page fails in this run, without waiting |
| robots.txt | checked before every URL and every redirect hop; kept 24 h, an error 10 minutes; a forbidden URL is never requested |
| user agent | `SkillForgeBot/0.1 (+repository URL)` |
| timeout, size | 15 s, 20 MB; 5 redirects |
| JavaScript pages | not rendered (Playwright is not built) |

**The rate limit lives in one process.** A re-fetch job running beside the live crawler would not know its requests: a host could get both. Either the job runs inside the crawler process (one limiter), or the two never run at the same time on the same hosts.

**Time.** At one request per second per host, a host with N pages takes at least N seconds, plus robots delays. The job should go host by host; hosts can run in parallel only inside one limiter.

## What the report gets

Per URL: group (visible, rejected, duplicate), outcome, HTTP status, reason text, final URL, same or changed content, attempts. The counts of "leaves search" and "blocks the switch" with their URLs.

## Not built, and needed first

The job, the choice of URL, storage in production, and a test of each row of the table above with a fake transport (no network in tests).

## Questions to decide

1. **AI (Zaid):** does "blocked" include a temporary `robots.txt` failure? DE proposes **no** (retry, block the switch).
2. **AI (Zaid):** is HTTP 401, 403 or 451 on the page itself "blocked" (leaves search) or a failure that blocks the switch? The code calls it `failed`.
3. **AI (Zaid):** `too_large`: keep blocking the switch, or let the page leave search?
4. **AI (Zaid):** where do the original URLs come from? Should DE store the original URL from now on (a column: **Backend** too)?
5. **AI (Zaid):** a redirect to a different page: accept it as the new content, or treat the old page as gone?
6. **Owner:** how many days, at most, may a failing URL block the switch before it is accepted as lost?
7. **DevOps:** where the job runs, so that it shares the rate limit with the crawler or never runs beside it; where the copied raw objects live and when they are deleted.
