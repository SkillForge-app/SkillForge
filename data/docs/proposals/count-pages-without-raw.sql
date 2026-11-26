-- Read only. How many pages visible in search now need a re-fetch before the rebuild, because they would have no raw HTML
-- (decision D1 of de-rebuild-after-extraction-change.md). Needing a re-fetch does NOT mean leaving search: only a page that
-- then cannot be fetched (404 or blocked) leaves it, and that number is only known after the re-fetch.
-- Rejected pages are re-fetched too (D3) but are not visible, so they are not in these numbers.
-- It changes nothing: one SELECT in a READ ONLY transaction.
--
-- Run it (from the repo root, PowerShell, the local container running):
--   Get-Content -Raw data/docs/proposals/count-pages-without-raw.sql | docker exec -i skillforge-postgres psql -U skillforge -d skillforge -v ON_ERROR_STOP=1
--
-- as_of: the date to count for. now() = today. For the planned rebuild date, replace now() in the first CTE with
-- for example timestamptz '2027-01-15 00:00+00': raw pages that are still there today may be too old by then.
--
-- visible          documents that knowledge_chunks shows now (current, accepted, not a duplicate, active config and version)
-- raw_deleted      the expiry (or repair) job already removed the raw page (raw_deleted_at is set)
-- raw_never_stored no raw key and no deletion time: processed without object storage
-- raw_over_30_days a raw key is still there, but 30 days or more have passed since the first upload: due for deletion
-- needs_refetch    the three above together: visible pages that need a re-fetch before the rebuild
-- raw_usable       the rest
--
-- LIMITS. The database does not record the first upload (the job uses the object's LastModified in object storage).
-- Used here instead: the oldest documents.created_at among the rows that share the raw_object_key.
--   * It can say "older" than the truth: a raw page that expired and was uploaded again keeps its old row.
--   * It can say "younger" than the truth: the older row that shared the object was deleted by retention.
--   * It does not check that the object exists. Run the storage job (expire and reconcile) first, or compare with a
--     listing of the raw bucket, when an exact number is needed.

BEGIN TRANSACTION READ ONLY;

-- query:begin
WITH params AS (
    SELECT now() AS as_of
),
first_upload AS (
    SELECT raw_object_key, min(created_at) AS uploaded_at
    FROM knowledge.documents
    WHERE raw_object_key IS NOT NULL
    GROUP BY raw_object_key
),
visible AS (                                  -- one row per visible document, with its visible chunk count
    SELECT rc.document_id, count(*) AS chunks
    FROM knowledge.retrievable_chunks rc
    JOIN knowledge.embeddings e ON e.chunk_id = rc.chunk_uuid
    JOIN knowledge.active_config ac ON ac.embedding_version = e.embedding_version
    GROUP BY rc.document_id
),
classified AS (
    SELECT v.chunks,
           CASE
               WHEN d.raw_object_key IS NULL AND d.raw_deleted_at IS NOT NULL THEN 'raw_deleted'
               WHEN d.raw_object_key IS NULL THEN 'raw_never_stored'
               WHEN f.uploaded_at <= p.as_of - interval '30 days' THEN 'raw_over_30_days'
               ELSE 'raw_usable'
           END AS raw_state
    FROM visible v
    JOIN knowledge.documents d ON d.id = v.document_id
    LEFT JOIN first_upload f ON f.raw_object_key = d.raw_object_key
    CROSS JOIN params p
)
SELECT (SELECT as_of FROM params)                                       AS as_of,
       count(*)                                                         AS visible,
       count(*) FILTER (WHERE raw_state = 'raw_deleted')                AS raw_deleted,
       count(*) FILTER (WHERE raw_state = 'raw_never_stored')           AS raw_never_stored,
       count(*) FILTER (WHERE raw_state = 'raw_over_30_days')           AS raw_over_30_days,
       count(*) FILTER (WHERE raw_state <> 'raw_usable')                AS needs_refetch,
       count(*) FILTER (WHERE raw_state = 'raw_usable')                 AS raw_usable,
       round(100.0 * count(*) FILTER (WHERE raw_state <> 'raw_usable') / NULLIF(count(*), 0), 1) AS needs_refetch_pct,
       COALESCE(sum(chunks), 0)                                         AS visible_chunks,
       COALESCE(sum(chunks) FILTER (WHERE raw_state <> 'raw_usable'), 0) AS needs_refetch_chunks
FROM classified;
-- query:end

ROLLBACK;
