# P6 progress: DE-10 loader, proposals v2, plan refresh (21 November 2026)

Context: PR #32 is open and CI is green; it waits for AI and Data Engineering. **Nothing is pushed in this round** (a push to `Data-Engineering` would enter the PR under review). All commits are local.
Nothing under `ai/`, `.github/`, `devops/`, `compose.yaml`, `db/knowledge_views.sql` or `db/schema-draft.sql` was touched.

## Result per task

| # | Task | Commit | ruff | pytest |
|---|---|---|---|---|
| start | `git fetch` + merge `origin/main` | nothing new ("Already up to date") | - | - |
| 1a | DE-10 loader (`skillforge_data/datasets/`) | `7edf350` | pass | 338 passed, 0 skipped, 7 deselected |
| 1b | DE-10 proposal after AI-04 | `7b3fc48` | pass | same |
| 2 | DE-12 proposal v2 | `a5816da` | pass | same |
| 3 | plan refresh (`p5-plan.md`) | `cff6126` | pass | 338 passed, 0 skipped, 7 deselected |
| 4 | `ai_real` run | **not started: waiting for the owner's go-ahead** (heavy install) | - | - |

## What the seed benchmark 1.0.0 is (from `ai/evaluation/benchmarks/seed/releases/1.0.0/`, read only)

- 9 files: `README.md`, `skills.jsonl` (10), `prompts.jsonl` (140), `rubrics.jsonl` (62), `requests.jsonl` (30), `schemas/{prompts,requests,rubrics,skills}.schema.json`; plus `manifest.json`.
- **`dataset_sha256`** (AI's `dataset.py`, `_dataset_hash`): sha256 of the UTF-8 text with one line `<path>:<file sha256>` per file of `manifest.files`, sorted by path. All 9 files count (README and schemas too); `manifest.json` does not.
- The manifest value is `67bb9b8cb14183181ce8a80a260626e3006a5508a22e5a7523cb464b46b8b605`: **yes**, it is the value you named, and I recomputed it from the files and it matches.

## Decisions I took

- **Loader** reads each file once and hashes the same bytes it parses; refuses missing, changed and unlisted files, a bad manifest and unsafe paths (`..`, absolute, backslash); no network, no state (loading twice is equal). `expected_sha256` is optional for a caller that has a trusted value.
  I did not write a function that inserts into the database: the tables are only a proposal.
- **The 30 labelled requests are not human labels.** They are synthetic ground truth for the Request Analyzer (AI-05). AI's data card says human labels come later as a new MINOR release with a new file. The proposal therefore has a `labels` table for that later release and nothing to store now.
- **A run uses several data sources** (AI's analyzer reports list the seed release and the dev and test files, each with name, version, sha256), so the proposal uses a link table `run_datasets`, not one column. The "Done when" is a deferred constraint trigger: a run cannot be committed without a dataset version.
- **Stored releases are frozen** (updates refused by trigger; a second row with the same `(dataset, version)` is refused by a unique key; a different `dataset_sha256` for an existing version is an error in the loader's caller, because AI says releases are immutable).
- **DE-12:** producer `ai` replaced by `worker` (AI's code runs in the worker); event fields have types; each event needs its producer's yes or no; the file starts with a notice that it is a contract and needs a PR approved by FE and BE. The block list of property names grew (`token`, `comment`, `text`, `url`, `user_agent`).
- The scratch scripts that tested the SQL on throwaway databases are in the session scratchpad, not in the repository. Each ran in a transaction that was rolled back, and the database was dropped.

## Open questions

AI (also in `proposals/de-10-datasets.md`)
1. Who runs the evaluation and writes its result: AI's code (needs a role with `INSERT`), Backend, or DE importing the report files?
2. Should the dev and test files of the analyzer (each with a file sha256) also be dataset versions, or only seed releases?
3. Store the release files in object storage (so a run can be repeated after `ai/` changes) or only the versions table?
4. The human-label release: file name and record shape; is a pseudonym in `labeler_ref` enough?
5. Which keys does a run record to be repeatable (models, prompt versions, seeds)?

Backend / Frontend (also in `proposals/de-12-analytics-events.md`)
6. Backend: is a new schema `analytics` (and `evaluation`) acceptable, who owns migrations, who produces `skill_generated`, what is `actor_key`, where do events go?
7. Frontend: which events do you send, how do you identify a visitor, what must the weekly review answer, is `rating` 1 to 5?

Owner
8. Task 4 needs your go-ahead (see below). C: has 7.1 GB free and E: has 236.9 GB free right now.
