# Proposal: quarantine chunks with a confirmed prompt injection

Status: **draft, 26 November 2026. Nothing is applied.** The SQL was tried on a throwaway database only (see "Tested"). It adds a table in `knowledge`: **Backend and AI (Zaid) must approve**.
Wanted: such a chunk **leaves search at once** and is **kept for review**.

## What exists today (read from `db/schema-draft.sql`, `db/knowledge_views.sql`, `db/roles-local.sql` and the pipeline)

- **There is no quarantine table, no flag on a chunk or an embedding, and no column for a review.**
- `documents.screening` (jsonb) keeps AI's findings (rule codes, positions, hashes; no text). The extraction removes flagged sentences **before** chunking, and a page with a serious finding is rejected and has no chunks. So quarantine is for what the screen **missed** and was confirmed later.
- Both views (`knowledge_chunks`, `retrievable_chunks`) show only current, accepted (`quality_ok`), non-duplicate documents under `active_config`.
- `chunks.content_hash` is the sha256 of the chunk text; it is indexed and the same text has the same hash on every page.
- The AI reader role may read the view `knowledge_chunks` only.

### What can be done today without a schema change (an emergency step, not the proposal)

```
UPDATE knowledge.documents SET quality_ok = false, quality_reasons = ARRAY['injection'] WHERE id = '<document id>';
```

Both views stop showing the page at once, and its chunks stay in the table. Limits:

| Limit | Why |
|---|---|
| The whole page leaves search, not one chunk | the verdict is per document |
| The evidence is lost when the page changes | the pipeline deletes the chunks of older versions |
| The page can come back | a new chunk config extracts it again and writes a new verdict |
| The same text on another page stays visible | nothing is matched by text |
| A duplicate can be promoted later | when this document stops being current, an accepted duplicate with the same text can take its place |

## Design

**Move, not flag.** The chunk rows and their embeddings are **copied** into `knowledge.chunk_quarantine` and **deleted** from `chunks` (embeddings go with them), in one transaction. Matching is by `content_hash`, so every page, version and config with that text is taken.

- Out of search at the commit, with **no change to `knowledge_views.sql`** or to the `chunk_config` CHECK.
- Kept for review whatever happens to the page: the table has no foreign key to the document.
- **A block:** a trigger refuses to insert a chunk whose hash is quarantined. It is a safety net: the whole page then fails to process and keeps its older content, if it has any. The pipeline should **skip** such a chunk and count it (DE code, not written). Until then these failures show up in `crawl_runs.pages_failed`.
- Taking a flag-and-filter design instead would change both views (a contract) and still lose the rows when a page changes. Not proposed.

## Proposed SQL

```sql
CREATE TABLE knowledge.chunk_quarantine (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    content_hash   text        NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    source_url     text        NOT NULL,
    document_id    uuid        NOT NULL,                -- no foreign key: the evidence outlives the document
    chunk          jsonb       NOT NULL,                -- the whole row of knowledge.chunks
    embeddings     jsonb       NOT NULL,                -- its rows of knowledge.embeddings
    reason         text        NOT NULL CHECK (btrim(reason) <> ''),        -- a rule code or a short note, no page text
    confirmed_by   text        NOT NULL CHECK (btrim(confirmed_by) <> ''),  -- a role or a pseudonym, never a name or an email
    quarantined_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX chunk_quarantine_hash_idx ON knowledge.chunk_quarantine (content_hash);

CREATE FUNCTION knowledge.quarantine_content(p_content_hash text, p_reason text, p_confirmed_by text)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    v_moved integer;
BEGIN
    -- No writer may add the same text between the copy and the delete. Readers are not blocked.
    LOCK TABLE knowledge.chunks IN SHARE ROW EXCLUSIVE MODE;

    INSERT INTO knowledge.chunk_quarantine
        (content_hash, source_url, document_id, chunk, embeddings, reason, confirmed_by)
    SELECT c.content_hash, s.url, d.id, to_jsonb(c),
           COALESCE((SELECT jsonb_agg(to_jsonb(e)) FROM knowledge.embeddings e WHERE e.chunk_id = c.id), '[]'::jsonb),
           p_reason, p_confirmed_by
    FROM knowledge.chunks c
    JOIN knowledge.documents d ON d.id = c.document_id
    JOIN knowledge.sources   s ON s.id = d.source_id
    WHERE c.content_hash = p_content_hash;
    GET DIAGNOSTICS v_moved = ROW_COUNT;

    DELETE FROM knowledge.chunks WHERE content_hash = p_content_hash;
    RETURN v_moved;
END
$$;
REVOKE EXECUTE ON FUNCTION knowledge.quarantine_content(text, text, text) FROM PUBLIC;

CREATE FUNCTION knowledge.refuse_quarantined_chunk() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM knowledge.chunk_quarantine q WHERE q.content_hash = NEW.content_hash) THEN
        RAISE EXCEPTION 'chunk text % is quarantined', NEW.content_hash;
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER chunks_refuse_quarantined BEFORE INSERT OR UPDATE OF content_hash, text ON knowledge.chunks
    FOR EACH ROW EXECUTE FUNCTION knowledge.refuse_quarantined_chunk();
```

## Use

`SELECT knowledge.quarantine_content('<content_hash>', '<rule code>', '<role>');` returns the number of chunk rows moved. **0 means nothing was found and nothing is blocked**: check the hash.

## Limits

- **Only the exact text.** Another chunking (a new extraction version) gives other hashes. The lasting fix is a rule in AI's screen.
- **Other chunks of the same page stay visible.** Removing the whole page: add the emergency step above.
- **Release (a false positive) is not designed.** The rows are kept, so it can be: delete the quarantine rows and put the chunks back, or fetch the page again.
- The clean text and the raw HTML in object storage still hold the sentence. No search reads them.
- The backup, the restore drill and a rebuild must include this table, or a rebuild brings the text back.

## Tested

On a throwaway database loaded with the real `db/schema-draft.sql` and `db/knowledge_views.sql`; the proposal ran inside one transaction that was rolled back, and the database was dropped. The project database was not touched.
Two pages sharing one chunk text. Checked: the emergency step hides the page in both views and keeps its rows; the function moves both rows with the shared text; they leave both views and their embeddings are deleted; the other chunk stays visible; the copy holds the text and the vector; a new insert of that text is refused; the copy stays after the document is deleted; an unknown hash moves 0; an empty reason is refused; `PUBLIC` cannot execute the function.
**Not tested:** two sessions at once (the lock), the pipeline against the trigger, the AI reader role, speed on a large table.

## Open points

**AI (Zaid):** who confirms an injection and on what evidence; the `reason` values; how long quarantined text is kept; whether the whole page should go too.
**Backend:** the table and its migration; which role may call the function.
**DevOps:** an alert when something is quarantined or refused.
