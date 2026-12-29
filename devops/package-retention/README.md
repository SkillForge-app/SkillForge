# Package retention

The job that deletes skill packages from `skillforge-packages`. The bucket is DevOps's to prune: Backend uploads
and signs download links, and never deletes (`data/docs/object-storage.md`, sections 4 and 5).

## Backend marks, the job deletes and reports

Since Backend #146 (`7a20852`), each package row has a lifecycle: `active`, then `pending_deletion`, then `deleted`.

1. Backend marks a row `pending_deletion` and stops signing links to it (`mark_pending_deletion` in
   `backend/app/services/retention_lifecycle.py`).
2. After a **grace period** (20 minutes by default, [below](#the-grace-period)), the job deletes the object, lists
   to confirm it's gone, and reports
   the attempt through Backend's SECURITY DEFINER function `public.report_package_deletion(package_id, attempt_id,
   result)`. `deleted` moves the row to `deleted`. `failed` keeps it `pending_deletion`, and the next run tries
   again. Each attempt counts in `deletion_attempts`.
3. Each attempt gets a fresh `attempt_id`. If the connection breaks during a report, the job sends the report again
   with the **same** `attempt_id`. The function records an attempt once, answers a repeat with the row's status, and
   refuses the same `attempt_id` with a different result.

The job never writes a table, and never updates a package row itself. Its role has no INSERT, UPDATE or DELETE
anywhere, only EXECUTE on that one function.

**A key is deleted only when Backend and the job's own rule agree.** Its row must be `pending_deletion` with
`pending_deletion_at` at least a grace period old, by the database's clock (the function checks its own 15 minutes
again). And
the job's own reading of the same inputs (the rule below) must say the key goes. The job reads the database a second
time just before deleting, and keeps only what both reads agree on: the same key, reason and row.

| Backend's row | The rule | What the job does |
|---|---|---|
| `pending_deletion`, grace over | deletes it | Deletes the object, then reports `deleted` (or `failed`) |
| `pending_deletion`, grace over, object already gone | (any) | Reports `deleted` (`report_absent`). This happens when an earlier run deleted the object but couldn't report it |
| `pending_deletion`, grace over | keeps it | **Holds** the skill (`marked_but_rule_keeps`). Nothing is deleted or reported, and the row stays pending |
| `active`, or marked less than a grace period ago | deletes it | Waits (`waiting` lines). Nothing is deleted |
| `deleted`, object still there | (any) | Keeps it, and notes it (`object_of_deleted_row`) |

### The grace period

Backend stops signing links when it marks a row, but a link it signed just before stays valid for its whole TTL. So
the grace period is **the presigned-link TTL plus a margin**, both from the environment (`.env`, or the shell for a
one-off `run`):

| Setting | Default | What it is |
|---|---|---|
| `PACKAGE_RETENTION_PRESIGN_TTL_SECONDS` | 900 | The longest TTL Backend signs download links for: `DOWNLOAD_TTL_SECONDS` in `backend/app/services/package_storage.py` (900 at `7a20852`). Never set it below Backend's value |
| `PACKAGE_RETENTION_GRACE_MARGIN_SECONDS` | 300 | Room for clock skew and a download that starts just before the link expires |

The default grace is 900 + 300 = 1200 seconds, 20 minutes. Each run logs the grace it uses on its first line:

```json
{"event": "package_retention", "what": "start", "mode": "apply", "grace_seconds": 1200, "grace": "0:20:00", "presign_ttl_seconds": 900, "grace_margin_seconds": 300, "backend_ttl_seconds": 900, "delete_approved": "<run id>", ...}
```

**Invalid settings fail closed.** Each value must be a whole number of seconds above 0 (unset or empty means the
default). The sum must be at least 900 seconds, because `report_package_deletion` refuses any report earlier than 15
minutes after the mark (Backend's `be_retention_results`), and at most 7 days. Anything else, such as a margin of 0, a
negative TTL, `15m`, or 600 + 200, and the run logs `config_error`, reads and deletes nothing, and exits 1. The
schedule refuses to start.

**Backend's own TTL is checked, not trusted.** On every `up`, the one-shot `package-retention-backend-settings` runs in
Backend's image (the one migrate builds and the api runs), asks Backend's code for `DOWNLOAD_TTL_SECONDS`
(`backend.app.services.package_storage`, what `routes/runs.py` signs links with) in a child process, the way the
marking switch is read, and writes the answer to the `package-retention-backend-settings` volume. It has no network,
no secret and no capability. Every run reads that file at start and logs it (`backend_ttl_seconds`):

| Backend's TTL | `--apply` | Dry run |
|---|---|---|
| read, and the grace is at least Backend's TTL + 300 s | goes on | goes on |
| read, and the grace is shorter | `grace_under_backend_ttl` (with `needed_seconds`), exit 1, nothing read or deleted | a `grace_under_backend_ttl` warning, then the plan |
| not read: the file is missing, or the probe could not import Backend's code or found no `DOWNLOAD_TTL_SECONDS` | `backend_ttl_unreadable`, exit 1, nothing read or deleted (fail closed) | a `backend_ttl_unreadable` warning, then the plan |

So if Backend raises `DOWNLOAD_TTL_SECONDS`, deletion stops until `PACKAGE_RETENTION_PRESIGN_TTL_SECONDS` is raised to
match. The probe reads Backend's image as it was when the stack came up; a new Backend image is read again on the
next `up` (compose recreates the probe for a new image). It reads a constant: if Backend ever makes the TTL
configurable, the probe must be given the api's setting too.

## What it deletes

Package keys are `<skill_id>/<version>/<platform>/package.zip`, the final key approved on 8 December 2026. A key is
only a package key if it matches DE's pattern in full: a lower-case UUID, a version from 1 to 2147483647 with no
leading zero, and `claude_code` or `codex`. The job never touches any other key. That includes Backend's provisional
compile keys (`<project_id>/<compilation_id>/<checksum>/package.zip`), `chatgpt` and `generic` packages, and other
buckets.

| Rule | What goes |
|---|---|
| **Retention** | For each skill, the 5 highest *successful* versions stay, and so does every version *in use*. The rule removes the skill's other successful versions, all their platforms together. A version that isn't successful is never removed. Versions are compared as numbers, so 10 comes after 9. This is Backend's rule (`backend/app/services/retention.py`, #123), the one Backend marks by. |
| **Takedown** | Overrides retention. Every version and every platform of a taken-down skill goes, in use or not. |

The rule keeps a whole version in these cases, as Backend's rule does:

- it has a package on another platform (a row or an object);
- an object has no row in the database. It's kept and reported as a note.

Unlike Backend's marking, the rule ignores `deletion_status`. It's the check on Backend's marks, so a version Backend
marked must still be one the rule removes.

## Where it reads from

| Source | What | How |
|---|---|---|
| Backend's database | `skills.taken_down_at`; `skill_versions` (`version_number`, `retention_successful`, `retention_in_use`); `packages` (`id`, `target_platform`, `storage_key`, `deletion_status`, `pending_deletion_at`) | The role `skillforge_package_retention` ([init/db-init.sh](init/db-init.sh)) has SELECT on exactly those columns (plus the join ids), and EXECUTE on `report_package_deletion` (Backend's grant). Its transactions are read-only by default. The job reads in one REPEATABLE READ, READ ONLY transaction for a consistent snapshot, and opens a READ WRITE transaction only for each report. |
| `skillforge-ledger` | The takedowns: Backend's BE-14 `TakedownLedgerEvent` files (`ledger/<yyyy>/<mm>/<event_id>.json`) | List and get only. The job's S3 identity ([init/s3-init.sh](init/s3-init.sh)) has no put, copy or delete there. Even a bug in the job can't change the ledger. |
| `skillforge-packages` | The objects | List, and delete. No get, no put. |

**Why takedowns come from the ledger.** Backend writes the ledger event *before* its database commit. A database
restored from a backup can also lose a takedown that the ledger kept (Backend replays it:
`moderation_ledger.replay_takedown_ledger`). So a takedown counts when its ledger event exists:

| Ledger | Database | What the job does |
|---|---|---|
| event | `taken_down_at` set | The rule removes every version: each goes once Backend has marked its rows |
| event | not taken down | The same, **and holds** the skill (`takedown_not_in_database`): Backend must replay the ledger |
| no event | `taken_down_at` set | Doesn't treat it as a takedown (Backend's code never does this) and **holds** it (`takedown_without_ledger_event`). Retention still applies |

The job reads ledger events strictly. A file it doesn't understand stops the whole run, and nothing is deleted: a
key outside the layout, `schema_version` other than 1, an action other than `takedown`, an `event_id` that doesn't
match the file name, or a `created_at` that isn't UTC or doesn't match the folder. It reads only the event's ids and
time, never the reason.

## Safety

- **Dry run by default.** `run` plans and logs `would_delete` and `would_report_absent` lines. Only `run --apply`
  deletes and reports.
- **Two keys to delete.** `--apply` (and `PACKAGE_RETENTION_APPLY=true`) deletes nothing without
  `PACKAGE_RETENTION_DELETE_APPROVED` ([Turning deletion on](#turning-deletion-on)): it logs `delete_not_approved`,
  reads nothing and exits 1.
- **Backend's TTL, checked.** `--apply` deletes nothing unless the grace is at least Backend's own
  `DOWNLOAD_TTL_SECONDS` + 300 s, and nothing when that TTL couldn't be read ([above](#the-grace-period)).
- **Backend's mark first.** Nothing is deleted unless Backend marked the row `pending_deletion` at least a grace
  period ago, and nothing is reported that the job didn't just delete or confirm gone.
- **A grace it can trust.** Invalid grace settings stop the run before it reads anything (exit 1, `config_error`).
- **Inputs complete, or nothing goes.** If the database, the bucket listing or any ledger file can't be read, the
  run deletes nothing and exits 1. That includes a missing ledger bucket, and a `report_package_deletion` the role
  can't execute. The dry run checks the function too.
- **No function, no run.** If `report_package_deletion` isn't installed at all (a Backend without #146), the run
  skips: the `start` line, then one `skipped` line ("report_package_deletion not installed, skipping"), exit 0,
  nothing read or deleted. The
  schedule stays healthy. It's checked first, before the buckets. A function that exists without Backend's grant is
  still an error (exit 1).
- **Held, not guessed.** A skill whose metadata is incomplete is held: nothing of it is deleted, and the run exits
  3. That covers a version with `retention_successful` or `retention_in_use` NULL, a package row whose
  `storage_key` isn't its final key, or an unknown `deletion_status`. Other skills go ahead.
- **Read twice.** With `--apply`, the job reads the database again just before deleting, and deletes only what both
  plans agree on. A version put in use during the run is not deleted.
- **Reported, every attempt.** A delete that fails, or a key still listed afterwards, is reported `failed`, and the
  run exits 1. A report that fails (the function refuses, or the database can't be reached after 3 tries) also
  means exit 1. The row stays `pending_deletion`, and the next run deletes or reports it again.
- **A ceiling.** If the plan has more than `--max-deletes` deletions (default 1000, or
  `PACKAGE_RETENTION_MAX_DELETES`), the run refuses and deletes nothing. Check the dry run, then raise the limit for
  one run.
- **Confirmed.** After each delete, the job lists the key. A key that is still there is reported `failed`.
- The only delete call in the code names `skillforge-packages`, and the S3 identity can delete nowhere else.

## Running it

Once, from the repo root, with `.env` in place, Backend's tables migrated (`docker compose --profile api up migrate`),
and Backend's source where migrate is built from (`SKILLFORGE_BACKEND_SRC`, default `./backend`):

```bash
bash devops/package-retention/package-retention.sh secrets   # the role's password and the S3 key, in .secrets/ (gitignored)
bash devops/package-retention/package-retention.sh up        # the role, Backend's grant, the S3 identity, the daily schedule
```

**Backend's grant is a deployment step, not a manual one.** On every `up`, after `package-retention-db-init` has
created the role, the one-shot `package-retention-backend-grant` ([init/backend-grant.sh](init/backend-grant.sh)) runs
Backend's own `backend/scripts/retention_permissions.sql` (#146) as the database owner, unchanged. The file comes from
`SKILLFORGE_BACKEND_SRC`, mounted read-only, so it always matches the migrations that made the function. The SQL is
one transaction and idempotent, so later runs change nothing. The schedule starts only after the step exits 0. What it
prints:

| Line | Exit | When |
|---|---|---|
| `package-retention-backend-grant: granted: ...` | 0 | The SQL ran, and the role can execute `report_package_deletion` |
| `package-retention-backend-grant: skipped: ...` | 0 | `report_package_deletion` isn't installed (a Backend without #146). Nothing is granted, and the job skips too |
| an error | 1 | The function is there but the role or Backend's file is missing, the SQL failed (rolled back), or the role still can't execute the function. The schedule doesn't start |

If `SKILLFORGE_BACKEND_SRC` (or `./backend`) doesn't exist, compose stops with an error rather than creating it.
`package-retention-db-init` keeps the grant on every later `up`, and its last line says whether the grant is there.
Until it is, every run exits 1 and deletes nothing.

A run now:

```bash
docker compose -f compose.yaml -f compose.package-retention.yaml run --rm package-retention run            # dry run
docker compose -f compose.yaml -f compose.package-retention.yaml run --rm package-retention run --apply    # deletes
```

**The schedule.** `package-retention-schedule` runs the job once a day at `PACKAGE_RETENTION_AT` (HH:MM UTC, default
05:00). Each run is a dry run unless `PACKAGE_RETENTION_APPLY=true`, exactly. Any other value, such as `True`, `1` or
`yes`, stops the service from starting. The service turns `unhealthy` after a run that didn't exit 0, and stays that
way until a run does. A held skill (exit 3) shows up there too.

### Turning deletion on

`PACKAGE_RETENTION_APPLY=true` alone never deletes. Deletion needs a second setting, `PACKAGE_RETENTION_DELETE_APPROVED`,
holding the **id of the shared integration test run that passed** (a GitHub Actions run id, digits only, such as
`50424655609`). It is unset by default, and it is set **only after the shared integration tests pass and the team
agrees** to switch deletion on, by whoever runs the deployment:

1. The shared integration tests pass; note the run's id.
2. The team agrees, in writing: in the PR or issue that switches deletion on.
3. In the deployment's `.env`: `PACKAGE_RETENTION_APPLY=true` and `PACKAGE_RETENTION_DELETE_APPROVED=<that run id>`;
   then `package-retention.sh up`.

Without it, every `--apply` run (scheduled or by hand) logs `delete_not_approved`, reads nothing, deletes nothing and
exits 1, and the schedule says so when it starts. A value that isn't a run id (`true`, `yes`, `1 `) is a
`config_error`, and the schedule doesn't start. To switch deletion off, remove either setting and run `up` again.

**The run is looked up, every run** (Yousef's follow-up on #162). Before anything is read, the job asks GitHub's public
API (`SkillForge-app/SkillForge`, no token, two or three requests) about that run id. It counts as the approval only if:

- the run exists in this repository;
- it is completed with conclusion `success`;
- it is the shared retention integration test, matched by workflow path: `.github/workflows/package-retention.yml`;
- it was created within the last **7 days** (its `created_at`; one more than 5 minutes in the future, or without a
  date, is refused too), so an old green run can't keep deletion on for good: run the shared integration tests
  again and set the new run's id at least once a week;
- its head commit is on `DevOps` or `main` (GitHub's compare: the branch contains the commit). A PR branch merged with
  a merge commit qualifies; a branch that was never merged, or was squashed or rebased in, doesn't.

When any of that can't be shown, including no network, GitHub's rate limit (60 requests an hour per address without a
token) or a GitHub outage, `--apply` reads nothing, deletes nothing, logs `delete_approval_unverified` with the reason
and exits 1; the next day's run asks again. A dry run logs the same line as a warning and plans as usual. A run with no
approval asks nothing. The job needs outbound HTTPS to `api.github.com` for this (the default compose network has it).
The `start` line carries what was verified (`delete_approval_verified`: run id, workflow, head commit, the branch it is
on, the run's URL; null when not verified) and the API asked (`approval_api`).

`PACKAGE_RETENTION_GITHUB_API` points the job at another API: only test-stack.sh sets it (`-e`, at its stub,
`github_stub.py`). It isn't in compose.package-retention.yaml's environment, so a deployment's `.env` can't set it.

**Exit codes of `run`:** 0 done, or skipped because `report_package_deletion` isn't installed; 1 nothing, or not
everything, deleted because of an error (invalid grace settings included) or because `--apply` was refused (no
approval, or its run not verified, Backend's TTL not read or longer than the grace allows); 3 done, but some skills held.

**Output:** one JSON object per line on stdout (`"event": "package_retention"`), with these `what` values:

- `start`, first, with the mode, `max_deletes`, the grace (`grace_seconds`, `grace`, `presign_ttl_seconds`,
  `grace_margin_seconds`), Backend's TTL (`backend_ttl_seconds`, null when not read) and `delete_approved` (the run
  id, or null);
- `delete_not_approved`, `delete_approval_unverified`, `backend_ttl_unreadable`, `grace_under_backend_ttl`: why
  `--apply` refused (exit 1); all but the first also come as warnings (`"warning": true`) in a dry run;
- `would_delete` or `delete`, then `deleted` (or `delete_failed`), for each key, with its `reason` (`retention` or
  `takedown`) and `package_id`;
- `reported` for each attempt, with `package_id`, `attempt_id`, `result` (`deleted` or `failed`) and the row's new
  `status`; `report_failed` when the function refused or couldn't be reached;
- `would_report_absent` or `report_absent`, for a marked row whose object is already gone;
- `waiting`, for each key the rule removes that Backend hasn't marked yet (or marked less than a grace period ago);
- `held` and `note`, for each skill, with a `reason`;
- `config_error`, `input_error` and `refused`, when the run stops;
- `skipped`, the only line after `start` on a Backend without `report_package_deletion`;
- `summary`, last, with the counts and `exit_code`.

Keys hold ids, version numbers and platforms only.

### Held reasons

| `reason` | What it means | Who acts |
|---|---|---|
| `retention_metadata_incomplete` | A version has `retention_successful` or `retention_in_use` NULL | Backend fills them in |
| `package_row_not_understood` | A row's `storage_key` isn't `<skill_id>/<version>/<platform>/package.zip`, or its `deletion_status` is unknown | Backend |
| `marked_but_rule_keeps` | Backend marked these keys `pending_deletion`, but the rule keeps them (in use, among the 5 highest, incomplete metadata, another platform). Nothing is deleted or reported | Backend and DevOps find out why; Backend sets the row back |
| `takedown_not_in_database` | Ledger event, no `taken_down_at`. The rule still removes the packages, once Backend marks them | Backend replays the ledger |
| `takedown_without_ledger_event` | `taken_down_at` set, no ledger event | Backend and DevOps find out why |
| `takedown_left_other_keys` | A taken-down skill still has keys this job may not delete (another platform) | DevOps and Backend: delete them by hand, or extend the platform list with DE |

## Tests

```bash
python3 -m unittest discover -s devops/package-retention -p 'test_*.py'   # the plan, no containers (CI: ci.yml)
bash devops/package-retention/test-stack.sh                             # a throwaway stack (CI: package-retention.yml)
```

`test-stack.sh` uses its own compose project (`skillforge-pkgret-test`), image tag, ports, secrets and volumes, and
removes them at the end. Set `KEEP=1` to keep them. Postgres gets Backend's real schema from Backend's migrations at
a pinned commit (`BACKEND_REF`, default `7a20852`, #146), and Backend's own `retention_permissions.sql`, run by
`package-retention-backend-grant` as a deployment would (twice, to show it's idempotent, and once more without the
function, to show it skips). It also runs the job with a longer grace and with invalid grace settings, runs
`package-retention-backend-settings` against Backend's image (900 at `7a20852`), and checks each refusal of `--apply`:
no approval, a non-numeric approval, a Backend TTL the grace doesn't cover, and a TTL that wasn't read. Backend's own
`mark_pending_deletion` marks the packages, run from the migrate image. The fixture ([stack_fixture.py](stack_fixture.py))
seeds the tables and the buckets as Backend would, and writes ledger events with `If-None-Match`. It also makes the
marks Backend's code doesn't make yet (takedowns, and marks the rule must refuse), and moves `pending_deletion_at` back
past the grace period. The checks are listed at the top of the script. Results go to `out/test/results.txt`.

## Open points

- **The ledger bucket comes with #120.** Until #120 is merged, `objectstore-init` doesn't create `skillforge-ledger`,
  and every run exits 1 and deletes nothing. The test makes the bucket itself.
- **Backend doesn't mark takedowns.** `mark_pending_deletion` (Backend `7a20852`) marks retention candidates only.
  Until Backend marks a taken-down skill's rows, its packages wait (`waiting` lines), and are not deleted.
- **Nothing calls `mark_pending_deletion` yet.** No job or endpoint in Backend `7a20852` runs it, so no row becomes
  `pending_deletion`, and the job deletes nothing.
- **One skill's NULL metadata stops all marking.** `mark_pending_deletion` raises for the whole database if any
  version's `retention_successful` or `retention_in_use` is NULL. The job holds only that skill.
- **Backend's TTL and the job's are two settings.** If Backend raises `DOWNLOAD_TTL_SECONDS`, raise
  `PACKAGE_RETENTION_PRESIGN_TTL_SECONDS` with it. Since #162's review the job checks it on every run and refuses to
  delete until they fit.
- **Backups keep deleted packages** until the backups expire. After a restore of the bucket alone, the rows say
  `deleted`, and the job keeps those objects (`object_of_deleted_row`). Deleting them again needs a new mark.
