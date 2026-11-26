# Draft amendment to DE-10: link to Backend's evaluation tables (PR #33) instead of repeating them

Status: **draft, 26 November 2026. Nothing is applied and nothing is agreed.** It amends `de-10-datasets.md` (v3), which stays as it is until Backend and AI answer.
Needs approval from **Backend** (their tables and database) and **AI** (reports and releases). Points that depend on an answer are marked **open**.

## What changed since v3

- **Backend merged PR #33** ("evaluation database schema v2", 22 November) **into the `Backend` branch** (not into `main` on 26 November). It creates `evaluation_tasks`, `evaluation_experiments`, `evaluation_runs`, `evaluation_artifacts` and `evaluation_scores`, with no schema name (so in `public`), by Alembic.
- **AI's reply (25 November):** AI runs the evaluation and writes a JSON report (dataset, dataset version, `dataset_sha256`); **Backend writes it to the database**. A run and its datasets are **many to many** (`run_datasets` with a `role`: `test` or `seed`). The release files **stay in Git**; the database keeps **metadata only** (name, version, `dataset_sha256`, path, commit). Human labels come in a later release, owned by Youssef (AI-16).

## Change to the v3 design

| v3 | v4 draft | Why |
|---|---|---|
| `evaluation.runs` (`backend_run_id`, `settings`, `metrics`) | **removed**; the run is `evaluation_runs` (PR #33) | #33 already has `config`, `report_data`, `summary`, `usage`, `gates` and `evaluation_scores` |
| `evaluation.run_datasets` (no role) | kept, points to `evaluation_runs.id`, **adds `role`** | #33 has no link table (`data_sources` is a JSON list) |
| `evaluation.datasets` + `dataset_versions` | one table `dataset_versions` (metadata only), adds `path`, `commit_sha`, `hash_scheme` | #33 has no dataset table; AI listed these fields |
| `evaluation.dataset_files` | **removed** | the files stay in Git; the loader still verifies them from there |
| `evaluation.labels` | **removed for now** | later release (AI-16); the shape of the label file is AI's |
| a writer role for AI's job | **removed** | Backend writes |

## Proposed SQL

Tried on a throwaway database against a copy of the `evaluation_runs` columns this SQL touches (see "Tested"). **Where these two tables live (schema `evaluation` or `public`) and who migrates them (Backend's Alembic or DE's SQL) is open** (Backend question 1).

```sql
CREATE SCHEMA evaluation;

-- One row per version of a dataset used by a run. Metadata only: the content stays in Git.
CREATE TABLE evaluation.dataset_versions (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name           text        NOT NULL CHECK (name ~ '^[a-z0-9][a-z0-9_.-]*$'),
    version        text        NOT NULL CHECK (version ~ '^[0-9]+\.[0-9]+\.[0-9]+$'),
    dataset_sha256 text        NOT NULL CHECK (dataset_sha256 ~ '^[0-9a-f]{64}$'),
    -- how dataset_sha256 was computed: the manifest's hash of a release, or one text file with CRLF turned into LF (PR #41, open)
    hash_scheme    text        NOT NULL CHECK (hash_scheme IN ('manifest-dataset-sha256', 'sha256-lf')),
    path           text        NOT NULL CHECK (btrim(path) <> '' AND path !~ '(^/|\.\.|\\)'),
    commit_sha     text        NOT NULL CHECK (commit_sha ~ '^[0-9a-f]{40}$'),
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (name, version)
);

CREATE FUNCTION evaluation.forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% on % is not allowed: a stored dataset version is frozen', TG_OP, TG_TABLE_NAME;
END $$;
CREATE TRIGGER dataset_versions_frozen BEFORE UPDATE ON evaluation.dataset_versions
    FOR EACH ROW EXECUTE FUNCTION evaluation.forbid_change();

-- Many to many between Backend's runs (PR #33) and dataset versions.
CREATE TABLE evaluation.run_datasets (
    run_id             uuid NOT NULL REFERENCES public.evaluation_runs (id) ON DELETE CASCADE,
    dataset_version_id uuid NOT NULL REFERENCES evaluation.dataset_versions (id),
    role               text NOT NULL CHECK (role IN ('test', 'seed')),
    PRIMARY KEY (run_id, dataset_version_id)
);
CREATE INDEX run_datasets_version_idx ON evaluation.run_datasets (dataset_version_id);
```

- **The foreign key to `evaluation_runs` is open** (Backend question 2): v3 had none because Backend had not named its table.
- **"Done when: every evaluation run records its dataset version" is not enforced by this draft.** v3 used a trigger on DE's own run table. Here the run table is Backend's, and a run is inserted as `queued`, before there is a report. Proposed rule: a run cannot become `completed` without a `run_datasets` row; enforced by a trigger on Backend's table or by Backend's code: **open** (Backend question 3).

## From AI's report to the tables (who writes: Backend)

Field names are those of AI's `report.schema.json` (PR #31). The analyzer reports use `data_sources`: a list of `{name, version, sha256}`, with `hash` added by PR #41.

| Report | Goes to | Note |
|---|---|---|
| `dataset`, `dataset_version`, `dataset_sha256` | `dataset_versions` (`name`, `version`, `dataset_sha256`) + `run_datasets` | the report has no `path`, commit or role: **open** (AI question 1) |
| the whole report | `evaluation_runs.report_data` | |
| `usage` | `evaluation_runs.usage` | |
| `status` | `evaluation_runs.status` | **conflict:** `completed_with_errors` (and the calibration values `passed`, `failed`) are not all allowed by #33's CHECK: **open** (Backend question 4) |
| `models` (answer, judge), `prompts` (two ids with versions) | `evaluation_runs.config`? | **conflict:** #33 has one `model`, one `prompt_id`, one `prompt_version`: **open** |
| `metrics.with_skill.pass_rate`, ... | `evaluation_scores` (`metric_name`, `metric_value`) | the naming of nested metrics is **open** |
| `predictions.jsonl`, report file | `evaluation_artifacts` (`file_path`, `content_hash`) | which hash (raw bytes or LF) is **open** |
| human labels (`prompt_id`, `prompt`, `condition`, `answer`, `rubric_scores`, `reviewer`) | **no table** | `evaluation_scores` is one number per `(run_id, metric_name)` and cannot hold them. Later release (AI-16) |

Two columns of #33 repeat what `run_datasets` records: `evaluation_tasks.dataset_version` (one string) and `evaluation_runs.data_sources` (JSON). Proposal: `run_datasets` is the source of truth. Keeping, filling or dropping those columns is Backend's decision: **open**.

## Tested

On a throwaway database, inside one transaction that was rolled back, then the database was dropped; the project database was not touched. `evaluation_runs` was **a stand-in with only `id` and `status`**, not Backend's migration.
Checked: a valid version and link are accepted; refused: a second row for the same `(name, version)`, an update of a stored version, a bad sha256, a path with `..`, a short commit, a role other than `test` or `seed`, the same dataset version twice for one run, a link to a run that does not exist, deleting a version that a run uses. Deleting a run removes its links.
Not tested: Backend's Alembic migration, roles, any writer.

## Questions for Backend

1. Do `dataset_versions` and `run_datasets` live in a schema `evaluation` or next to your tables, and who writes their migration?
2. Is a foreign key from `run_datasets` to `evaluation_runs.id` acceptable?
3. Who enforces "no `completed` run without a dataset version", and where?
4. Report `status` values against your CHECK, and the two models and two prompts against your single columns: what do you store?
5. Who inserts `dataset_versions`: your writer from the report, or DE's loader after it verified the release (it is the only part that recomputes `dataset_sha256`)?
6. Is #33 final on `main`, and what happens to `dataset_version` and `data_sources`?

## Questions for AI

1. Can the report carry `path`, `commit` and `role` for each dataset?
2. The analyzer also uses dev and test files, each with its own file hash. Are they rows too, and which role is a **dev** file (only `test` and `seed` were named)?
3. Can one dataset version have both roles in one run? (This draft says no.)
4. Are `version` values always `MAJOR.MINOR.PATCH`?
