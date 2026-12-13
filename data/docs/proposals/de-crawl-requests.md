# Proposal: the table `knowledge.crawl_requests` (URLs from AI's design run to the crawler)

Status: **draft, version 1, 13 December 2026.** Asked by Zaid (13 December). **Nothing is applied and the SQL below has not been run on PostgreSQL.**
It changes no file in `data/db/` (`schema-draft.sql` is not touched). Applying it is Backend's migration; Backend must approve.

## What it is for

Today the crawler is **given** URLs (`Crawler.run(urls, ...)`); finding them is AI's (`crawl_list()`). To connect the two without a shared file, AI's worker writes
the URLs that `crawl_list()` returned, inside a design run, into one table, and the crawler reads them and marks what became of each. The table holds the **queue
and its outcome only**: no page text, no result of the crawl (that stays in `sources`, `documents`, `crawl_runs`).

## What is proposed

- **One row per URL asked for.** The URL is the one **after `normalise_url()`** (AI's canonical form), written by AI. The database cannot check that: see question 2.
- **`url_hash`** = sha256 (hex) of the stored URL, a generated column. It is the **same value as a line of the deny-list file** (a sha256 of the canonical URL), so
  a removed URL is found by comparing hashes, and the table needs no copy of the deny-list.
- **Columns:** `id`; `url`; `url_hash`; `design_run_id` (AI's id of the design run that asked, **text**: its form is question 1); `label` (the label of
  `crawl_list()`, which the crawler reads as the licence hint, as today); `priority` (smallint, default 0, higher first; **optional**: drop it if nobody sets it);
  `status`: `queued`, `claimed`, `done`, `failed`, `denied`; `requested_at`; `claimed_at`; `finished_at`; `crawl_run_id` (the run that took it, `NULL` while queued);
  `attempts`; `error` (a short cause such as the fetcher's `cause`, never page text).
- **No duplicates while a request is open:** one row per URL with status `queued` or `claimed` (a partial unique index). A second request for a URL that is
  already open is **dropped silently**, so AI inserts with `ON CONFLICT DO NOTHING`. After the first one is finished, the URL may be asked for again (new row).
- **Claiming without two crawlers taking the same row:** the function `claim_crawl_requests()` selects the next queued rows with `FOR UPDATE SKIP LOCKED` and marks
  them `claimed` in the same statement, so two crawlers at once get different rows (a row locked by the other is skipped, not waited for).
- **The deny-list is applied before the claim, in the same function:** the crawler passes the hashes of the deny-list it loaded (`SKILLFORGE_DENY_LIST`); queued rows with
  one of those hashes become `denied` (no crawl run, never fetched) **before** any row is claimed. The fetcher still checks the list for every URL, as today:
  the table's check is a second line, and it also keeps a removed URL out of the queue's count.
- **Rights:**
  - **AI's worker writes only:** `INSERT` of `url`, `design_run_id`, `label`, `priority`. No `SELECT`, no `UPDATE`, no `DELETE`. (`status`, the times and the rest take their defaults.)
  - **The crawler reads and marks the state only:** `SELECT`, and `UPDATE` of `status`, `claimed_at`, `finished_at`, `crawl_run_id`, `attempts`, `error`. It cannot change `url`, `label`,
    `design_run_id` or delete a row, and the column grant means it cannot rewrite what was asked.
  - Nobody else. The role names are proposals: `skillforge_crawler` is the one in `de-crawler-role.md` (on another branch); the AI worker's role name is **question 3**.
- **Retention:** a request that finished (`done`, `failed`, `denied`) is deleted **90 days** after `finished_at`, by `purge_crawl_requests()` (the number is DE's guess: question 5).
  A request still `queued` after **30 days** becomes `failed` (`error = 'expired in the queue'`), then follows the same 90 days. A request `claimed` for more than **6 hours** (the crawler died) goes back to
  `queued` with `release_stale_crawl_requests()`, so it is not lost; `attempts` shows how many times it was taken. Both functions are for the retention job's role (question 4).
- **Format of the deny-list file:** it may later accept lines of the form `host:` (a whole site). **Not now** (Zaid). When it does, `claim_crawl_requests()` would need the host of each row
  (a `host` column), so that is a later change to this table, not part of version 1.

## Proposed SQL

```sql
CREATE TABLE knowledge.crawl_requests (
    id             uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    url            text        NOT NULL CHECK (btrim(url) <> '' AND char_length(url) <= 2048),
    url_hash       text        GENERATED ALWAYS AS (encode(sha256(convert_to(url, 'UTF8')), 'hex')) STORED,
    design_run_id  text        NOT NULL CHECK (btrim(design_run_id) <> ''),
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
    CHECK (status <> 'queued'  OR (claimed_at IS NULL AND finished_at IS NULL AND crawl_run_id IS NULL)),
    CHECK (status <> 'claimed' OR (claimed_at IS NOT NULL AND finished_at IS NULL)),
    CHECK (status NOT IN ('done', 'failed', 'denied') OR finished_at IS NOT NULL)
);
-- One open request per URL (the second is dropped by ON CONFLICT DO NOTHING).
CREATE UNIQUE INDEX crawl_requests_one_open_per_url ON knowledge.crawl_requests (url) WHERE status IN ('queued', 'claimed');
-- The claim reads the queue in this order.
CREATE INDEX crawl_requests_queue_idx ON knowledge.crawl_requests (priority DESC, requested_at, id) WHERE status = 'queued';
CREATE INDEX crawl_requests_url_hash_idx ON knowledge.crawl_requests (url_hash) WHERE status = 'queued';
CREATE INDEX crawl_requests_finished_idx ON knowledge.crawl_requests (finished_at) WHERE finished_at IS NOT NULL;

-- The crawler's claim. The deny-list comes first: a removed URL is marked `denied` and is never claimed.
CREATE FUNCTION knowledge.claim_crawl_requests(p_crawl_run uuid, p_limit integer, p_denied_hashes text[] DEFAULT '{}')
RETURNS TABLE (request_id uuid, request_url text, request_label text) LANGUAGE plpgsql AS $$
BEGIN
    IF p_limit IS NULL OR p_limit < 1 THEN
        RAISE EXCEPTION 'p_limit must be at least 1';
    END IF;
    UPDATE knowledge.crawl_requests r SET status = 'denied', finished_at = now(), error = 'on the deny-list'
     WHERE r.status = 'queued' AND r.url_hash = ANY (p_denied_hashes);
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

-- A claim whose crawler died goes back to the queue.
CREATE FUNCTION knowledge.release_stale_crawl_requests(p_older_than interval DEFAULT interval '6 hours') RETURNS integer
LANGUAGE sql AS $$
    WITH released AS (
        UPDATE knowledge.crawl_requests SET status = 'queued', claimed_at = NULL, crawl_run_id = NULL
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
REVOKE EXECUTE ON FUNCTION knowledge.claim_crawl_requests(uuid, integer, text[]), knowledge.release_stale_crawl_requests(interval),
    knowledge.purge_crawl_requests(timestamptz) FROM PUBLIC;

-- The roles are Backend's to create (the names are proposals). AI writes only; the crawler reads and marks the state only.
GRANT USAGE ON SCHEMA knowledge TO skillforge_ai_worker, skillforge_crawler;
GRANT INSERT (url, design_run_id, label, priority) ON knowledge.crawl_requests TO skillforge_ai_worker;
GRANT SELECT ON knowledge.crawl_requests TO skillforge_crawler;
GRANT UPDATE (status, claimed_at, finished_at, crawl_run_id, attempts, error) ON knowledge.crawl_requests TO skillforge_crawler;
GRANT EXECUTE ON FUNCTION knowledge.claim_crawl_requests(uuid, integer, text[]), knowledge.release_stale_crawl_requests(interval)
    TO skillforge_crawler;
-- purge_crawl_requests(): granted to the retention job's role, which does not exist yet (question 4).
```

## Reading notes

- `claim_crawl_requests()` runs with the **crawler's** rights, so the grants above are what it needs: `SELECT` and the column `UPDATE`. It is not `SECURITY DEFINER`.
- The deny-list step and the claim are **one call, one transaction**: a crash between them leaves nothing half-done.
- The crawler marks the end of a request itself: `UPDATE ... SET status = 'done', finished_at = now() WHERE id = ...` (or `failed`, with `error`). Writing that call in
  `skillforge_data/crawler/` is **not done**: this is the table only.
- A URL that was removed **after** it was claimed is stopped by the fetcher's own deny-list check, as today; the request then ends `failed` or `denied` by the crawler's
  choice (open: question 6).

## Not tried

- **Nothing here was run on PostgreSQL.** Not known: that the SQL applies, that `ON CONFLICT DO NOTHING` works for a role with only `INSERT` on four columns, that the
  column grants are enough for the function, that two sessions claiming at once get different rows. These need a test of two sessions (like the one of the quarantine
  proposal); **not written.**
- The size of the hash list passed to the claim (thousands of hashes in one array is fine for PostgreSQL; a very large list is not tried).
- Anything about the real AI worker: it does not write to this table yet.

## Open questions

**For Zaid (AI):**
1. `design_run_id`: what is it, and what form (a uuid, a string, a path)? The column is `text` until you say. Does a design run need to find **its** requests later? (a second request for a URL already open is dropped, so
   the second run would not have a row of its own.)
2. Is the URL you write **already** `normalise_url()`'s output? The database only stores it; if it is not, the hash will not match the deny-list.
3. The name of the worker's database role (`skillforge_ai_worker` here). Does it already exist?
7. Do you need to **read back** the status of what you asked for (done or denied)? Today it cannot: no `SELECT`. A view with only `url`, `status` and `finished_at` could be the answer; not proposed until you ask.

**For Backend:**
4. Who creates the roles, and which role runs `purge_crawl_requests()` and the daily retention with the other jobs? The migration is yours, and the owner of the table.
5. Is 90 days after finishing and 30 days in the queue right for you? (DE's guess; nothing says otherwise.) `crawl_runs` has no retention rule in `schema-draft.sql`: if its rows are deleted,
   `crawl_run_id` becomes `NULL` (`ON DELETE SET NULL`).

**For Zaid and Backend:**
6. A request whose URL was removed while it was claimed: `failed` or `denied`? (DE would use `denied`.)
8. `priority`: does anything set it? If not, drop the column.

**For DevOps:** the crawler's role must be allowed these grants in `db-init.sh` (`SELECT` and a column `UPDATE` on this one table, `EXECUTE` on two functions).
