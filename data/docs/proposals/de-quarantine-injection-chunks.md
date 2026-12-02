# Proposal: quarantine chunks with a prompt injection

Status: **draft, version 4, 29 November 2026, with AI's screening decision of 30 November (below). Nothing is applied, and the SQL below does not yet hold that decision.** It adds three tables in `knowledge`: **Backend and AI (Zaid) must approve**. See "Tested" for what was tried and its limits.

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

## What changes in the proposed tables (described, not applied)

The SQL below keeps **one `rule` per block** and nothing else about the findings. For the decision it would need:

| Change | Why |
|---|---|
| a new table `knowledge.quarantine_findings` (`content_hash` references the block, `rule`, `sentence` integer, `sentence_sha256` 64 hex, `severity`, `rules_fingerprint` 16 hex, `found_at`), append only like the review log | several findings per chunk; they must outlive the stored text. `severity` is **DE's addition**, to let the reviewer sort |
| `quarantine_blocks.rule`: drop it, or keep it as "the first finding" | one value cannot hold several findings (**DE proposes** dropping it) |
| `quarantine_content(p_content_hash, p_rule)` takes the findings (jsonb) and the fingerprint instead of one rule, and writes both rows in the same transaction | no block without its findings |
| `revoke` and role grants cover the new table | same as the others |

The findings belong to a text, so the same chunk text on several pages has one set. **The result can differ by page**, because `source_hosts` is the page's
own site: a text may be flagged on one page and not on another, while a block removes it everywhere. **Open (AI).** The new table is a fourth table for the
backup, the restore drill and a rebuild. The 60 checks under "Tested" ran **without** any of these changes.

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
- **Automatic removal:** a DE job (not written) runs AI's screen over stored chunks as described above and calls `quarantine_content()` for **every chunk with a finding**. In the rebuild it runs before the swap; between rebuilds: **open (AI)**.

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

-- Automatic removal. Returns the number of chunk rows moved; 0 = nothing there, or the reviewer called this text a false positive.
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

-- The reviewer: it is an attack. It stays blocked.
CREATE FUNCTION knowledge.confirm_quarantined(p_content_hash text, p_decided_by text, p_reason text)
RETURNS void LANGUAGE plpgsql AS $$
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
RETURNS integer LANGUAGE plpgsql AS $$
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

REVOKE EXECUTE ON FUNCTION knowledge.quarantine_content(text, text), knowledge.confirm_quarantined(text, text, text),
    knowledge.release_quarantined(text, text, text, text, text), knowledge.purge_quarantine(timestamptz) FROM PUBLIC;
```

## The jobs (proposed, not written)

| Job | When | What it runs |
|---|---|---|
| screen stored chunks | in the rebuild job, before the swap (AI's decision); also after a new AI rule set without a rebuild (**open: AI**) | `screen_block` per chunk; for a chunk with any finding, `quarantine_content` once, with its findings and `rules_fingerprint()` (signature to change, see above) |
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
- The backup, the restore drill and a rebuild must include **all three** tables, or the text comes back.

## Tested

**Version 4 ran on 29 November: 60 checks, all PASS.** On a throwaway database loaded with the real `db/schema-draft.sql` and `db/knowledge_views.sql`, with the proposal inside one transaction that was rolled back (after the rollback the three tables did not exist); the database was then dropped and the project database was not used.
It repeats the checks of version 3 below, except the old rule for unreviewed text, and adds: a block with no decision is not expired at 29 days; at 30 days its 2 evidence rows are deleted, the status is `expired_undecided` and one log row with its own reason is written; the chunks are not put back; insert, release and confirm are refused; the automatic job does not take the text again; a second purge adds nothing; no forged log row moves it to `false_positive` or `attack`; `expired_undecided` needs its log row and cannot follow `attack`; the purge never expires a reviewed or released block; between day 30 and the purge run a reviewer can still release.

**Limits of this test:**
- **Two sessions at once** were not part of these 60 checks: see "Two sessions at once" below (1 December).
- **The real pipeline was not run against the trigger** that refuses a blocked chunk: the tests insert rows with SQL.
- **The owner of the database (or a superuser) can disable the triggers**, and `TRUNCATE` is not covered. The triggers guard against mistakes, not against that role.
- Also not tried: database roles, speed on a large table, the screening job (not written). The 30 days were simulated with the `p_now` argument and by moving `quarantined_at`.

### Two sessions at once (1 December 2026): one defect found

`data/tests/test_quarantine_concurrency.py` reads the SQL block above and runs it on a temporary database of its own (created and dropped by the test; nothing applied
to the project database). The first session keeps its transaction open until the second is seen waiting on a lock. PostgreSQL 18 locally, default isolation
(read committed). 7 tests, run 5 times in a row with the same result.

| Case | What happened | |
|---|---|---|
| (a) two sessions quarantine the same text | the second waits, then moves nothing (returns 0); one block, evidence once; **the second rule is not recorded** | holds |
| (b) `confirm` first, `release` waiting | the release then succeeds: the block ends `false_positive`, both decisions logged | allowed by the design, but **the second reviewer never saw the first decision** |
| (b) `release` first, `confirm` waiting | the confirm is refused (`no pending quarantine`) | holds |
| (c) purge of an expired block first, `release` waiting | the release is refused; the block stays `expired_undecided` | holds |
| (c) `release` of an expired block first, purge waiting | the purge changes nothing | holds |
| (c) purge of an **old attack** first (not committed), `release` waiting | the release restores chunks and embeddings | holds |
| (c) purge of an **old attack** **between the two reads of a `release`** | **the release reports 2 chunks restored, the chunks come back without embeddings, the evidence is gone** | **defect** |

**The defect.** `purge_quarantine()` deletes the evidence of an attack that is 30 days old **without locking its block**, and `release_quarantined()` reads the evidence in
two statements. If the purge commits between them, the vectors are lost: the chunks are stored, no view that joins `embeddings` shows them, and the call reports success.
The test forces the moment with a third session that holds the `embeddings` table; without it the window is small but real. The test **asserts today's behaviour**
(its name starts with `test_DEFECT`), so that CI stays green and fails when the SQL changes.

**Suggested fix, not applied to the SQL above (to decide with the approval of the tables):** in `release_quarantined()`, right after the block is locked:

```
PERFORM 1 FROM knowledge.chunk_quarantine WHERE content_hash = p_content_hash FOR UPDATE;
```

Tried once for each of the two (c) cases of an old attack, on temporary databases, with a script that is not in the repository: with a paused release the purge waits and
everything comes back (2 chunks, 2 embeddings). **It also changes a result:** when the purge starts first, the release waits and then restores **nothing** (returns 0,
the page must be fetched again), where today it restores the 2 chunks.

**Limits:** two sessions only; no crawl or pipeline running beside them; no database roles; no large table; no stress run with random timing, so other overlaps may
exist; a caller that changed `chunks` earlier in the same transaction was not tried; version 4 as written, without the `quarantine_findings` changes.

Version 3 ran on 27 November on a throwaway database loaded with the real `db/schema-draft.sql` and `db/knowledge_views.sql`, inside one transaction that was rolled back; the database was dropped and the project database was not touched.
Checked (47 checks): the emergency step; automatic removal of both pages' rows, out of both views; a blocked insert refused; **no state change without a recorded decision**, no deleting a block, no new block already released, no release without a reviewer or a reason; release puts chunks and vectors back identical and records who, when and why; the log cannot be edited or deleted; release only into a current page; attack recorded, its text kept at 29 days and deleted at 30, the block still refusing it; a mistaken attack released with both decisions kept; unreviewed text deleted at 30 days; overdue from the third business day over a Friday and Saturday; `PUBLIC` cannot execute the four functions.


## Open points

Answered on 29 November: the reviewer is Zaid, backup Youssef; unreviewed text is deleted at 30 days and is not put back; the rebuild job runs the screen; two business days are Cairo days with Friday and Saturday off. Answered on 30 November: `screen_block` per sentence, any finding takes the whole chunk, and what is recorded.

**AI reviewer:** may a block that expired without a decision ever be lifted (here: no); whether an attack's 30 days count from the removal (here) or from the decision; when the backup takes over; screening between two rebuilds; whether the whole page should leave too; `whole=False` for table rows; a text flagged on one page and not on another; when the newer `injection_guard.py` reaches `main`.
**Backend:** the tables and their migration, now with `quarantine_findings`; a database role for the AI reviewer, the only one that may call `confirm_quarantined` and `release_quarantined` (the functions may then need `SECURITY DEFINER`).
**DevOps:** how the reviewer is told; scheduling the purge.
