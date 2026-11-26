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

## نتيجة ai_real (21 November 2026)

Run once, in a new venv `E:\claude-tmp\ai-venv` (outside the repo), with every cache and temp folder under `E:\claude-tmp\ai-env\` (`UV_CACHE_DIR`, `PIP_CACHE_DIR`, `HF_HOME`, `FASTEMBED_CACHE_PATH`, `SKILLFORGE_MODEL_CACHE`, `TMP`, `TEMP`) and `HF_HUB_OFFLINE=1` for the tests.
Install as in `ai-install.md`: `pip install uv` into the venv (uv was not on the machine), `pip install -e ".[dev]"`, `uv export --locked --no-emit-project --format requirements-txt` from `ai/` (3,600 lines of pinned, hashed requirements), `pip install -r`, `pip install --no-deps -e ../ai`.
`pip check`: **No broken requirements found.** No permission or network failure. Python 3.11.9.

`pytest -m ai_real -rs -v`: **7 passed, 0 failed, 0 skipped** (24.5 s). No change to our code or to `ai/` was needed.

| Test | Result |
|---|---|
| `test_normalise_url_is_ai_s_documented_example` | passed |
| `test_the_default_config_has_the_pinned_fingerprint_and_the_chunking_we_read` (fingerprint `f33bf1b5...5483`, 180/40 words) | passed |
| `test_the_pipeline_config_takes_size_and_overlap_from_ais_config` | passed |
| `test_embedding_version_matches_models_yaml` | passed |
| `test_embed_with_ais_fake_gateway_gives_384_unit_vectors` | passed |
| `test_extract_page_through_the_adapter_gives_our_page` | passed |
| `test_a_url_ai_refuses_is_a_pipeline_error` | passed |

Default run in the data environment: `pytest -q -rs` = **338 passed, 0 skipped, 7 deselected** (`ai_real` still deselected by default). In the AI venv, `tests/test_ai_adapter.py` and `tests/test_datasets.py` also pass (33).

Disk: C: free 7.1 GB before the session's work (5.25 GB when I started, 4.26 GB after creating the venv and exporting the requirements), then 2.84, 2.64, 2.32, 2.54, 1.65 and 1.36 GB. E: 236.9 GB before, 235.6 GB after (about 1.3 GB used there).
The installs went to E: (E: lost only about 1.3 GB), but **C: kept falling while the install was idle and also during the tests, and went below 2 GB**. It is not our install (nothing of ours writes to C:); the likely cause is Docker Desktop, which I started for the database (its disk is on C:).
I stopped all work after the tests. Nothing was deleted to free space.

## Stopped: C: below 2 GB (21 November 2026)

Rule: stop when C: has less than 2 GB free. Measured before Task 1 (the self-review): **C: free 1.97 GB**, so I stopped **before starting Task 1** and did nothing else (no self-review, no learning notes from file 06 on, no status page).
Earlier in the same session C: went 2.39 GB to 0.96 GB while I only wrote markdown files on E: (so something else is eating C:, probably Docker Desktop/WSL; not confirmed).
State when stopped: the learning notes `00` to `04` are committed (`d7ce0c9`, `7c3be71`); `05-storage-dedup-cache-licensing.md` is written but **not committed**; `06` to `12` and `self-review.md` do not exist.

## Stopped on the disk rule (22 November 2026)

C: was **1.86 GB** (under 2 GB) at the start of the task "fix stale references in the analytics proposal". I stopped as the rule says. The doc edit to `docs/proposals/de-12-analytics-events.md` had already been applied in the same command that measured C: (my mistake: I should have checked first); it is **not committed**. Waiting for the user to free space.
