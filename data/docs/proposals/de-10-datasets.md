# Proposal: versioned evaluation datasets and labels (DE-10), version 3 (after AI-04 and Backend's reply)

> **Backend asked to review these proposals before any pull request is opened** (from Backend's reply). Nothing is opened or applied until they have.

Status: proposal v3 (22 November 2026: Backend's reply, a separate `evaluation` schema accepted **on condition**, see "Who owns what"). **Not applied**. `db/schema-draft.sql` and the views were not changed. First version 17 November 2026; rewritten on the real shape of AI-04 (seed benchmark 1.0.0, PR #25) in the P6 round.
DE-10 in the task plan: *versioned benchmark sets and human labels*. **Done when: every evaluation run records its dataset version.**

**Who must approve: Backend** (a new schema is part of the shared database) **and AI** (they produce the releases and the runs).
After it is applied the local database volume must be reset (`docker compose down -v`, then `up -d`).

## What AI-04 really is (read from `ai/evaluation/benchmarks/seed/releases/1.0.0/`)

A release is an immutable folder, frozen by `python -m evaluation.benchmarks release`:

| File | Content |
|---|---|
| `manifest.json` | `dataset` (`skillforge-seed-benchmark`), `version` (`1.0.0`), `created`, `skillspec_version`, `counts`, `review`, `files` (path to sha256) and `dataset_sha256` |
| `skills.jsonl` | 10 seed skills |
| `prompts.jsonl` | 140 prompts: 80 `test` and 60 `should_not_trigger` (ids like `ai-engineer/tp-3`) |
| `rubrics.jsonl` | 62 rubric items (`critical` = must pass) |
| `requests.jsonl` | 30 **labelled requests** (`kind`, `domain`, `risk`, `targets`): ground truth for AI-05, the Request Analyzer |
| `README.md` | the data card |
| `schemas/*.schema.json` | JSON Schema of each record type (4 files) |

**How AI computes `dataset_sha256`** (`ai/evaluation/benchmarks/dataset.py`, `write_release`, `verify_release` and `_dataset_hash`): sha256 of the UTF-8 text made of one line `<path>:<file sha256>` plus a newline for every file
in the manifest's `files`, **sorted by path**. The list has the 9 files above (README and the four schemas included) and **not** `manifest.json`. Each file digest is the sha256 of its bytes.
I recomputed it: the value in the manifest is `67bb9b8c...b605` and it matches the files. `skillforge_data/datasets/loader.py` does the same, and also refuses a missing file, a file that is not listed, a changed file and unsafe paths.

**The 30 labelled requests are not "human labels".** They are synthetic ground truth for the Request Analyzer, written by the AI team inside the release. AI's data card says the human labels (for calibrating the LLM judge in AI-16) will come
**later as a new MINOR release with a new file**. So at version 1.0.0 there is nothing to store in a `labels` table; the table below is for that later release.

How AI records a run today: the analyzer report (`ai/evaluation/analyzer/reports/*.json`) has `data_sources`: a **list** of `{name, version, sha256}` (the seed release's `dataset_sha256`, plus the dev and test files, each with the sha256 of the file). So a run uses
**several** data sources, not one: the schema below is a link table, not one column.

## Design

- `datasets` and `dataset_versions`: one row per release, with `dataset_sha256` from the manifest. Frozen: never updated.
- `dataset_files`: the 9 files with their verified sha256 (and the key of the bytes in object storage, question 3).
- `runs` and `run_datasets`: a run is committed only with at least one dataset version (a deferred constraint trigger: this is the "Done when", enforced by the database).
- `labels`: for the later human-label release; keyed by AI's stable item id (`ai-engineer/tp-3`), so no table of items is needed (the items stay in the stored JSONL).
- **Checking the sha256 at load time:** `load_release(folder)` verifies every file and `dataset_sha256` first and raises `DatasetError` on any difference; only a verified release is inserted. Inserting an existing `(name, version)` with the same sha256 is a no-op;
  with a **different** sha256 it is an error (releases are immutable: AI must publish a new version). The loader needs no network. Later the caller can pass `expected_sha256` (the value recorded with a run) to refuse a release that changed.

## Proposed SQL (a separate schema `evaluation`)

```sql
CREATE SCHEMA evaluation;

-- One row per dataset family, e.g. 'skillforge-seed-benchmark' (manifest.json "dataset").
CREATE TABLE evaluation.datasets (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text        NOT NULL UNIQUE CHECK (name ~ '^[a-z0-9][a-z0-9_.-]*$'),
    description text        NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- One row per frozen release (manifest.json). Never updated: a change is a new MINOR version made by AI.
CREATE TABLE evaluation.dataset_versions (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id       uuid        NOT NULL REFERENCES evaluation.datasets (id),
    version          text        NOT NULL CHECK (version ~ '^[0-9]+\.[0-9]+\.[0-9]+$'),
    dataset_sha256   text        NOT NULL CHECK (dataset_sha256 ~ '^[0-9a-f]{64}$'),
    released_at      date        NOT NULL,                       -- manifest.json "created"
    skillspec_version text,
    counts           jsonb       NOT NULL DEFAULT '{}'::jsonb,   -- manifest.json "counts", as AI writes it
    review           jsonb       NOT NULL DEFAULT '{}'::jsonb,   -- manifest.json "review"
    loaded_at        timestamptz NOT NULL DEFAULT now(),         -- when DE verified and stored it
    UNIQUE (dataset_id, version),
    UNIQUE (dataset_id, dataset_sha256)
);

-- The files of a release, with the sha256 the loader checked. object_key points to the bytes in object storage (question 3).
CREATE TABLE evaluation.dataset_files (
    dataset_version_id uuid   NOT NULL REFERENCES evaluation.dataset_versions (id) ON DELETE CASCADE,
    path               text   NOT NULL CHECK (path !~ '(^/|\.\.|\\)' AND path <> 'manifest.json'),
    sha256             text   NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    size_bytes         bigint NOT NULL CHECK (size_bytes >= 0),
    record_count       integer CHECK (record_count >= 0),         -- lines of a .jsonl file, NULL for the others
    object_key         text,
    PRIMARY KEY (dataset_version_id, path)
);

-- Labels that come later (AI-16: human labels as a new MINOR release). item_key is AI's stable id, e.g. 'ai-engineer/tp-3'.
CREATE TABLE evaluation.labels (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_version_id uuid        NOT NULL REFERENCES evaluation.dataset_versions (id),
    item_key           text        NOT NULL CHECK (btrim(item_key) <> ''),
    label_kind         text        NOT NULL CHECK (label_kind IN ('human', 'judge')),
    value              jsonb       NOT NULL,
    labeler_ref        text,                                      -- a pseudonym or a role, never a name or an email
    created_at         timestamptz NOT NULL DEFAULT now(),
    superseded_by      uuid REFERENCES evaluation.labels (id)
);

-- The evaluation side of a run. The run itself (who, when, status, how long, the code version) is Backend's and stays in Backend's schema:
-- this row points to it by ID and does not copy it. NO foreign key across schemas until Backend names its table (question B4).
CREATE TABLE evaluation.runs (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    backend_run_id uuid        NOT NULL UNIQUE,                   -- the ID of the run in Backend's schema; its data is not repeated here
    run_kind       text        NOT NULL CHECK (btrim(run_kind) <> ''),
    settings       jsonb       NOT NULL DEFAULT '{}'::jsonb,      -- only what is specific to the evaluation (AI decides the keys)
    metrics        jsonb       NOT NULL DEFAULT '{}'::jsonb,      -- the evaluation result; AI decides its shape
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- Which dataset versions a run used. AI's reports list several (the seed release plus the dev and test files), so it is a link table.
CREATE TABLE evaluation.run_datasets (
    run_id             uuid NOT NULL REFERENCES evaluation.runs (id) ON DELETE CASCADE,
    dataset_version_id uuid NOT NULL REFERENCES evaluation.dataset_versions (id),
    PRIMARY KEY (run_id, dataset_version_id)
);

-- The "Done when": a run cannot be committed without at least one dataset version.
CREATE FUNCTION evaluation.require_run_dataset() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM evaluation.run_datasets WHERE run_id = NEW.id) THEN
        RAISE EXCEPTION 'evaluation run % has no dataset version', NEW.id;
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER runs_need_dataset AFTER INSERT ON evaluation.runs
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION evaluation.require_run_dataset();

-- Frozen: a stored release (version row and files) is never changed; the only way out is deleting the whole dataset version by hand.
CREATE FUNCTION evaluation.forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% on % is not allowed: a stored release is frozen', TG_OP, TG_TABLE_NAME;
END $$;
CREATE TRIGGER dataset_versions_frozen BEFORE UPDATE ON evaluation.dataset_versions
    FOR EACH ROW EXECUTE FUNCTION evaluation.forbid_change();
CREATE TRIGGER dataset_files_frozen BEFORE UPDATE ON evaluation.dataset_files
    FOR EACH ROW EXECUTE FUNCTION evaluation.forbid_change();
```

## Who owns what, and who writes

Backend accepted a separate `evaluation` schema **on one condition: the runs table points to Backend's run by ID, without repeating its data, and each schema is clearly responsible for its own data.** So:

| Data | Owner (decides the shape) | Writes | Reads |
|---|---|---|---|
| The run itself (status, times, who started it, code version) | **Backend** (their schema) | Backend | everyone |
| `evaluation.runs` (`backend_run_id`, `settings`, `metrics`) and `run_datasets` | **DE** owns the tables, **AI** owns the meaning of `settings` and `metrics` | AI's evaluation job (a role with `INSERT` only), question A1 | DE, AI, Backend |
| `evaluation.datasets`, `dataset_versions`, `dataset_files` | **DE** | the DE loader only, after it verified the release | everyone |
| The release files (`manifest.json`, `*.jsonl`) | **AI** (immutable releases) | AI, in git | DE loader |
| `evaluation.labels` | **DE** owns the table, **AI** owns the label format | AI or DE import of the later release | everyone |

The relation: `evaluation.runs.backend_run_id` = the ID of Backend's run (one to one, `UNIQUE`). `evaluation.runs` has no run status, no start or end time and no code version, because those are Backend's. **The changed `runs` table above was not run on any database**; the 'Tested' section below describes the v2 shape, where `runs` kept its own times and status.

## Tested (P6 round, on the v2 shape of `runs`)

On a throwaway database (created, used inside one transaction that was rolled back, then dropped; the real database was not touched), loading the **real** release 1.0.0 through the loader:
9 files stored with their sha256; a second version with the same number is refused (unique); a bad sha256 and a path with `..` are refused (CHECK); updating a version or a file is refused (trigger);
a run with no dataset version is refused at commit; a run with its dataset version is accepted; a dataset version used by a run cannot be deleted; a label can be added to a stored version.
The script is not in the repository (a scratch file); the loader has its own tests in `tests/test_datasets.py` (17, including the real files).

## Questions for AI

1. **Who runs the evaluation and writes the result?** Today your harness writes a JSON/Markdown report in `ai/evaluation/.../reports/`. Should AI's code insert into `evaluation.runs` and `evaluation.run_datasets` (it needs a database role with `INSERT`), or does Backend do it, or does DE import your report files?
2. Are the files the whole truth about a run's data? Your reports list several sources (`seed` release, `dev`, `test` files with `name`, `version`, `sha256` of the file). Should those other files become dataset versions too (a `sha256` of one file instead of `dataset_sha256`), or only the seed releases?
3. **Storage:** should DE store the release **files** in object storage (immutable, key under `datasets/<name>/<version>/<path>`) with a table of versions (this proposal), or only the table and read the files from `ai/` in git? Object storage means a run can be repeated after `ai/` changes.
4. The human labels release (MINOR, "a new file"): what is the file name and the record shape (per item: score, per criterion, who)? We do not store names; is a pseudonym or a role in `labeler_ref` enough?
5. Do you want the database to refuse a second release with the same `(name, version)` but another `dataset_sha256` (yes in this draft)? It matches your rule that a committed release is never edited in place.
6. What else does a run record to be repeatable (model ids, prompt versions, seeds)? `settings jsonb` is open; tell us the keys so we can validate them.

## Questions for Backend

0. **Which table is "the run" on your side, and what is its ID type?** I need it to write `backend_run_id` and to decide later whether a foreign key across schemas is acceptable to you (the draft has none).

1. A new schema `evaluation` next to `knowledge`: acceptable, or somewhere else?
2. Who owns migrations (which tool)? The draft is plain SQL.
3. Roles: one for AI's evaluation job with `INSERT` on `runs` and `run_datasets`, read access elsewhere.

## Not proposed

An API for datasets, a labeling tool, and storing the generated skills of a run (they are Backend's `packages`).
