# Proposal: quarantine chunks with a prompt injection

Status: **draft, version 6, 10 December 2026** (version 5: 2 December; version 4: 29 November). **Nothing is applied.** Version 6 adds the table `quarantine_findings` and changes the signature of `quarantine_content`; the rest of version 5 is unchanged. It adds **four** tables in `knowledge`: **Backend must approve**; AI's approval of version 5 had three conditions (below). See "Tested" for what was tried and its limits.

## AI's answers (5 December 2026)

- **AI approves version 5 on three conditions, to be met before it is applied.** The state of each, as DE did them in version 6 (**AI has not looked at
  this yet**):

| Condition | State | Evidence |
|---|---|---|
| 1. the 60 checks of version 4 are run again on version 5 | **done: 60 of 60 pass** | `data/tests/test_quarantine_checks.py`: on version 5 unchanged, and again with the findings table. The checks are word for word; the calls take the new signatures |
| 2. the `quarantine_findings` table is in the SQL | **done**, in the SQL of this proposal only | "Proposed SQL"; tests in `data/tests/test_quarantine_concurrency.py` |
| 3. a test of two reviewers releasing the same text at the same time | **done: one succeeds, the other is refused** and told what changed | `test_two_reviewers_releasing_the_same_text_at_once_only_one_succeeds` |

- **Roles:** `confirm_quarantined` and `release_quarantined` for the AI reviewer's role only; `purge_quarantine` for the job's role only. No role is created yet.
- **The tables and the migration are Backend's decision.**
- **New:** when `rules_fingerprint()` changes without a rebuild, a job screens **every live chunk** again. It **only adds** to the quarantine and puts nothing
  back: a release is a person's decision. **The job is not written.**

## Who decides what (AI's decision)

**DE builds the mechanism; it does not decide what is an injection.** The reviewer is the role **AI reviewer**: Zaid first, Youssef as the backup.

| Step | Who |
|---|---|
| A stored chunk is removed from search **automatically** when AI's screen reports **any finding** (30 November; before: severity high only) | AI's rules; DE's job applies them |
| Decide **within two business days**: an attack, or a false positive | AI reviewer |
| An **attack** stays blocked; its stored text is deleted after 30 days | DE's purge job |
| A **false positive** goes back into search | only with the reviewer's recorded decision |
| **No decision after 30 days:** the stored text is deleted, **never put back**, and the log says it was deleted without a decision | DE's purge job |

## How a stored chunk is screened (AI's decision, 30 November)

- The job calls **`screen_block(chunk_text, source_hosts=[page_url])`** from `core.knowledge.injection_guard`. It splits the text into sentences and calls
  `screen_text` on each one. **Not** `screen_text` on the whole chunk.
- **Any finding, of any severity, puts the whole chunk into quarantine.** No sentence is cut out of it, so `chunk_id` and the embedding do not change.
- Recorded **for every finding**: `rule`, `sentence` (its number in the chunk, from 0) and `sha256` (of that sentence), and with them
  **`rules_fingerprint()`** as the version of the rules. No text.
- The cleaned text that `screen_block` also returns is **not used**.

**Where these functions are today** (read on 30 November, nothing run):

| | `Data-Engineering` and `main` | `origin/AI` |
|---|---|---|
| `screen_block` | `screen_block(text, *, whole=False)`: **no `source_hosts`** | `screen_block(text, *, whole=False, source_hosts=())` |
| `screen_text` | `screen_text(text)` | `screen_text(text, *, source_hosts=())` |
| `rules_fingerprint` | exists | exists, and covers more patterns |
| exported by `core.knowledge` | `screen_text` only | `screen_text` only |

So **the decided call raises `TypeError` against the code in `main` today.** The job needs AI's newer `injection_guard.py` merged into `main`. `screen_block`
and `rules_fingerprint` are imported from `core.knowledge.injection_guard`.

**To confirm with AI (not decided here):** the decided call leaves `whole=False`. AI's chunks can join table cells with " | ", and AI's own code uses
`whole=True` for table rows and list items so that a rule that needs the start of a sentence also fires in the middle of a row. Is `False` meant?

**What follows from "any finding":** more chunks are quarantined than with high severity only, so more work for the reviewer; and a chunk nobody
reviews in 30 days stays blocked for good (see Limits).

## The findings (version 6)

`knowledge.quarantine_findings` holds, **for every finding and every chunk it removed**: the text's hash (`content_hash`, the block), `chunk_uuid`, `rule_id`,
`sentence` (its number in the chunk), `sentence_sha256`, `severity` (AI's result for that finding), `rules_fingerprint` and `found_at`. **No text of the page,
and nothing about a person.** It is append only and stays when the stored text is deleted.

- `chunk_uuid` is the internal id (`knowledge.chunks.id`), **not AI's `chunk_id`**: AI's id begins with the page's host and is not unique across pages' versions.
- `quarantine_content(p_content_hash, p_findings, p_rules_fingerprint)` takes the findings as a list of `{rule, sentence, sha256, severity}` and writes the
  block, the evidence and the findings in one transaction. Without complete findings nothing is moved.
- `quarantine_blocks.rule` is **kept**, as the first finding's rule (an earlier version of this file proposed dropping it).
- The findings belong to the chunks that were moved. **The result can differ by page**, because `source_hosts` is the page's own site: a text may be flagged on
  one page and not on another, while a block removes it everywhere. **Open (AI).**
- It is a fourth table for the backup, the restore drill and a rebuild.

## What exists today (read from `db/schema-draft.sql`, `db/knowledge_views.sql`, `db/roles-local.sql` and the pipeline)

- **There is no quarantine table, no flag on a chunk or an embedding, and no column for a review.**
- `documents.screening` (jsonb) keeps AI's findings (rule codes, positions, hashes; no text). The extraction removes flagged sentences **before** chunking, and a page with a high finding is rejected and has no chunks. So quarantine is for chunks **already stored** that a later or better rule flags.
- Both views (`knowledge_chunks`, `retrievable_chunks`) show only current, accepted (`quality_ok`), non-duplicate documents under `active_config`.
- `chunks.content_hash` is the sha256 of the chunk text; it is indexed and the same text has the same hash on every page.
- AI's rules are `screen_text()` in `ai/core/knowledge/injection_guard.py`, applied per sentence by `screen_block()` (how the job calls it: above). **No job runs it over stored chunks.** AI decided (29 November) that the **rebuild job** runs it over every new chunk before the swap (`de-rebuild-after-extraction-change.md`, step 6; not written).

### What can be done today without a schema change (an emergency step, not the proposal)

```
UPDATE knowledge.documents SET quality_ok = false, quality_reasons = ARRAY['injection'] WHERE id = '<document id>';
```

Both views stop showing the page at once and its chunks stay in the table. But it takes the **whole page**; the rows are **deleted when the page changes**; a new chunk config **writes a new verdict**; the same text **on another page stays**; and a **duplicate** with that text can take its place later.

## Design

- **Move, not flag.** The chunk rows and their embeddings are copied into `knowledge.chunk_quarantine` and deleted from `chunks`, in one transaction. Matching is by `content_hash`: every page, version and config with that text. No change to `knowledge_views.sql` or the `chunk_config` CHECK.
- **Block, evidence and decisions are separate.** `quarantine_blocks` holds the hash, the rule and the state, never text. `chunk_quarantine` holds the text and is deleted later. `quarantine_reviews` is the log of decisions and is never changed. Deleting the evidence does not let the text back in.
- **A trigger** refuses to insert a blocked chunk. It is a safety net: the whole page then fails to process and keeps its older content, if any (it shows in `crawl_runs.pages_failed`). The pipeline should **skip** such a chunk (DE code, not written).
- **Automatic removal:** a DE job (not written) runs AI's screen over stored chunks as described above and calls `quarantine_content()` for **every chunk with a finding**. In the rebuild it runs before the swap; between rebuilds, when `rules_fingerprint()` changes (above).

## Review, deletion and the way back

| State of the block | Stored text | Chunk in search | Can it be stored again |
|---|---|---|---|
| `pending` (just removed) | kept up to 30 days | no | no |
| `attack` | kept until 30 days after the removal, then deleted | no | no, also after the text is deleted |
| `false_positive` | put back; what cannot be put back is deleted by the next purge | yes, if it could be restored | yes, and the automatic job does not take it again |
| `expired_undecided` (pending for 30 days) | deleted | no, and it cannot be released any more | no |

- **Every decision is a row in `quarantine_reviews`**: who, when, what and why. A return is such a row.
- **A deletion without a decision is a row too,** with its own value `expired_undecided`, written by the purge (`decided_by = 'purge-job'`), so it cannot be mistaken for a reviewer's answer. It is **final**: the database refuses a release or another status afterwards.
- **No way back without a recorded decision.** The database refuses to set a block to another status without a matching newest review row, and refuses to delete a block. `release_quarantined()` records and restores in one transaction.
- A reviewer may change `attack` to `false_positive`: both rows stay. The other direction is not designed.
- **Late review:** a chunk with no decision after two business days **stays out of search** and appears in `quarantine_overdue()`. DE decides nothing by itself.
- **Restore:** the chunk and its embeddings go back with the same ids, only into a document that is **still current**, and never over a chunk that took its place. If the function returns 0 (the page changed, or the text was purged), the block is still lifted and the page must be **fetched again**.

## The reviewer's role (Backend, 10 December 2026)

- `confirm_quarantined()` and `release_quarantined()` are **`SECURITY DEFINER`**, with a fixed `search_path`: `pg_catalog`, `knowledge`, and `pg_temp`
  **last** (PostgreSQL's advice: when it is not named, temporary objects are searched first). `public` is not in it.
- `PUBLIC` cannot execute them; **`skillforge_quarantine_reviewer`** can (a name proposed by DE), and has **no right on any table**.
- Every decision is written to `quarantine_reviews` inside the function, as before.
- **For Backend to know:** the functions run with the rights of whoever **owns** them, so the migration should give them an owner that is **not a
  superuser** and can only write these tables. `decided_by` is text the caller writes: the audit does not record which database login made the call.

## The trigger on `chunks` (DevOps, 13 December 2026, request #118)

- **Decision (DevOps, 13 December):** the trigger function `knowledge.refuse_quarantined_chunk()` is **`SECURITY DEFINER`**, with `SET search_path = knowledge, pg_temp`,
  and `PUBLIC` cannot execute it. **No role gets `SELECT` on `quarantine_blocks`.** Why: the crawler's role writes `knowledge.chunks`, and the trigger
  reads `quarantine_blocks` when that role inserts. Without this, the insert of an ordinary chunk fails with "permission denied for table quarantine_blocks", or the
  crawler would need a right on a table that holds the block list.
- **Owner:** the function has the **same owner as the tables** (the migration's role, not a superuser). It runs with that role's rights, so that role is the only one
  that needs to read `quarantine_blocks` for it.
- **The four quarantine tables, by name** (for DevOps to leave out of the grants in `db-init.sh`): `knowledge.quarantine_blocks`, `knowledge.quarantine_reviews`,
  `knowledge.chunk_quarantine`, `knowledge.quarantine_findings`. A role that may write `chunks` must have no right on any of them.
- **Tested:** see the end of "Tested" below: tried on PostgreSQL 18 on 13 December (see there).

## Proposed SQL

```sql
CREATE TABLE knowledge.quarantine_blocks (
    content_hash   text        PRIMARY KEY CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    rule           text        NOT NULL CHECK (btrim(rule) <> ''),   -- AI's rule code, no page text
    status         text        NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'attack', 'false_positive', 'expired_undecided')),
    quarantined_at timestamptz NOT NULL DEFAULT now()
);

-- The log of decisions: who, when, what, why. Append only. 'expired_undecided' is not a decision: the purge wrote it.
CREATE TABLE knowledge.quarantine_reviews (
    id           bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    content_hash text        NOT NULL REFERENCES knowledge.quarantine_blocks (content_hash),
    decision     text        NOT NULL CHECK (decision IN ('attack', 'false_positive', 'expired_undecided')),
    decided_by   text        NOT NULL CHECK (btrim(decided_by) <> ''),  -- a role or a pseudonym, never a name or an email
    reason       text        NOT NULL CHECK (btrim(reason) <> ''),      -- why; no page text
    decided_at   timestamptz NOT NULL DEFAULT now(),
    rules_fingerprint text CHECK (rules_fingerprint ~ '^[0-9a-f]{16}$')      -- rules_fingerprint() of AI; set by every release, null otherwise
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

-- A block starts as pending, changes only with a recorded decision, and is never deleted.
CREATE FUNCTION knowledge.guard_quarantine_block() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a quarantine block is never deleted';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'pending' THEN
            RAISE EXCEPTION 'a quarantine block starts as pending';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.content_hash <> OLD.content_hash THEN
        RAISE EXCEPTION 'the hash of a quarantine block does not change';
    END IF;
    IF NEW.status <> OLD.status AND (OLD.status = 'expired_undecided'
       OR (NEW.status = 'expired_undecided' AND OLD.status <> 'pending')) THEN
        RAISE EXCEPTION 'status % of % cannot become %', OLD.status, OLD.content_hash, NEW.status;
    END IF;
    IF NEW.status <> OLD.status AND NEW.status IS DISTINCT FROM
       (SELECT r.decision FROM knowledge.quarantine_reviews r
        WHERE r.content_hash = NEW.content_hash ORDER BY r.id DESC LIMIT 1) THEN
        RAISE EXCEPTION 'no recorded decision for status % of %', NEW.status, NEW.content_hash;
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER quarantine_blocks_guard BEFORE INSERT OR UPDATE OR DELETE ON knowledge.quarantine_blocks
    FOR EACH ROW EXECUTE FUNCTION knowledge.guard_quarantine_block();

CREATE FUNCTION knowledge.forbid_review_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'the decision log is append only';
END
$$;
CREATE TRIGGER quarantine_reviews_append_only BEFORE UPDATE OR DELETE ON knowledge.quarantine_reviews
    FOR EACH ROW EXECUTE FUNCTION knowledge.forbid_review_change();

-- Every finding of the screen, for every chunk it removed (AI, 30 November): the rule, where in the chunk, the sha256 of that sentence,
-- how severe (the result) and the version of the rules. No text. It stays when the stored text is deleted. Append only.
-- chunk_uuid is knowledge.chunks.id (a release puts the chunk back with the same id), without a foreign key: the row may be gone.
CREATE TABLE knowledge.quarantine_findings (
    id                bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    content_hash      text        NOT NULL REFERENCES knowledge.quarantine_blocks (content_hash),
    chunk_uuid        uuid        NOT NULL,
    rule_id           text        NOT NULL CHECK (btrim(rule_id) <> ''),      -- AI's rule code
    sentence          integer     NOT NULL CHECK (sentence >= 0),             -- its number in the chunk, from 0
    sentence_sha256   text        NOT NULL CHECK (sentence_sha256 ~ '^[0-9a-f]{64}$'),
    severity          text        NOT NULL CHECK (btrim(severity) <> ''),     -- AI's value ('high' or 'low' today)
    rules_fingerprint text        NOT NULL CHECK (rules_fingerprint ~ '^[0-9a-f]{16}$'),
    found_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (chunk_uuid, rule_id, sentence, rules_fingerprint)
);
CREATE INDEX quarantine_findings_hash_idx ON knowledge.quarantine_findings (content_hash);

CREATE FUNCTION knowledge.forbid_finding_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'the findings are append only';
END
$$;
CREATE TRIGGER quarantine_findings_append_only BEFORE UPDATE OR DELETE ON knowledge.quarantine_findings
    FOR EACH ROW EXECUTE FUNCTION knowledge.forbid_finding_change();

-- Automatic removal. p_findings is a list of {rule, sentence, sha256, severity} as screen_block reports them, p_rules_fingerprint is
-- rules_fingerprint() of AI. The block, the evidence and the findings are written together. Returns the number of chunk rows moved;
-- 0 = nothing there, or the reviewer called this text a false positive.
CREATE FUNCTION knowledge.quarantine_content(p_content_hash text, p_findings jsonb, p_rules_fingerprint text)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    v_moved integer;
BEGIN
    IF p_findings IS NULL OR jsonb_typeof(p_findings) <> 'array' THEN
        RAISE EXCEPTION 'a quarantine needs the list of its findings';
    END IF;
    IF jsonb_array_length(p_findings) = 0 THEN
        RAISE EXCEPTION 'a quarantine needs at least one finding';
    END IF;
    IF p_rules_fingerprint IS NULL OR p_rules_fingerprint !~ '^[0-9a-f]{16}$' THEN
        RAISE EXCEPTION 'a quarantine needs rules_fingerprint() (16 hex digits), got %', p_rules_fingerprint;
    END IF;
    -- No writer may add the same text between the copy and the delete. Readers are not blocked.
    LOCK TABLE knowledge.chunks IN SHARE ROW EXCLUSIVE MODE;
    IF EXISTS (SELECT 1 FROM knowledge.quarantine_blocks WHERE content_hash = p_content_hash AND status = 'false_positive')
       OR NOT EXISTS (SELECT 1 FROM knowledge.chunks WHERE content_hash = p_content_hash) THEN
        RETURN 0;
    END IF;

    INSERT INTO knowledge.quarantine_blocks (content_hash, rule) VALUES (p_content_hash, p_findings -> 0 ->> 'rule')
    ON CONFLICT (content_hash) DO NOTHING;
    INSERT INTO knowledge.chunk_quarantine (content_hash, source_url, document_id, chunk, embeddings)
    SELECT c.content_hash, s.url, d.id, to_jsonb(c),
           COALESCE((SELECT jsonb_agg(to_jsonb(e)) FROM knowledge.embeddings e WHERE e.chunk_id = c.id), '[]'::jsonb)
    FROM knowledge.chunks c
    JOIN knowledge.documents d ON d.id = c.document_id
    JOIN knowledge.sources   s ON s.id = d.source_id
    WHERE c.content_hash = p_content_hash;
    GET DIAGNOSTICS v_moved = ROW_COUNT;
    INSERT INTO knowledge.quarantine_findings
        (content_hash, chunk_uuid, rule_id, sentence, sentence_sha256, severity, rules_fingerprint)
    SELECT c.content_hash, c.id, f ->> 'rule', (f ->> 'sentence')::integer, f ->> 'sha256', f ->> 'severity', p_rules_fingerprint
    FROM knowledge.chunks c CROSS JOIN jsonb_array_elements(p_findings) AS f
    WHERE c.content_hash = p_content_hash
    ON CONFLICT (chunk_uuid, rule_id, sentence, rules_fingerprint) DO NOTHING;
    DELETE FROM knowledge.chunks WHERE content_hash = p_content_hash;
    RETURN v_moved;
END
$$;

-- The reviewer: it is an attack. It stays blocked.
CREATE FUNCTION knowledge.confirm_quarantined(p_content_hash text, p_decided_by text, p_reason text)
RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, knowledge, pg_temp AS $$
BEGIN
    PERFORM 1 FROM knowledge.quarantine_blocks WHERE content_hash = p_content_hash AND status = 'pending' FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'no pending quarantine for %', p_content_hash;
    END IF;
    INSERT INTO knowledge.quarantine_reviews (content_hash, decision, decided_by, reason)
    VALUES (p_content_hash, 'attack', p_decided_by, p_reason);
    UPDATE knowledge.quarantine_blocks SET status = 'attack' WHERE content_hash = p_content_hash;
END
$$;

-- The reviewer: false positive (also after 'attack'). Records the decision, then puts back. Returns the number of chunks.
-- p_opened_as is the status the reviewer saw when the case was opened: if it is another now, nothing happens and the error says what changed.
-- p_rules_fingerprint is rules_fingerprint() of AI at the time of the release. Chunk and embeddings come back together, or nothing does.
CREATE FUNCTION knowledge.release_quarantined(p_content_hash text, p_decided_by text, p_reason text,
                                              p_opened_as text, p_rules_fingerprint text)
RETURNS integer LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, knowledge, pg_temp AS $$
DECLARE
    v_ids    uuid[];
    v_status text;
    v_last   text;
BEGIN
    IF p_rules_fingerprint IS NULL OR p_rules_fingerprint !~ '^[0-9a-f]{16}$' THEN
        RAISE EXCEPTION 'a release needs rules_fingerprint() (16 hex digits), got %', p_rules_fingerprint;
    END IF;
    LOCK TABLE knowledge.chunks IN SHARE ROW EXCLUSIVE MODE;
    SELECT status INTO v_status FROM knowledge.quarantine_blocks WHERE content_hash = p_content_hash FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'no quarantine to release for %', p_content_hash;
    END IF;
    IF v_status IS DISTINCT FROM p_opened_as THEN
        SELECT r.decision || ' by ' || r.decided_by || ' at ' || r.decided_at INTO v_last
        FROM knowledge.quarantine_reviews r WHERE r.content_hash = p_content_hash ORDER BY r.id DESC LIMIT 1;
        RAISE EXCEPTION 'the quarantine of % changed: it was opened as %, it is % now (last decision: %)',
            p_content_hash, p_opened_as, v_status, COALESCE(v_last, 'none');
    END IF;
    IF v_status NOT IN ('pending', 'attack') THEN
        RAISE EXCEPTION 'no quarantine to release for %', p_content_hash;
    END IF;
    -- The purge deletes this evidence: hold its rows until the release ends, so the purge waits and never takes it between two steps.
    PERFORM 1 FROM knowledge.chunk_quarantine WHERE content_hash = p_content_hash FOR UPDATE;

    INSERT INTO knowledge.quarantine_reviews (content_hash, decision, decided_by, reason, rules_fingerprint)
    VALUES (p_content_hash, 'false_positive', p_decided_by, p_reason, p_rules_fingerprint);
    UPDATE knowledge.quarantine_blocks SET status = 'false_positive' WHERE content_hash = p_content_hash;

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

-- The purge job. A block with no decision after 30 days is closed for good, with its own row in the log. Then stored
-- text is deleted: of those, of attacks 30 days after the removal, and what a false positive could not put back.
-- Returns the number of evidence rows deleted.
CREATE FUNCTION knowledge.purge_quarantine(p_now timestamptz DEFAULT now()) RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    v_hash    text;
    v_deleted integer;
BEGIN
    FOR v_hash IN
        SELECT content_hash FROM knowledge.quarantine_blocks
        WHERE status = 'pending' AND quarantined_at <= p_now - interval '30 days'
        FOR UPDATE
    LOOP
        INSERT INTO knowledge.quarantine_reviews (content_hash, decision, decided_by, reason)
        VALUES (v_hash, 'expired_undecided', 'purge-job', 'deleted after 30 days without a decision');
        UPDATE knowledge.quarantine_blocks SET status = 'expired_undecided' WHERE content_hash = v_hash;
    END LOOP;

    DELETE FROM knowledge.chunk_quarantine q USING knowledge.quarantine_blocks b
    WHERE b.content_hash = q.content_hash
      AND (b.status IN ('false_positive', 'expired_undecided')
           OR (b.status = 'attack' AND q.quarantined_at <= p_now - interval '30 days'));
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

CREATE FUNCTION knowledge.refuse_quarantined_chunk() RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = knowledge, pg_temp AS $$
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
-- DevOps, 13 December: a role that writes `chunks` (the crawler) has no right on the quarantine tables, so the trigger reads
-- `quarantine_blocks` with its owner's rights. A trigger function needs no EXECUTE right at firing time, so this does not stop the trigger.
REVOKE EXECUTE ON FUNCTION knowledge.refuse_quarantined_chunk() FROM PUBLIC;

REVOKE ALL ON knowledge.quarantine_findings FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION knowledge.quarantine_content(text, jsonb, text), knowledge.confirm_quarantined(text, text, text),
    knowledge.release_quarantined(text, text, text, text, text), knowledge.purge_quarantine(timestamptz) FROM PUBLIC;

-- The AI reviewer (Backend, 10 December): the two decisions and nothing else. No grant on any table: the two functions above run with their
-- owner's rights. Backend creates the role before this; USAGE on the schema is needed to name a function in it.
GRANT USAGE ON SCHEMA knowledge TO skillforge_quarantine_reviewer;
GRANT EXECUTE ON FUNCTION knowledge.confirm_quarantined(text, text, text),
    knowledge.release_quarantined(text, text, text, text, text) TO skillforge_quarantine_reviewer;
```

## The jobs (proposed, not written)

| Job | When | What it runs |
|---|---|---|
| screen stored chunks | in the rebuild job, before the swap (AI's decision); also when `rules_fingerprint()` changes without a rebuild: every live chunk, adding only | `screen_block` per chunk; for a chunk with any finding, `quarantine_content` once, with its findings and `rules_fingerprint()` |
| tell the reviewer | at once, and daily | new rows, and `SELECT content_hash, rule, quarantined_at FROM knowledge.quarantine_overdue();` (channel: **open, DevOps**) |
| purge | daily, with the other retention jobs | `SELECT knowledge.purge_quarantine();` |

The reviewer's answer: `SELECT knowledge.confirm_quarantined('<hash>', '<role>', '<why>');` (attack) or `SELECT knowledge.release_quarantined('<hash>', '<role>', '<why>', '<status the reviewer saw: pending or attack>', '<rules_fingerprint()>');` (false positive).

## Limits

- **Only the exact text.** Another chunking gives other hashes. The lasting fix is the rule in AI's screen, applied at extraction.
- **Other chunks of the same page stay visible.**
- A release cannot put chunks back after the purge or after the page changed: the page is fetched again.
- **A wrong flag that nobody reviews stays blocked for good** after 30 days: that text cannot be stored again, and a page that contains it as a chunk fails to process. Nothing in this proposal lifts such a block.
- The 30 day rule takes effect **when the purge runs**: between day 30 and that run, a reviewer can still decide.
- `purge_quarantine()` trusts `p_now`: a caller who passes a future time closes blocks early. Only the job's role should call it.
- The guard is made of triggers: the database owner or a superuser can disable them, `TRUNCATE` is not covered, and anyone who may insert into the log can record a decision. Who may write these tables is the real control.
- If a new column is added to `chunks` or `embeddings`, evidence stored before it restores with that column empty.
- The clean text and raw HTML in object storage still hold the sentence until their own retention. No search reads them.
- The backup, the restore drill and a rebuild must include **all four** tables, or the text comes back.
- **The roles are Backend's to create.** The SQL grants the reviewer's role the two decisions (below). `purge_quarantine()` and `quarantine_content()` run with
  the caller's rights and are granted to nobody: today only the owner of the tables can run them. How the job's role gets the purge: **open (Backend)**.

## Tested

### Version 6, the reviewer's role (10 December 2026)

Tests in `data/tests/test_quarantine_concurrency.py`, on temporary databases; the role is created for the test and dropped after it. Reached with `SET ROLE`,
not with a login of its own. The role confirms and releases, with both decisions in the audit; it is refused `SELECT`, `INSERT`, `UPDATE` and `DELETE` on the
quarantine tables, `chunks` and `embeddings`; it can call neither the purge nor the automatic removal; another role can call neither decision; only the two
functions are `SECURITY DEFINER`; two sessions of the role releasing at once: one succeeds. The 60 checks still pass. **Not tried:** an owner that is not a
superuser (the tests apply the SQL as a superuser), and a real login of the role.

### Version 6 (10 December 2026)

PostgreSQL 18 locally, on temporary databases created and dropped by the tests; nothing applied to the project database.

- **Before any change:** the 60 checks (ported to `data/tests/test_quarantine_checks.py`) and the 11 two-session tests passed on version 5: 12 tests.
- **With the findings table:** the same, and 20 new tests: 32 passed. They cover two releases at once (both opened as `pending`, and both as `attack`), one row per
  finding and chunk, no column for text, incomplete findings refused with nothing moved, append only, kept through a purge, and a role without a grant refused
  on every function and on the table.
- **The new tests failed before the SQL changed.** Version 5 already protected two releases, so that test was also run on a copy of the SQL **without** the status
  check in `release_quarantined`: both cases failed (the second release went through).
- **What changed in the 60 checks:** the form of the calls (new signatures), and a "refused" check no longer accepts "no such function" or a syntax error as a
  refusal. The labels and conditions are the same.
- **Not tried:** a role that is granted the rights; more than two sessions; the real screening job (not written), so the findings come from the tests.

### The trigger as `SECURITY DEFINER` (13 December 2026)

Tests added to `data/tests/test_quarantine_concurrency.py`: a role like the crawler's (`SELECT, INSERT, UPDATE, DELETE` on `chunks` and `documents`, nothing on the
quarantine tables) inserts an ordinary chunk, is refused a blocked one with the trigger's own message (`chunk text ... is quarantined`), and cannot read
`quarantine_blocks`; `PUBLIC` cannot execute the trigger function; its owner is the owner of `chunks`. One old test changed: the one that listed the
`SECURITY DEFINER` functions now lists three (with the search path of each). **Tried (PostgreSQL 18, 13 December):** on the version 6 SQL **without** this change, the four new or changed tests failed (the ordinary insert, the blocked insert, `PUBLIC` can execute the trigger function, and the list of `SECURITY DEFINER` functions) and the fifth, the direct read of `quarantine_blocks`, passed (it was already refused). With the change, all five pass, and the whole suite of the batch passed (666 tests, the 60 checks and the two-session tests included).
**Not tried:** an owner that is not a superuser (the tests apply the SQL as a superuser, so the function's owner is a superuser there); a real login of the crawler's role; `db-init.sh` itself.

**The sections below are the record of versions 5 and 3**; where they say a test or the table is missing, version 6 above counts.

**Version 4 ran on 29 November: 60 checks, all PASS. Those 60 checks were not run again on version 5**: only the two-session tests below were. Version 5 changed `release_quarantined` (a new signature) and added a column to `quarantine_reviews`, so a release in the 60 checks has to be called the new way. On a throwaway database loaded with the real `db/schema-draft.sql` and `db/knowledge_views.sql`, with the proposal inside one transaction that was rolled back (after the rollback the three tables did not exist); the database was then dropped and the project database was not used.
It repeats the checks of version 3 below, except the old rule for unreviewed text, and adds: a block with no decision is not expired at 29 days; at 30 days its 2 evidence rows are deleted, the status is `expired_undecided` and one log row with its own reason is written; the chunks are not put back; insert, release and confirm are refused; the automatic job does not take the text again; a second purge adds nothing; no forged log row moves it to `false_positive` or `attack`; `expired_undecided` needs its log row and cannot follow `attack`; the purge never expires a reviewed or released block; between day 30 and the purge run a reviewer can still release.

**Limits of this test:**
- **Two sessions at once** were not part of these 60 checks: see "Two sessions at once" below.
- **The real pipeline was not run against the trigger** that refuses a blocked chunk: the tests insert rows with SQL.
- **The owner of the database (or a superuser) can disable the triggers**, and `TRUNCATE` is not covered. The triggers guard against mistakes, not against that role.
- Also not tried: database roles, speed on a large table, the screening job (not written). The 30 days were simulated with the `p_now` argument and by moving `quarantined_at`.

### Two sessions at once (2 December 2026): version 5, the defect is closed

`data/tests/test_quarantine_concurrency.py` reads the SQL block above and runs it on a temporary database of its own (created and dropped by the test; nothing applied
to the project database). The first session keeps its transaction open until the second is seen waiting on a lock. PostgreSQL 18 locally, default isolation
(read committed). **11 tests, 11 passed**, run 3 times in a row with the same result; the whole data suite, 385 tests, passed with 0 skipped, and ruff was clean.

**What version 5 does (Zaid's three conditions):**
1. **Atomic.** `release_quarantined()` holds the evidence rows of the text (`FOR UPDATE`) until it ends, so the purge **waits** instead of deleting them between the two steps of the release. Chunks and embeddings come back together, or nothing does.
2. **The status the reviewer saw.** The caller passes it (`p_opened_as`). If the block is in another status when the release gets the lock, the call fails and says what changed: `the quarantine of <hash> changed: it was opened as pending, it is attack now (last decision: attack by reviewer-1 at ...)`.
3. **Who, why and the rules.** The release records `decided_by` and `reason` (as before) and, new, `rules_fingerprint` (16 hex digits, passed by the caller from AI's `rules_fingerprint()`; a missing or malformed one is refused). A confirm and a purge write `NULL` there.

| Case | What happened | |
|---|---|---|
| (a) two sessions quarantine the same text | the second waits, then moves nothing (returns 0); one block, evidence once; **the second rule is not recorded** | holds, unchanged |
| (b) `confirm` first, a `release` opened as `pending` waiting | the release is **refused** with the message above; the block stays `attack`, the evidence stays | **changed from version 4**, where the release overrode the confirm without the second reviewer seeing it |
| (b) a `release` opened as `attack`, after a confirm | succeeds: `false_positive`, both decisions logged | holds |
| (b) `release` first, `confirm` waiting | the confirm is refused (`no pending quarantine`) | holds |
| a release records who, why and the fingerprint | the newest log row has `reviewer-2`, the reason and the fingerprint | holds |
| a release with a malformed fingerprint | refused; nothing changed | holds |
| a release whose embeddings cannot be restored (one vector of the wrong size, put in the evidence by the test) | the call fails; no chunk is restored, the status and the evidence are as before | holds |
| (c) purge of an expired block first, `release` waiting | the release is refused (`... it was opened as pending, it is expired_undecided now`) | holds |
| (c) `release` of an expired block first, purge waiting | the purge changes nothing | holds |
| (c) purge of an **old attack** first (not committed), `release` waiting | the release waits, then **restores nothing** (returns 0): the block is lifted, the decision is logged, **the page must be fetched again** | **changed from version 4**, which restored the 2 chunks |
| (c) purge of an old attack **while a release is stopped between its steps** | the purge **waits**; the release returns 2, chunks **and** embeddings are back (2 and 2), the evidence is gone, the purge then returns 0 | **the defect of 1 December is closed** |

**The defect of 1 December.** In version 4 the same last test showed a release that reported 2 chunks restored while they came back without embeddings, because the purge
deleted the evidence between the two reads. That test was named `test_DEFECT_...` and asserted the wrong behaviour; it is now the last row above and asserts the right one.

**Checks that these tests can fail:** run against the version-4 SQL (the tests as committed first), **9 of the 11 failed and 2 passed**; all nine failures were `function knowledge.release_quarantined(unknown, ...) does not exist`, because the signature is new, so that run shows the tests need the new function, not that each behaviour was wrong before. Then, with version 5 **minus the one line** that locks the evidence rows, **the two purge-versus-release tests failed and the other 9 passed**: that line is what closes the defect.

**What the fix costs.** A release that starts after a purge of an old attack restores nothing (row 10), where version 4 restored the chunks; this is the documented behaviour when the text was purged, but it is a visible change for a reviewer who releases at that moment. The caller must now pass two more values.

**Limits:** two sessions only. **Two reviewers releasing the same text at once was not tried.** No crawl or pipeline running beside them; no database roles; no large table; no stress run with random timing, so other overlaps may exist; a caller that changed `chunks` earlier in the same transaction was not tried; the quarantine of version 4 without the `quarantine_findings` changes (the table is still not in the SQL); `confirm_quarantined` still does not record a fingerprint. **The wrong-size vector in the atomic test is a way to make the insert fail; it is not a model of a real loss.** The whole proposal is **not applied**; Backend has not approved it, and AI's approval has conditions (above).

Version 3 ran on 27 November on a throwaway database loaded with the real `db/schema-draft.sql` and `db/knowledge_views.sql`, inside one transaction that was rolled back; the database was dropped and the project database was not touched.
Checked (47 checks): the emergency step; automatic removal of both pages' rows, out of both views; a blocked insert refused; **no state change without a recorded decision**, no deleting a block, no new block already released, no release without a reviewer or a reason; release puts chunks and vectors back identical and records who, when and why; the log cannot be edited or deleted; release only into a current page; attack recorded, its text kept at 29 days and deleted at 30, the block still refusing it; a mistaken attack released with both decisions kept; unreviewed text deleted at 30 days; overdue from the third business day over a Friday and Saturday; `PUBLIC` cannot execute the four functions.


## Open points

Answered on 29 November: the reviewer is Zaid, backup Youssef; unreviewed text is deleted at 30 days and is not put back; the rebuild job runs the screen; two business days are Cairo days with Friday and Saturday off. Answered on 30 November: `screen_block` per sentence, any finding takes the whole chunk, and what is recorded.

**AI reviewer:** may a block that expired without a decision ever be lifted (here: no); whether an attack's 30 days count from the removal (here) or from the decision; when the backup takes over; whether the whole page should leave too; `whole=False` for table rows; a text flagged on one page and not on another; when the newer `injection_guard.py` reaches `main`.
**Backend:** the tables and their migration, `quarantine_findings` included; the owner of the two `SECURITY DEFINER` functions; the purge for the job's role; a database role for the AI reviewer, the only one that may call `confirm_quarantined` and `release_quarantined` (the functions may then need `SECURITY DEFINER`); a role for the purge job, the only one that may call `purge_quarantine`.
**DevOps:** how the reviewer is told; scheduling the purge.
