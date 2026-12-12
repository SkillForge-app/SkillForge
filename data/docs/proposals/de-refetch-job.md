# Proposal: a re-fetch job before a rebuild

Status: **draft, version 2, 29 November 2026; the job was written on 30 November (see the last section but one). Never run against a site.** It fills step 2 of `de-rebuild-after-extraction-change.md`.
It includes AI's decisions on permanent and temporary failures (Zaid, relayed on 29 November). Where it says **DE's reading**, Zaid did not say it.
Read from the code: `skillforge_data/crawler/` (`fetcher.py`, `run.py`, `robots.py`, `ratelimit.py`) and `pipeline/process.py`.

## Rules recorded on 5 and 7 December 2026

Where a row, a reading or a question further down says otherwise, these rules count (and rules 5 to 7 where they differ from 1 to 4). "The fetcher's results" and the older readings were not rewritten.

1. **`robots.txt` answers (Zaid).** 401 or 403 is **permanent**. Not available for another reason (**429, over 512 KB, redirect problems**) is **temporary**, like a 5xx or a
   timeout. This settles the `robots.txt` rows of "The fetcher's results" and the `robots.txt` part of questions 1 and 2. **Still open:** a deny-listed host; 401, 403 or 451
   on the page itself; `too_large` pages.
2. **"A whole site"** (agreed with Zaid, 30 Nov, his review of PR #52). The rule applies only to a host with **3 or more pages that needed a re-fetch**. A host with fewer follows the rules of a single page. This replaces
   DE's reading that a host with one such page stops the switch by itself. **Still open (question 6):** whether permanent failures count towards a failed site.

3. **The 5% (Zaid, 5 December, his answer on the decisions).** Of the pages that needed a re-fetch in this rebuild. Numerator: **only temporary failures after the 3 attempts**; permanent ones are not counted.
4. **A host with 3 or more such pages (Zaid, 5 December, his answer on the decisions; the 3-page limit was already in his review of PR #52, 30 November).** Failing **temporarily**, or **all 404 or 410**: stop, report, delete nothing. **`robots.txt` forbids the
   whole site:** remove, and write it in the report. **Still open:** a mix of the three, and whether 401 or 403 on `robots.txt` counts as forbidding the site.

**Zaid, review of PR #82, 7 December:**

5. **One page.** 404 and 410: permanent, removed. 401 and 403 on the page itself: permanent for that page. A temporary failure gets 3 attempts within 24 hours.
6. **The switch stops in four cases only.** For a host with 3 or more pages that needed a re-fetch, when **all** of them (1) failed temporarily, (2) answered 404 or 410
   (nothing removed: the site may have moved), or (3) answered 401 or 403 (nothing removed: the crawler may be blocked). And (4) when the temporary failures are
   more than 5% of the pages that needed a re-fetch in the run. A host with fewer than 3 follows rule 5 only. **A mixed host does not stop the switch.**
7. **`robots.txt` first.** 401 or 403 for a host's `robots.txt` forbids the whole site: its pages are removed, and the report says why. A 5xx, a timeout or 429 on
   `robots.txt` is temporary. Pages that `robots.txt` removes are **left out of the counts of rule 6**. A case the rules do not cover is not guessed: it is
   listed as open in the report.

**Zaid's answer on `robots.txt` rules (recorded 8 December):**

8. **A rule that disallows a page** counts like 401 or 403 on the page: removed for good, with the reason. **A rule that disallows the whole site:** the whole
   site is removed and recorded. Pages that `robots.txt` removes are not in the base of the 5%.

`skillforge_data/refetch.py` applies rules 1 and 3 to 8. **How the code reads what is not spelled out (to confirm):**
- the "whole site" is disallowed when our group has `Disallow: /` (or `*`, `/*`) and **no `Allow` rule**. With any `Allow`, each page is judged alone;
- `removed_sites` records the host, but the job lists only the pages that needed a re-fetch: the rebuild has to drop the host's other pages itself;
- a disallowed page never stops the switch and is not part of the counts of rule 6;
- after a redirect, a closed site is reported under the host that closed it.

**Open, listed in `report.open_cases` and left to a person:** a host whose 3 or more pages all failed in a way no rule covers (451, `too_large`, redirect
problems of the page, a deny-listed host): the switch is not stopped for it and nothing is removed; a host that refuses its `robots.txt` after some of its
pages already worked.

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
4. Anything else: classify it as permanent or temporary and record it (below).

Each run is a `crawl_runs` row, so the identified user agent, the counters and the errors are kept like any crawl.

**Which URL to request (open).** The database keeps only the canonical URL (`sources.url`). AI's `extraction.md` says to fetch the **original** URL and not the canonical one, because some servers answer 404 without the trailing slash. Asking for the canonical URL could therefore drop a page that exists. The originals are in the lists that were crawled (AI's `crawl_list()`): map them with `normalise_url(original) == sources.url`. For a URL with no original found, a 404 should not be trusted.

**Content can differ by bytes only.** A page with a timestamp or a token in its HTML gives a new hash on every fetch and becomes a new version. That is what a normal crawl does too.

## Permanent or temporary (AI's decision)

| Kind | What Zaid named | What happens |
|---|---|---|
| **permanent** | HTTP 404, HTTP 410, `robots.txt` **forbids** the page | the page is removed (it is not in the rebuilt set) |
| **temporary** | timeout, 5xx, 429, `robots.txt` **cannot be reached** (5xx or timeout) | **3 attempts within 24 hours** |

**The stop rule.** After the 3 attempts, the switch **stops and the case goes to Zaid** in the four cases of rule 6 above.

**When neither is true (AI's decision, 30 November):** the still failing pages are **removed from the live index at the swap**, and their v1 does not stay, because search must not return v1 and v2 together. Their URLs stay on the re-fetch list and they come back as v2 at the first re-crawl (DE-09 schedule). v1 is kept 7 days for rollback only. The rebuild report records how many. What the code needs before they really come back: "Pages removed at the swap" in `de-rebuild-after-extraction-change.md`.

**DE's reading, to confirm:**
- one attempt = one `fetch()` call. It already retries 3 times inside (below), so a page with 5xx can get 12 requests in a day;
- the attempts are **more than 10 minutes apart**, because an unreachable `robots.txt` is remembered for 10 minutes;
- a "site" is one host.

## The fetcher's results

`Outcome` in `fetcher.py` is one of `ok`, `not_modified`, `blocked`, `too_large`, `failed`. **It has no permanent / temporary field.**

| Outcome | When the code gives it | Kind |
|---|---|---|
| `ok` | HTTP 200 within the size limit | stored (steps 2 and 3). If the pipeline then fails, it blocks the switch (DE's reading) |
| `not_modified` | HTTP 304 | cannot happen without validators; if it does, it blocks the switch (DE's reading) |
| `blocked`, rule | a `robots.txt` rule forbids the URL | **permanent** |
| `blocked`, "robots.txt unavailable" with 5xx or a timeout | the rules cannot be reached | **temporary** |
| `blocked`, "robots.txt refused (401/403)" | the site refuses its rules; the crawler treats the origin as disallowed | **permanent (DE's reading, to confirm)** |
| `blocked`, deny-list | the host is on our list | **permanent (DE's reading, to confirm)** |
| `blocked`, "robots.txt unavailable", any other cause | 429 or another status, over 512 KB, redirect problems | **open**; DE proposes temporary |
| `failed`, HTTP 404 or 410 | the page is gone | **permanent** |
| `failed`, timeout or network error, 429, 5xx | after the retries, or `Retry-After` above `max_wait` | **temporary** |
| `failed`, 401, 403, 451 or another status on the page; redirect without a target or more than 5 | | **open** |
| `too_large` | over `max_bytes` (20 MB) | **open** |

A redirect to another page (for example the home page for a removed article) ends as `ok` with other content: it becomes a new version of this source. The report should list pages whose final URL differs from the requested one.

## Telling "robots forbids" from "robots cannot be reached"

**Changed on 30 November 2026** (`crawler/fetcher.py` and `robots.py`; option 2 of the earlier draft). Both are still `outcome = "blocked"`, and
`FetchResult` now says why in fields. The job reads `cause`, never the text of `error`.

| `robots.txt` answer | `cause` | `cause_detail` | `robots_allowed` | Remembered for |
|---|---|---|---|---|
| 200, a rule forbids the URL | `robots_disallowed` | `site` when the rules close the whole site, else - | `False` | 24 h |
| 401 or 403 | `robots_refused` | `401`, `403` | `False` | 24 h |
| another status, for example 503 or 429 | `robots_unreachable` | the status | `None` | 10 min |
| timeout, network error | `robots_unreachable` | `timeout`, `network error` | `None` | 10 min |
| redirect problems | `robots_unreachable` | `redirect loop`, `too many redirects`, `bad redirect`, `redirect to a denied host` | `None` | 10 min |
| 200 but over 512 KB | `robots_unreachable` | `too large` | `None` | 10 min |

A `404` or `410` on `robots.txt` means "no rules": the page is fetched.

For the page itself `cause` is one of `timeout`, `network`, `http_status` (read `http_status`), `redirect_loop`, `too_many_redirects`,
`bad_redirect`, `too_large`, `denylist`, `proxy_denied` (12 December: the egress proxy refused; the job reads it as **undecided**, nobody decided), `bad_url`. `robots_allowed` is about the last hop that was checked, and `http_status` is never left over
from an earlier hop.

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

Per URL: group (visible, rejected, duplicate), outcome, HTTP status, reason text, permanent or temporary, final URL, same or changed content, attempts with their times. Per host: pages that needed a re-fetch and pages that failed. In total: the number that needed a re-fetch, the permanent removals with their URLs, the temporary failures as a count and as a percentage of that number, and whether the stop rule fired.

## What is built (30 November 2026, `skillforge_data/refetch.py`)

`run_refetch()` does one round; the caller keeps the returned state (JSON) and calls it again. **No swap, no schema change, no removal:** permanent
failures are only listed. There is no command line and no scheduler.

- `dry_run=True` is the default: nothing is written to the database or to storage. **The pages are still requested.**
- Same content: the raw page is stored and recorded. Other content: handed to the pipeline the caller gives (it must be the old AI code).
- Permanent (404, 410, 401, 403, and what `robots.txt` forbids), temporary (3 attempts, at least 10 minutes apart), and **undecided** for the rest (451,
  `too_large`, redirect problems of the page, the deny-list: listed, not removed, not retried).
- **A URL on the deny-list of removed URLs:** the state, the report and `crawl_runs.error` keep `(removed URL)` and the host, never the URL. Since 10
  December the job reads the list itself, once at its start (`SKILLFORGE_DENY_LIST` or `config.deny_list_file`), asks no removed URL, and **does not run
  without the list**.
- The report: counts and URLs per result, the temporary percentage, `failed_sites` with the reason, `held` (answered as gone or refused, but not to be
  removed), `removed_sites` with the reason, `open_cases`, `stop_rule`, redirected pages, and warnings (for example a 404 on a canonical URL with no
  original, or attempts spread over more than 24 hours).
- Rejected pages and duplicates are in the counts (**DE's reading, to confirm**).
- Only `web_page` sources are taken, not SKILL.md or repository files. A raw object that still exists is not copied by this job.

**Not built, and needed first:** the original URLs (a map the caller must give), copying the raw pages that still exist, storage in production,
where the job runs so that it shares the rate limit with the crawler, and a first run on real data.

## Questions to decide

Answered on 29 November: an unreachable `robots.txt` is temporary, not a forbidding rule; how long a temporary failure is retried and when it stops the switch.

1. **AI (Zaid)** (`robots.txt` answered by rules 1 and 7; a deny-listed host is open): are "`robots.txt` refused (401/403)" and a deny-listed host permanent, as DE reads it?
2. **AI (Zaid)** (answered by rules 1 and 5, except 451): is HTTP 401, 403 or 451 on the page itself permanent or temporary? And `robots.txt` answered with 429 or another status, too large, or a redirect loop?
3. **AI (Zaid):** `too_large`: permanent, temporary, or keep blocking the switch?
4. ~~Temporary failures at 5% or less with no whole site failed: does the switch go ahead?~~ **Answered, 30 November:** yes, those pages leave search at the swap and come back at the first re-crawl.
5. **AI (Zaid)** (partly answered by rule 3; rejected pages and duplicates are still open): is the 5% base only the pages really re-fetched (raw gone), or every page of `needs_refetch`, which includes raw that is copied? Are rejected pages and duplicates in it?
6. ~~**AI (Zaid):**~~ **Answered by rules 2, 4 and 6:** what is "a whole site", and do permanent failures count towards it?
7. **AI (Zaid):** where do the original URLs come from? Should DE store the original URL from now on (a column: **Backend** too)?
8. **AI (Zaid):** a redirect to a different page: accept it as the new content, or treat the old page as gone?
9. **DevOps:** where the job runs, so that it shares the rate limit with the crawler or never runs beside it; where the copied raw objects live and when they are deleted.
