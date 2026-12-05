# Draft amendment to DE-10: link to Backend's evaluation tables (PR #33) instead of repeating them (v5)

Status: **draft v5, 2 December 2026** (v4: 26 November, renamed from `de-10-datasets-v4-draft.md`). **Nothing is applied.** v5 follows Backend's answers (below); it amends `de-10-datasets.md` (v3), which stays as it is.
Needs approval from **Backend** (their tables and database) and **AI** (reports and releases). Points that depend on an answer are marked **open**.

## Backend's answers (2 December 2026) and what v5 changes

| Backend's answer | Effect in this file |
|---|---|
| `dataset_versions` and `run_datasets` live in schema **`public`**, and **Backend writes the migration, with Alembic** | the SQL below has no `CREATE SCHEMA` and no `evaluation.` prefix; it is **a reference for Backend's migration, not DE's SQL** |
| A foreign key from `run_datasets.run_id` to `public.evaluation_runs(id)` | kept in the SQL |
| `run_datasets` is the **primary source** of which datasets a run used | as proposed |
| **Backend prevents `completed` without a dataset** | no trigger of ours; Backend's code enforces it (how, and whether in the database: not said in the answer) |
| The **current statuses stay**; the details of the harness go in `report_data` | no new status values; the conflicts listed in "From AI's report" about `status` and the models/prompts are answered this way (the exact fields inside `report_data`: **open**) |
| `evaluation_tasks.dataset_version` and `evaluation_runs.data_sources` **do not change** | kept as they are, not filled or dropped by us |
| `path`, `commit` and `hash` come from a **trusted source** | which source is the trusted one is **not stated** in the answer I was given: **open** |
| **Who inserts `dataset_versions` stays open** | our proposal: DE's loader checks `dataset_sha256` against the release in Git, and **Backend writes the row**; not agreed |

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

Tried on a throwaway database against a copy of the `evaluation_runs` columns this SQL touches (see "Tested"). **Answered: they live in `public` and Backend migrates them with Alembic (v5).** The SQL below was changed from schema `evaluation` to `public` on 2 December and **that version was not run**: the test below ran the `evaluation` version.

```sql
-- One row per version of a dataset used by a run. Metadata only: the content stays in Git.
CREATE TABLE public.dataset_versions (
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

CREATE FUNCTION public.dataset_versions_forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% on % is not allowed: a stored dataset version is frozen', TG_OP, TG_TABLE_NAME;
END $$;
CREATE TRIGGER dataset_versions_frozen BEFORE UPDATE ON public.dataset_versions
    FOR EACH ROW EXECUTE FUNCTION public.dataset_versions_forbid_change();

-- Many to many between Backend's runs (PR #33) and dataset versions.
CREATE TABLE public.run_datasets (
    run_id             uuid NOT NULL REFERENCES public.evaluation_runs (id) ON DELETE CASCADE,
    dataset_version_id uuid NOT NULL REFERENCES public.dataset_versions (id),
    role               text NOT NULL CHECK (role IN ('test', 'seed')),
    PRIMARY KEY (run_id, dataset_version_id)
);
CREATE INDEX run_datasets_version_idx ON public.run_datasets (dataset_version_id);
```

- **The foreign key to `evaluation_runs` is accepted by Backend** (v4 had it open).
- **"Done when: every evaluation run records its dataset version" is not enforced by this file.** v3 used a trigger on DE's own run table. The run table is Backend's, and a run is inserted as `queued`, before there is a report. **Backend answered that it prevents `completed` without a dataset**; this is theirs to build and to show: nothing here proves it.

## From AI's report to the tables (who writes: Backend)

Field names are those of AI's `report.schema.json` (PR #31). The analyzer reports use `data_sources`: a list of `{name, version, sha256}`, with `hash` added by PR #41.

| Report | Goes to | Note |
|---|---|---|
| `dataset`, `dataset_version`, `dataset_sha256` | `dataset_versions` (`name`, `version`, `dataset_sha256`) + `run_datasets` | the report has no `path`, commit or role: **open** (AI question 1) |
| the whole report | `evaluation_runs.report_data` | |
| `usage` | `evaluation_runs.usage` | |
| `status` | `evaluation_runs.status` | #33's CHECK does not allow `completed_with_errors` or the calibration values `passed`, `failed`. **Backend: the current statuses stay**, so what happens to those AI values is **open** |
| `models` (answer, judge), `prompts` (two ids with versions) | `evaluation_runs.report_data` | #33 has one `model`, one `prompt_id`, one `prompt_version`. **Backend: the details of the harness go in `report_data`**; the columns keep their meaning |
| `metrics.with_skill.pass_rate`, ... | `evaluation_scores` (`metric_name`, `metric_value`) | the naming of nested metrics is **open** |
| `predictions.jsonl`, report file | `evaluation_artifacts` (`file_path`, `content_hash`) | which hash (raw bytes or LF) is **open** |
| human labels (`prompt_id`, `prompt`, `condition`, `answer`, `rubric_scores`, `reviewer`) | **no table** | `evaluation_scores` is one number per `(run_id, metric_name)` and cannot hold them. Later release (AI-16) |

Two columns of #33 repeat what `run_datasets` records: `evaluation_tasks.dataset_version` (one string) and `evaluation_runs.data_sources` (JSON). **Backend: `run_datasets` is the primary source and these two columns do not change.** Until they are filled by something, the three places can disagree: what keeps them equal is **open**.

## Tested

On a throwaway database, inside one transaction that was rolled back, then the database was dropped; the project database was not touched. `evaluation_runs` was **a stand-in with only `id` and `status`**, not Backend's migration.
Checked: a valid version and link are accepted; refused: a second row for the same `(name, version)`, an update of a stored version, a bad sha256, a path with `..`, a short commit, a role other than `test` or `seed`, the same dataset version twice for one run, a link to a run that does not exist, deleting a version that a run uses. Deleting a run removes its links.
Not tested: Backend's Alembic migration, roles, any writer.

## Questions for Backend (answers of 2 December in the table at the top)

1. ~~Schema and migration~~ **answered:** `public`, Alembic, Backend.
2. ~~Foreign key~~ **answered:** yes.
3. ~~Who enforces "no `completed` run without a dataset version"~~ **answered:** Backend. **Open:** where (code or database) and how it is tested.
4. ~~Statuses, models, prompts~~ **answered:** the current statuses stay, the details are in `report_data`. **Open:** what is done with `completed_with_errors`, `passed` and `failed`, and the field names inside `report_data`.
5. **Open:** who inserts `dataset_versions`: your writer from the report, or DE's loader after it verified the release (it is the only part that recomputes `dataset_sha256`)? Our proposal: the DE loader verifies `dataset_sha256`, Backend writes the row.
6. ~~`dataset_version` and `data_sources`~~ **answered:** they do not change. **Open:** is #33 final on `main`? (not in the answer I was given)
7. **Open:** which source is the trusted one for `path`, `commit` and `hash`?

## Questions for AI (no answer recorded in this file)

1. Can the report carry `path`, `commit` and `role` for each dataset?
2. The analyzer also uses dev and test files, each with its own file hash. Are they rows too, and which role is a **dev** file (only `test` and `seed` were named)?
3. Can one dataset version have both roles in one run? (This draft says no.)
4. Are `version` values always `MAJOR.MINOR.PATCH`?
