# Proposal: the table `knowledge.crawl_requests` (URLs from AI's design run to the crawler)

Status: **draft, version 2, 15 December 2026** (version 1: 13 December). Asked by Zaid (13 December); **Zaid's answers of 15 December are in this version** (next section).
**Nothing is applied.** It changes no file in `data/db/` (`schema-draft.sql` is not touched). Applying it is Backend's migration; Backend must approve.

## Zaid's answers of 15 December 2026

| Question of version 1 | Answer | Effect on this version |
|---|---|---|
| `design_run_id`: what is it? | **The same type as `design_runs.id`** in `backend/app/db/models.py`. Read on `origin/Backend` (`class DesignRun`, `__tablename__ = "design_runs"`): `id` is `Mapped[UUID]`, `PGUUID(as_uuid=True)`, primary key, `server_default gen_random_uuid()`, so **`uuid`**. (The file is not on `main` yet.) **Abdo confirmed, 17 December.** | `design_run_id uuid NOT NULL`. **No foreign key**: `design_runs` belongs to Backend (another owner, the `public` schema by the model's default), and a request must survive a deleted run. |
| The URL: canonical or original? | **The worker writes the fetch URL exactly as `crawl_list()` returns it: the original, not the canonical one** (AI's `extraction.md`: "fetch the original, store the canonical one"). The normalisation for the duplicates and for the deny-list is **ours (DE)**. | The design changed: see "How duplicates are stopped". `url` is the original; the canonical form is made by the crawler. |
| The role | **`skillforge_ai_worker`**, created by DevOps. **`INSERT` only** (with `ON CONFLICT DO NOTHING`), **no `SELECT`**. It does not need to read the status in version 1. | The grants below; the question about reading the status is closed for version 1. |
| A request removed from the deny-list while it is in the queue | **`denied`** (Zaid agreed). | The settle function marks it `denied`. |

**Still open, with Abdo (Backend):** who creates the other roles, who runs the purge, and the durations (the 30 days in the queue, the 90 days after the end, the 6 hours of a claim). `design_run_id` is confirmed (Abdo, 17 December).

## What it is for

Today the crawler is **given** URLs (`Crawler.run(urls, ...)`); finding them is AI's (`crawl_list()`). To connect the two without a shared file, AI's worker writes
the URLs that `crawl_list()` returned, inside a design run, into one table, and the crawler reads them and marks what became of each. The table holds the **queue
and its outcome only**: no page text, no result of the crawl (that stays in `sources`, `documents`, `crawl_runs`).

## What is proposed

- **One row per URL asked for, as the worker wrote it.** `url` is the **fetch URL**, the original: the crawler fetches **this** one (AI: "don't fetch the canonical URL").
- **The canonical form is made by the crawler, when it takes the row.** `normalised_url` and `url_hash` are empty while the request is `queued`. The crawler (Python, AI's `normalise_url()`)
  sends the canonical URL to `settle_crawl_request()`, which stores it and its sha256 (`url_hash`: **the same value as a line of the deny-list file**, a sha256 of the canonical URL).
- **Columns:** `id`; `url`; `normalised_url`; `url_hash`; `design_run_id` (uuid); `label` (the label of `crawl_list()`, the licence hint, as today); `priority` (smallint, default 0, higher first; **optional**: drop it if nobody sets it);
  `status`: `queued`, `claimed`, `done`, `failed`, `denied`; `requested_at`; `claimed_at`; `finished_at`; `crawl_run_id` (the run that took it); `attempts`; `error` (a short cause, never page text).

### How duplicates are stopped (the choice, and why)

The database cannot make the canonical URL (it is AI's Python function), and the worker does not send it. So the stopping is in **three places**, from the cheapest:

1. **The same spelling twice, while a request is open: a unique index on `url` as written** (`queued` or `claimed`). The worker inserts with `ON CONFLICT DO NOTHING`, so a second request for the exact same string is dropped. This needs no function and no right to read.
2. **A different spelling of the same page** (`https://Example.org/a/` and `https://example.org/a`): they are two rows, because the database sees two strings. **When the crawler settles a row**, it passes the canonical URL, and `settle_crawl_request()` stops the second: a **unique index on `normalised_url` for `claimed` rows** means two claimed requests cannot name the same page; the second ends `done` with the error `same page as another request`.
3. **A page fetched recently:** the same function looks in `sources` and `documents` for the canonical URL with a current document fetched in the last 7 days (a parameter), and ends the request `done` with the error `fetched recently`, without a fetch. (The DE-09 freshness rule is the same idea; the number is a guess: it is open with Abdo.)

*Why this and not "the worker sends the canonical URL":* AI's rule is to fetch the original, and some servers answer 404 for the canonical spelling; the request has to keep the original. *Why not normalise in SQL:* a copy of AI's rule in SQL would drift from it.
The cost: **two spellings of one page can both wait in the queue**; only the settling (before the fetch) removes the second. This is acceptable because nothing is fetched twice.

- **The deny-list is applied before the fetch, at the settling:** the crawler passes the hashes of the deny-list it loaded (`SKILLFORGE_DENY_LIST`). A request whose canonical hash is in the list becomes `denied` (never fetched). This is also what happens to **a request that was queued when its URL was removed** (`denied`: Zaid, 15 December). The fetcher still checks the list for every URL, as today.
- **Claiming without two crawlers taking the same row:** `claim_crawl_requests()` selects the next queued rows with `FOR UPDATE SKIP LOCKED` and marks them `claimed` in one statement, so two crawlers at once get different rows (a row locked by the other is skipped, not waited for).
- **Rights:**
  - **AI's worker (`skillforge_ai_worker`) writes only:** `INSERT` of `url`, `design_run_id`, `label`, `priority`. **No `SELECT`**, no `UPDATE`, no `DELETE`. It uses `INSERT ... ON CONFLICT DO NOTHING` with no conflict target.
  - **The crawler (`skillforge_crawler`) reads and marks the state only:** `SELECT`, and `UPDATE` of `normalised_url`, `url_hash`, `status`, `claimed_at`, `finished_at`, `crawl_run_id`, `attempts`, `error`. It cannot change `url`, `label` or `design_run_id`, or delete a row. It also needs `SELECT` on `sources` and `documents` (it has it: DML on `knowledge`).
  - Nobody else. `skillforge_crawler` is the role of `de-crawler-role.md` (on another branch).
- **Retention:** a request that finished (`done`, `failed`, `denied`) is deleted **90 days** after `finished_at`, by `purge_crawl_requests()`. A request still `queued` after **30 days** becomes `failed` (`expired in the queue`), then follows the same 90 days. A request `claimed` for more than **6 hours** (the crawler died) goes back to `queued` with `release_stale_crawl_requests()`, so it is not lost. The numbers are DE's guess (open with Abdo); the retention job's role does not exist yet.
- **Format of the deny-list file:** it may later accept lines of the form `host:` (a whole site). **Not now** (Zaid). When it does, the settling would need the host of each row, so that is a later change to this table, not part of this version.

## Proposed SQL

```sql
CREATE TABLE knowledge.crawl_requests (
    id             uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    url            text        NOT NULL CHECK (char_length(url) <= 2048 AND url ~ '^https?://[^ ]+$'),   -- the fetch URL, as crawl_list() returns it
    normalised_url text,                                  -- set by the crawler when it settles the row (AI's normalise_url)
    url_hash       text        CHECK (url_hash IS NULL OR url_hash ~ '^[0-9a-f]{64}$'),
    design_run_id  uuid        NOT NULL,                  -- the type of backend design_runs.id; no foreign key: Backend's table
    label          text,
    priority       smallint    NOT NULL DEFAULT 0,
    status         text        NOT NULL DEFAULT 'queued'
                   CHECK (status IN ('queued', 'claimed', 'done', 'failed', 'denied')),
    requested_at   timestamptz NOT NULL DEFAULT now(),
    claimed_at     timestamptz,
    finished_at    timestamptz,
    crawl_run_id   uuid        REFERENCES knowledge.crawl_runs (id) ON DELETE SET NULL,
    attempts       integer     NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    error          text        CHECK (error IS NULL OR char_length(error) <= 200),
    CHECK ((normalised_url IS NULL) = (url_hash IS NULL)),
    CHECK (status <> 'queued'  OR (claimed_at IS NULL AND finished_at IS NULL AND crawl_run_id IS NULL AND normalised_url IS NULL)),
    CHECK (status <> 'claimed' OR (claimed_at IS NOT NULL AND finished_at IS NULL)),
    CHECK (status NOT IN ('done', 'failed', 'denied') OR finished_at IS NOT NULL)
);
-- (1) One open request per spelling of a URL (the second is dropped by ON CONFLICT DO NOTHING).
CREATE UNIQUE INDEX crawl_requests_one_open_per_url ON knowledge.crawl_requests (url) WHERE status IN ('queued', 'claimed');
-- (2) Two claimed requests cannot name the same page (the canonical URL).
CREATE UNIQUE INDEX crawl_requests_one_claim_per_page ON knowledge.crawl_requests (normalised_url) WHERE status = 'claimed';
-- The claim reads the queue in this order.
CREATE INDEX crawl_requests_queue_idx ON knowledge.crawl_requests (priority DESC, requested_at, id) WHERE status = 'queued';
CREATE INDEX crawl_requests_finished_idx ON knowledge.crawl_requests (finished_at) WHERE finished_at IS NOT NULL;

-- The crawler's claim: the next queued rows, each given to one crawler only.
CREATE FUNCTION knowledge.claim_crawl_requests(p_crawl_run uuid, p_limit integer)
RETURNS TABLE (request_id uuid, request_url text, request_label text) LANGUAGE plpgsql AS $$
BEGIN
    IF p_limit IS NULL OR p_limit < 1 THEN
        RAISE EXCEPTION 'p_limit must be at least 1';
    END IF;
    RETURN QUERY
    WITH next AS (
        SELECT q.id FROM knowledge.crawl_requests q
         WHERE q.status = 'queued'
         ORDER BY q.priority DESC, q.requested_at, q.id
         LIMIT p_limit
         FOR UPDATE SKIP LOCKED
    )
    UPDATE knowledge.crawl_requests r
       SET status = 'claimed', claimed_at = now(), crawl_run_id = p_crawl_run, attempts = r.attempts + 1
      FROM next
     WHERE r.id = next.id
    RETURNING r.id, r.url, r.label;
END
$$;

-- Before the fetch, for one claimed row. The crawler passes the canonical URL (AI's normalise_url) and the hashes of the deny-list.
-- Returns what to do: 'fetch', or 'denied', 'recent', 'duplicate' (the row is then already finished: nothing is fetched).
CREATE FUNCTION knowledge.settle_crawl_request(p_id uuid, p_normalised text, p_denied_hashes text[] DEFAULT '{}',
                                               p_recent interval DEFAULT interval '7 days') RETURNS text
LANGUAGE plpgsql AS $$
DECLARE
    v_hash text := encode(sha256(convert_to(p_normalised, 'UTF8')), 'hex');
BEGIN
    IF v_hash = ANY (p_denied_hashes) THEN
        UPDATE knowledge.crawl_requests
           SET normalised_url = p_normalised, url_hash = v_hash, status = 'denied', finished_at = now(), error = 'on the deny-list'
         WHERE id = p_id AND status = 'claimed';
        RETURN CASE WHEN FOUND THEN 'denied' ELSE 'not claimed' END;
    END IF;
    IF EXISTS (SELECT 1 FROM knowledge.sources s JOIN knowledge.documents d ON d.source_id = s.id
                WHERE s.url = p_normalised AND d.is_current AND d.fetched_at > now() - p_recent) THEN
        UPDATE knowledge.crawl_requests
           SET normalised_url = p_normalised, url_hash = v_hash, status = 'done', finished_at = now(), error = 'fetched recently'
         WHERE id = p_id AND status = 'claimed';
        RETURN CASE WHEN FOUND THEN 'recent' ELSE 'not claimed' END;
    END IF;
    BEGIN
        UPDATE knowledge.crawl_requests SET normalised_url = p_normalised, url_hash = v_hash
         WHERE id = p_id AND status = 'claimed';
        RETURN CASE WHEN FOUND THEN 'fetch' ELSE 'not claimed' END;
    EXCEPTION WHEN unique_violation THEN       -- another claimed request already names this page
        UPDATE knowledge.crawl_requests
           SET normalised_url = p_normalised, url_hash = v_hash, status = 'done', finished_at = now(), error = 'same page as another request'
         WHERE id = p_id AND status = 'claimed';
        RETURN 'duplicate';
    END;
END
$$;

-- A claim whose crawler died goes back to the queue.
CREATE FUNCTION knowledge.release_stale_crawl_requests(p_older_than interval DEFAULT interval '6 hours') RETURNS integer
LANGUAGE sql AS $$
    WITH released AS (
        UPDATE knowledge.crawl_requests
           SET status = 'queued', claimed_at = NULL, crawl_run_id = NULL, normalised_url = NULL, url_hash = NULL
         WHERE status = 'claimed' AND claimed_at < now() - p_older_than
        RETURNING 1)
    SELECT count(*)::integer FROM released
$$;

-- Retention: a queued request older than 30 days fails; a finished one is deleted 90 days after it finished. Returns the rows deleted.
CREATE FUNCTION knowledge.purge_crawl_requests(p_now timestamptz DEFAULT now()) RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    v_deleted integer;
BEGIN
    UPDATE knowledge.crawl_requests SET status = 'failed', finished_at = p_now, error = 'expired in the queue'
     WHERE status = 'queued' AND requested_at < p_now - interval '30 days';
    DELETE FROM knowledge.crawl_requests WHERE finished_at IS NOT NULL AND finished_at < p_now - interval '90 days';
    GET DIAGNOSTICS v_deleted = ROW_COUNT;
    RETURN v_deleted;
END
$$;

REVOKE ALL ON knowledge.crawl_requests FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION knowledge.claim_crawl_requests(uuid, integer), knowledge.settle_crawl_request(uuid, text, text[], interval),
    knowledge.release_stale_crawl_requests(interval), knowledge.purge_crawl_requests(timestamptz) FROM PUBLIC;

-- The roles are created by DevOps (Zaid, 15 December). AI writes only; the crawler reads and marks the state only.
GRANT USAGE ON SCHEMA knowledge TO skillforge_ai_worker, skillforge_crawler;
GRANT INSERT (url, design_run_id, label, priority) ON knowledge.crawl_requests TO skillforge_ai_worker;
GRANT SELECT ON knowledge.crawl_requests TO skillforge_crawler;
GRANT UPDATE (normalised_url, url_hash, status, claimed_at, finished_at, crawl_run_id, attempts, error) ON knowledge.crawl_requests TO skillforge_crawler;
GRANT EXECUTE ON FUNCTION knowledge.claim_crawl_requests(uuid, integer), knowledge.settle_crawl_request(uuid, text, text[], interval),
    knowledge.release_stale_crawl_requests(interval) TO skillforge_crawler;
-- purge_crawl_requests(): granted to the retention job's role, which does not exist yet (open with Abdo).
```

## Reading notes

- The functions run with the **crawler's** rights, so the grants above are what they need. They are not `SECURITY DEFINER`. `settle_crawl_request()` reads `sources` and `documents`, which the crawler may read.
- The crawler writes the end of a request itself: `UPDATE ... SET status = 'done', finished_at = now() WHERE id = ...` (or `failed`, with `error`). Writing the calls in `skillforge_data/crawler/` is **not done**: this is the table only.
- A URL removed **after** it was settled is stopped by the fetcher's own deny-list check, as today.

## Tried and not tried

- **Tried:** see `data/tests/test_crawl_requests_sql.py` (the SQL is read from this file): the SQL applies; a role with only `INSERT` on four columns can `INSERT ... ON CONFLICT DO NOTHING` and cannot read; two sessions claiming at once get different rows; a link on the deny-list ends `denied`. **The state of that test run is in the commit message and the report of 15 December.**
- **Not tried:** a very large list of hashes in one call; more than two crawlers; a real crawler (its calls are not written); a role other than the two named.

## Open questions

**For Abdo (Backend):**
1. `design_run_id uuid` (no foreign key) is **confirmed (Abdo, 17 December)**. Who creates the **other roles** (the retention job's), and who runs `purge_crawl_requests()` with the daily retention?
2. The durations: 90 days after the end, 30 days in the queue, 6 hours of a claim, 7 days for "fetched recently". (DE's guess; nothing says otherwise.) `crawl_runs` has no retention rule: if its rows are deleted, `crawl_run_id` becomes `NULL`.
3. `priority`: does anything set it? If not, drop the column.

**For DevOps:** `skillforge_ai_worker` needs `USAGE` on `knowledge` and the column `INSERT` above, nothing else; the crawler's role needs the grants above in `db-init.sh`.
