# DE-13 and DE-16: scope, what exists, what is missing

Status: **a reading of the repository on 30 November 2026. No code, no schema.** Sources: [de-task-plan.pdf](de-task-plan.pdf) (the text quoted below), the code in
`data/`, [data-architecture.md](data-architecture.md), [p5-plan.md](p5-plan.md), and the branches `origin/main` (`1295db5`), `origin/AI` (`c451045`),
`origin/Backend` (`c6abe7d`) and `origin/DevOps` (`cd62e24`). What another department plans but has not committed is **not known** to me.

**Checked again on 10 December 2026, after pull requests #52 to #98:** notes marked **[10 Dec]** say what is no longer true. Nothing else was re-checked.

## DE-13: privacy

### What the plan asks (quoted)

| | |
|---|---|
| Task | "Privacy: personal data in requests, user data deletion, retention enforcement" |
| Done when | "Deletion request removes user data within the agreed time" |
| Needs | BE-04 ("Authentication: email and OAuth (GitHub / Google), user and admin roles") |
| Phase | P3, weeks 11 to 13 |
| Go-live check (section 8) | "Backups restored successfully; data deletion works" (DE + OPS; evidence DE-13, DE-14, OPS-12) |

The three parts are different work: **(1)** personal data in requests, **(2)** user data deletion, **(3)** retention enforcement.

### What exists

**(1) Personal data in requests**
- The `knowledge` schema has no column for a user, an email or a request (`db/schema-draft.sql`; the only `user` match is `user_agent`, the crawler's own).
- `data-architecture.md` says user requests and accounts belong to Backend.
- Backend **does store the request text**: `design_runs.request_text` (`backend/app/db/models.py` on `origin/Backend`), with `analyzed` and `user_message` beside it.
  It is not our table.
- AI's tracked evaluation runs keep ids and labels only, never request text (`ai/docs/ai/experiments.md`). That covers evaluation, not production requests.

**(2) User data deletion**
- Nothing in `data/`. [proposals/de-13-user-data.md](proposals/de-13-user-data.md) holds ten questions for Backend; I know of no answer. **[10 Dec: old. Backend answered on 2 December: only domain names should reach DE; their own deletion is not complete; no agreed time is written.]**
- On `origin/Backend` I found **no users table, no authentication and no owner column** on `projects`. So BE-04 is not there yet, as far as that branch shows. **[10 Dec: old. `origin/Backend` now has a `users` table and `owner_id` on projects; it is not on `main`. Whether BE-04 is finished was not checked.]**

**(3) Retention enforcement**, row by row of the retention table in `data-architecture.md`:

| Data | Keep | Code that enforces it | Tested |
|---|---|---|---|
| Raw HTML | 30 days | `storage/jobs.py` (`expire_raw`) | yes, in memory storage (`tests/test_storage.py`) |
| Clean text of a replaced version | until replaced | `pipeline/process.py` | yes |
| Chunks and embeddings of a superseded version | until replaced | `pipeline/process.py`, same transaction | yes |
| Superseded documents | 90 days | `storage/retention.py` | yes (`tests/test_retention.py`) |
| `crawl_runs` | 12 months | `storage/retention.py` | yes (`tests/test_retention.py`) |
| Chunks of an inactive config, embeddings of an inactive version | 7 days after the swap | **none** (the rebuild is a proposal) | - |
| Sources never fetched, or not fetched for 12 months | 12 months (**PROPOSED**) | **none** | - |
| Crawl and pipeline logs | 90 days | **none** in `data/` | - |

`storage/daily.py` (`run_daily_jobs`) chains the storage and retention jobs, but **nothing schedules it** (only tests call it). So no retention rule runs by itself today. **[10 Dec: the command `python -m skillforge_data.daily` now calls it too; still nothing schedules the command.]**

### What is missing

1. A written, agreed **deletion time**. It is in no file I found. **[10 Dec: still true for user data. Content removal requests are answered within 7 days (8 December).]**
2. A list of **which user data can reach Data Engineering** (the answer may be "none"). **[10 Dec: answered by Backend: domain names only. Whether anything checks that is open.]**
3. A **deletion request path**: who sends it, with what identifier. **[10 Dec: for content removal: a GitHub issue template (not in the repository yet) and `remove-url`. For user data: still open.]**
4. The three retention rows with no code, and a **scheduler** for the ones with code.
5. A check of our **logs** for personal data: the code logs URLs (for example `crawler/run.py`, `pipeline/process.py`), and a URL can carry a name or a token in its path or query. Not checked.
6. **Backups**: whether a deleted user's data may stay until the backup expires. `devops/backup/` on `origin/DevOps` has backup, restore and drill scripts; I did not read a deletion rule for them.

**[10 Dec]** Steps below: 13.1 is done (`privacy.md`, on `main`); 13.3 got answers on 2 December; 13.5 is built (`remove-url`, on `main`) and in scope since 8 December, and read by the crawler and the re-fetch job by themselves since 10 December (`remove-url.md`); 13.4 is not done for user data; 13.2 was not re-checked.

### Depends on

| On | What |
|---|---|
| Backend | BE-04; the questions of `de-13-user-data.md`; the retention of `design_runs.request_text` |
| Owner | the agreed deletion time |
| DevOps | a scheduler; log retention; backup retention |
| Frontend, Backend | whether analytics events (DE-12) carry a user key at all: that decides whether our events table is in scope |

### Small steps (proposed order)

| # | Step | Blocked by | Done when |
|---|---|---|---|
| 13.1 | Data map `docs/privacy.md`: every store DE writes (tables, buckets, logs), what is in it, how long, which code deletes it | nothing | reviewed by the owner |
| 13.2 | Check what URLs and exception texts reach the logs; remove query strings from log lines if they can carry secrets or names | nothing | a test with such a URL |
| 13.3 | Send Backend the questions again, with one new fact: `design_runs.request_text` exists | Backend | written answers |
| 13.4 | Agree the deletion time | owner, Backend | the number is in `data-architecture.md` |
| 13.5 | "Remove this URL" command with an audit line that holds no personal data (question 9 of the proposal). It needs a deny-list that survives restarts | a decision that takedown is in scope | tests; the page leaves the views and storage |
| 13.6 | Retention for sources not fetched for 12 months | agreement on the PROPOSED row | tests |
| 13.7 | User data deletion in whatever DE holds | 13.3, 13.4, BE-04 | a deletion request removes it within the agreed time (the plan's "Done when") |
| 13.8 | Schedule the daily job and alert when it fails | DevOps | it ran on its own and a forced failure alerted |

## DE-16: data for the optimizer, experiment tracking

### What the plan asks (quoted)

| | |
|---|---|
| Task | "Data for the optimizer and experiment tracking (MLflow)" |
| Done when | "Every optimizer run reproducible from stored data" |
| Needs | AI-23 ("Optimizer: analyze failures, mutate SkillSpec fields, keep the best version (V3)") |
| Phase | P5, after launch |

### What exists

- **No optimizer** and **no MLflow**: I found neither on `origin/main`, `origin/AI`, `origin/Backend` or `origin/DevOps`.
- **AI has its own experiment tracking** (AI-25, `origin/AI`): a registry `ai/evaluation/experiments.yaml`, `python -m evaluation.reproduce` which re-runs offline
  experiments at the commit that produced them and re-scores live ones from id-only tracked runs. It is about **AI's evaluation reports**, not optimizer runs. Whether
  AI wants MLflow beside it is **not known**.
- **Backend has evaluation tables** (`origin/Backend`): `evaluation_tasks` (with `dataset_version`), `evaluation_experiments`, `evaluation_runs` (model, prompt id and
  version, `data_sources`, config, scores, usage), `evaluation_artifacts` (path, hash, URL), `evaluation_scores`.
- **DE's side:** `chunk_config_hash`, `embedding_version`, `pipeline_version` and document content hashes describe how data was made; the benchmark loader
  (`skillforge_data/datasets/`) verifies `dataset_sha256`. The DE-10 tables are a proposal, not applied.

### What is missing

1. AI-23 itself: what a run reads, what it produces, what "reproducible" must mean for it (same scores, or same inputs?).
2. One answer to **who stores a run**: Backend's `evaluation_*` tables, AI's files, MLflow, or a DE schema. Building a fourth place without this would be a mistake.
3. A rule for **data a run used that retention later deletes** (superseded documents after 90 days; old chunks as soon as a page is replaced). Hashes alone cannot
   bring text back.
4. An **MLflow service** (DevOps), and a decision on its storage and backup.

### Depends on

| On | What |
|---|---|
| AI | AI-23; whether MLflow is still wanted beside `evaluation.reproduce` |
| Backend | whether `evaluation_*` is the record of a run, and the link the DE-10 proposal asks for |
| DevOps | the MLflow service |
| DE-10 | versioned datasets that a run can point to |

### Small steps (proposed order)

| # | Step | Blocked by | Done when |
|---|---|---|---|
| 16.1 | Compare AI's registry, Backend's `evaluation_*` columns and what DE holds, field by field; list what is missing to reproduce a run | nothing | a table reviewed by AI and Backend |
| 16.2 | Agree who stores a run, and MLflow yes or no | AI, Backend, DevOps | written decision |
| 16.3 | Define the **data snapshot** of a run: document content hashes, `chunk_config_hash`, `embedding_version`, dataset version | AI-23 | AI agrees it is enough |
| 16.4 | Retention rule for data a run points to (keep a copy, or keep the rows), with its storage cost added to the capacity plan | 16.3; may need a schema change (Backend) | agreed and written |
| 16.5 | Record the snapshot when a run starts | 16.2 to 16.4, AI-23 | tests |
| 16.6 | Reproduce one real run from stored data only | 16.5 | same result by the rule of point 1 (the plan's "Done when") |

No effort or cost figures are given here: I have no basis for them. (`p5-plan.md` has older estimates, marked there as assumptions.)
