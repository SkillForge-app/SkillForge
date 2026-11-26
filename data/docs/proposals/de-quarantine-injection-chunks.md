# Proposal: quarantine chunks with a prompt injection

Status: **draft, version 2, 26 November 2026. Nothing is applied.** The SQL was tried on a throwaway database only (see "Tested"). It adds two tables in `knowledge`: **Backend and AI (Zaid) must approve**.

## Who decides what

**DE builds the mechanism; it does not decide what is an injection.**

| Step | Who |
|---|---|
| A stored chunk is removed from search **automatically** when an **AI rule reports severity high** | AI's rule; DE's job applies it |
| **Confirmation** that it is an injection, or that it is a false positive, **within two business days** | AI (Youssef) |
| Keeping, restoring and deleting what was removed | DE, following that review |

## What exists today (read from `db/schema-draft.sql`, `db/knowledge_views.sql`, `db/roles-local.sql` and the pipeline)

- **There is no quarantine table, no flag on a chunk or an embedding, and no column for a review.**
- `documents.screening` (jsonb) keeps AI's findings (rule codes, positions, hashes; no text). The extraction removes flagged sentences **before** chunking, and a page with a high finding is rejected and has no chunks. So quarantine is for chunks **already stored** that a later or better rule flags.
- Both views (`knowledge_chunks`, `retrievable_chunks`) show only current, accepted (`quality_ok`), non-duplicate documents under `active_config`.
- `chunks.content_hash` is the sha256 of the chunk text; it is indexed and the same text has the same hash on every page.
- AI's screen is `screen_text()` in `ai/core/knowledge/injection_guard.py`. **No job runs it over stored chunks.**

### What can be done today without a schema change (an emergency step, not the proposal)

```
UPDATE knowledge.documents SET quality_ok = false, quality_reasons = ARRAY['injection'] WHERE id = '<document id>';
```

Both views stop showing the page at once and its chunks stay in the table. But it takes the **whole page**; the rows are **deleted when the page changes**; a new chunk config **writes a new verdict**; the same text **on another page stays**; and a **duplicate** with that text can take its place later.

## Design

- **Move, not flag.** The chunk rows and their embeddings are copied into `knowledge.chunk_quarantine` and deleted from `chunks`, in one transaction. Matching is by `content_hash`: every page, version and config with that text. No change to `knowledge_views.sql` or the `chunk_config` CHECK.
- **The block and the evidence are separate.** `knowledge.quarantine_blocks` holds the hash, the rule and the review result, **never text**. `chunk_quarantine` holds the text and is deleted later. Deleting the evidence does not let the text back in.
- **A trigger** refuses to insert a blocked chunk. It is a safety net: the whole page then fails to process and keeps its older content, if any (it shows in `crawl_runs.pages_failed`). The pipeline should **skip** such a chunk (DE code, not written).
- **Automatic removal:** a DE job (not written) runs AI's screen over stored chunks and calls `quarantine_content()` for every **high** finding. Which function it calls and when it runs (after each new rule set?): **open (AI)**.

## Review, deletion and the way back

| State of the block | Evidence (text) | Chunk in search | Can it be stored again |
|---|---|---|---|
| `pending` (just removed) | kept up to 30 days | no | no |
| `confirmed` | deleted by the next purge | no | no |
| `false_positive` | restored, or deleted by the next purge | yes, if it could be restored | yes, and the automatic job does not take it again |

- **Purge:** evidence is deleted **after the review, or after 30 days, whichever comes first**. The block stays.
- **Late review:** a chunk with no answer after two business days **stays out of search** and appears in `quarantine_overdue()`. DE does not confirm or release by itself.
- **False positive:** `release_quarantined()` moves the chunk and its embeddings back from `chunk_quarantine` to `chunks`, with the same ids. It restores only into a document that is **still current**, and never over a chunk that took its place. If it returns 0 (the page changed, or the evidence was purged), the block is still lifted and the page must be **fetched again**.

## Proposed SQL

```sql
CREATE TABLE knowledge.quarantine_blocks (
    content_hash   text        PRIMARY KEY CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    rule           text        NOT NULL CHECK (btrim(rule) <> ''),   -- AI's rule code, no page text
    status         text        NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'confirmed', 'false_positive')),
    quarantined_at timestamptz NOT NULL DEFAULT now(),
    reviewed_by    text        CHECK (btrim(reviewed_by) <> ''),     -- a role or a pseudonym, never a name or an email
    reviewed_at    timestamptz,
    CHECK ((status = 'pending') = (reviewed_by IS NULL)),
    CHECK ((reviewed_by IS NULL) = (reviewed_at IS NULL))
);

CREATE TABLE knowledge.chunk_quarantine (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    content_hash   text        NOT NULL REFERENCES knowledge.quarantine_blocks (content_hash),
    source_url     text        NOT NULL,
    document_id    uuid        NOT NULL,                -- no foreign key: the evidence outlives the document
    chunk          jsonb       NOT NULL,                -- the whole row of knowledge.chunks
    embeddings     jsonb       NOT NULL,                -- its rows of knowledge.embeddings
    quarantined_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX chunk_quarantine_hash_idx ON knowledge.chunk_quarantine (content_hash);

-- Automatic removal. Returns the number of chunk rows moved; 0 = nothing there, or AI called this text a false positive.
CREATE FUNCTION knowledge.quarantine_content(p_content_hash text, p_rule text) RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    v_moved integer;
BEGIN
    -- No writer may add the same text between the copy and the delete. Readers are not blocked.
    LOCK TABLE knowledge.chunks IN SHARE ROW EXCLUSIVE MODE;
    IF EXISTS (SELECT 1 FROM knowledge.quarantine_blocks WHERE content_hash = p_content_hash AND status = 'false_positive')
       OR NOT EXISTS (SELECT 1 FROM knowledge.chunks WHERE content_hash = p_content_hash) THEN
        RETURN 0;
    END IF;

    INSERT INTO knowledge.quarantine_blocks (content_hash, rule) VALUES (p_content_hash, p_rule)
    ON CONFLICT (content_hash) DO NOTHING;
    INSERT INTO knowledge.chunk_quarantine (content_hash, source_url, document_id, chunk, embeddings)
    SELECT c.content_hash, s.url, d.id, to_jsonb(c),
           COALESCE((SELECT jsonb_agg(to_jsonb(e)) FROM knowledge.embeddings e WHERE e.chunk_id = c.id), '[]'::jsonb)
    FROM knowledge.chunks c
    JOIN knowledge.documents d ON d.id = c.document_id
    JOIN knowledge.sources   s ON s.id = d.source_id
    WHERE c.content_hash = p_content_hash;
    GET DIAGNOSTICS v_moved = ROW_COUNT;
    DELETE FROM knowledge.chunks WHERE content_hash = p_content_hash;
    RETURN v_moved;
END
$$;

-- AI confirms. The evidence goes at the next purge; the block stays.
CREATE FUNCTION knowledge.confirm_quarantined(p_content_hash text, p_reviewed_by text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    UPDATE knowledge.quarantine_blocks SET status = 'confirmed', reviewed_by = p_reviewed_by, reviewed_at = now()
    WHERE content_hash = p_content_hash AND status = 'pending';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'no pending quarantine for %', p_content_hash;
    END IF;
END
$$;

-- AI says false positive (also possible after a confirmation). Returns the number of chunks put back.
CREATE FUNCTION knowledge.release_quarantined(p_content_hash text, p_reviewed_by text) RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    v_ids uuid[];
BEGIN
    LOCK TABLE knowledge.chunks IN SHARE ROW EXCLUSIVE MODE;
    UPDATE knowledge.quarantine_blocks SET status = 'false_positive', reviewed_by = p_reviewed_by, reviewed_at = now()
    WHERE content_hash = p_content_hash AND status <> 'false_positive';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'no quarantine to release for %', p_content_hash;
    END IF;

    WITH back AS (
        INSERT INTO knowledge.chunks
        SELECT r.* FROM knowledge.chunk_quarantine q
        JOIN knowledge.documents d ON d.id = q.document_id AND d.is_current,
        LATERAL jsonb_populate_record(NULL::knowledge.chunks, q.chunk) AS r
        WHERE q.content_hash = p_content_hash
        ON CONFLICT DO NOTHING
        RETURNING id)
    SELECT COALESCE(array_agg(id), '{}') INTO v_ids FROM back;

    INSERT INTO knowledge.embeddings
    SELECT r.* FROM knowledge.chunk_quarantine q,
    LATERAL jsonb_array_elements(q.embeddings) AS x,
    LATERAL jsonb_populate_record(NULL::knowledge.embeddings, x) AS r
    WHERE q.content_hash = p_content_hash AND (q.chunk ->> 'id')::uuid = ANY (v_ids);

    DELETE FROM knowledge.chunk_quarantine
    WHERE content_hash = p_content_hash AND (chunk ->> 'id')::uuid = ANY (v_ids);
    RETURN cardinality(v_ids);
END
$$;

-- The purge job: delete the text after the review or after 30 days. Returns the number of rows deleted.
CREATE FUNCTION knowledge.purge_quarantine(p_now timestamptz DEFAULT now()) RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    v_deleted integer;
BEGIN
    DELETE FROM knowledge.chunk_quarantine q USING knowledge.quarantine_blocks b
    WHERE b.content_hash = q.content_hash
      AND (b.status <> 'pending' OR q.quarantined_at <= p_now - interval '30 days');
    GET DIAGNOSTICS v_deleted = ROW_COUNT;
    RETURN v_deleted;
END
$$;

-- Pending for more than two business days. Assumption: Friday and Saturday are the weekend, Cairo dates, no holidays.
CREATE FUNCTION knowledge.quarantine_overdue(p_now timestamptz DEFAULT now())
RETURNS SETOF knowledge.quarantine_blocks LANGUAGE sql STABLE AS $$
    SELECT b.* FROM knowledge.quarantine_blocks b
    WHERE b.status = 'pending'
      AND (SELECT count(*)
           FROM generate_series((b.quarantined_at AT TIME ZONE 'Africa/Cairo')::date + 1,
                                (p_now AT TIME ZONE 'Africa/Cairo')::date, interval '1 day') AS day
           WHERE extract(isodow FROM day) NOT IN (5, 6)) > 2
$$;

CREATE FUNCTION knowledge.refuse_quarantined_chunk() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM knowledge.quarantine_blocks b
               WHERE b.content_hash = NEW.content_hash AND b.status <> 'false_positive') THEN
        RAISE EXCEPTION 'chunk text % is quarantined', NEW.content_hash;
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER chunks_refuse_quarantined BEFORE INSERT OR UPDATE OF content_hash, text ON knowledge.chunks
    FOR EACH ROW EXECUTE FUNCTION knowledge.refuse_quarantined_chunk();

REVOKE EXECUTE ON FUNCTION knowledge.quarantine_content(text, text), knowledge.confirm_quarantined(text, text),
    knowledge.release_quarantined(text, text), knowledge.purge_quarantine(timestamptz) FROM PUBLIC;
```

## The jobs (proposed, not written)

| Job | When | What it runs |
|---|---|---|
| screen stored chunks | after a new AI rule set (**open: AI**) | AI's screen, then `SELECT knowledge.quarantine_content('<hash>', '<rule>');` for each high finding |
| tell the reviewer | at once, and daily | new rows, and `SELECT content_hash, rule, quarantined_at FROM knowledge.quarantine_overdue();` (channel: **open, DevOps**) |
| purge | daily, with the other retention jobs | `SELECT knowledge.purge_quarantine();` |

The reviewer's answer: `SELECT knowledge.confirm_quarantined('<hash>', '<role>');` or `SELECT knowledge.release_quarantined('<hash>', '<role>');`.

## Limits

- **Only the exact text.** Another chunking gives other hashes. The lasting fix is the rule in AI's screen, applied at extraction.
- **Other chunks of the same page stay visible.**
- A release is not possible after the purge or after the page changed: the page is fetched again.
- If a new column is added to `chunks` or `embeddings`, evidence stored before it restores with that column empty.
- The clean text and raw HTML in object storage still hold the sentence until their own retention. No search reads them.
- The backup, the restore drill and a rebuild must include **both** tables, or the text comes back.

## Tested

On a throwaway database loaded with the real `db/schema-draft.sql` and `db/knowledge_views.sql`; the proposal ran inside one transaction that was rolled back, and the database was dropped. The project database was not touched.
Checked: the emergency step; quarantine moves both pages' rows, out of both views, embeddings deleted, block `pending`; a second call and an unknown hash move nothing; a blocked insert is refused; release puts both chunks and their vectors back, deletes the evidence and the automatic call then takes nothing; release into a page that is no longer current restores only the current one; confirm, and confirm twice refused; purge after a review, not at 29 days, yes at 30, the block still refusing the text; release after a purge restores 0; overdue from the third business day over a Friday and Saturday; the evidence survives deleting the documents; `PUBLIC` cannot execute the four functions.
**Not tested:** two sessions at once (the locks), the pipeline against the trigger, the AI reader role, speed on a large table, the screening job (not written).

## Open points

**AI (Zaid, Youssef):** which screen function the job calls and when; what happens to a chunk not reviewed after two business days (here: it stays out); whether unreviewed evidence may really be deleted at 30 days; whether the whole page should leave too.
**Backend:** the tables and their migration; which roles call which function.
**DevOps:** how the reviewer is told; scheduling the purge.
