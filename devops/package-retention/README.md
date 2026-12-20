# Package retention

The job that deletes skill packages from `skillforge-packages`. The bucket is DevOps's to prune: Backend uploads
and signs download links, and never deletes (`data/docs/object-storage.md`, sections 4 and 5).

## Backend marks, the job deletes and reports

Since Backend #146 (`7a20852`), each package row has a lifecycle: `active`, then `pending_deletion`, then `deleted`.
Backend #156 (`57b8fb9`, a draft) adds administrative holds, the 30-day takedown policy and a marking worker
(off unless its `RETENTION_MARKING_ENABLED=true`).

1. **Backend marks** a row `pending_deletion` and stops signing links to it (`mark_pending_deletion` in
   `backend/app/services/retention_lifecycle.py`). Its marking worker, `python -m
   backend.app.services.retention_worker`, runs once a day from this deployment, before the deletion pass
   ([the marking schedule](#the-marking-schedule)), but only when this deployment's
   `PACKAGE_RETENTION_MARKING_APPLY` and Backend's `RETENTION_MARKING_ENABLED` are both `true`.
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
again). And the job's own reading of the same inputs (the rule below) must say the key goes. Each key is checked once
more just before it is deleted, under Backend's lock ([below](#under-backends-lock)).

| Backend's row | The rule | What the job does |
|---|---|---|
| `pending_deletion`, grace over | deletes it | Deletes the object, then reports `deleted` (or `failed`) |
| `pending_deletion`, grace over, object already gone | (any) | Reports `deleted` (`report_absent`). This happens when an earlier run deleted the object but couldn't report it |
| `pending_deletion`, grace over | keeps it | **Holds** the skill (`marked_but_rule_keeps`). Nothing is deleted or reported, and the row stays pending |
| `pending_deletion`, of a skill with `retention_hold`, or a takedown in its 30 days | keeps it | Skips it, and notes it (`retention_hold` or `takedown_retention_period`, with `skipped_marked`). Nothing is deleted or reported, and the row stays pending. Not a hold for a human: the exit code doesn't change |
| `active`, or marked less than a grace period ago | deletes it | Waits (`waiting` lines). Nothing is deleted |
| `deleted`, object still there | (any) | Keeps it, and notes it (`object_of_deleted_row`) |

### Backend owns the retention values

`retention_successful` and `retention_in_use` (`skill_versions`), `retention_hold` and `taken_down_at` (`skills`)
and the package rows are **Backend's**. The job reads them from Backend's tables as Backend wrote them, and never
works them out itself: it doesn't look at benchmark results, downloads or runs to decide whether a version succeeded
or is in use. A NULL holds that version, not guessed. If a value is wrong, Backend fixes it in its tables.

### Under Backend's lock

Backend serializes moderation, retention holds, marking and download links with one PostgreSQL advisory lock,
`pg_advisory_xact_lock(140014)` (`lock_moderation_transaction` in `backend/app/services/moderation_blocklist.py`).
The job deletes under the same lock, one key per transaction:

1. Take the lock. The wait is limited to 60 seconds; a key that times out is tried again, then counts as a
   problem (exit 1).
2. Read that key's skill again, and plan it again: the row must still be `pending_deletion` with the grace over,
   the skill must have no hold (and a takedown must be past its 30 days), and the rule must still delete the key for
   the same reason. If anything changed, the key is skipped: a `skipped_on_recheck` line with `why` (`retention_hold`,
   `takedown_retention_period`, `now_deleted`, `not_due`, `rule_keeps`, ...). Nothing is deleted or reported for it.
3. Delete the object and list to confirm, then report through `report_package_deletion`, still under the lock.
4. Commit, which releases the lock.

So a hold set after the plan was read, even while the job waits for the lock, stops the delete. Two runs racing over
the same rows delete and report each key once: the second gets the lock after the first committed, sees the row
`deleted`, and skips it (`why: now_deleted`). The transaction is READ COMMITTED: each statement after the lock sees
what was committed before the lock was granted. A REPEATABLE READ snapshot would be taken before the wait.

While the job holds the lock, Backend's moderation and download links wait. So the S3 calls made under it have a
10-second timeout and 2 tries, and the report has the role's 60-second statement timeout. A dry run never takes the
lock.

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
{"event": "package_retention", "what": "start", "mode": "apply", "grace_seconds": 1200, "grace": "0:20:00", "presign_ttl_seconds": 900, "grace_margin_seconds": 300, ...}
```

**Invalid settings fail closed.** Each value must be a whole number of seconds above 0 (unset or empty means the
default). The sum must be at least 900 seconds, because `report_package_deletion` refuses any report earlier than 15
minutes after the mark (Backend's `be_retention_results`), and at most 7 days. Anything else, such as a margin of 0, a
negative TTL, `15m`, or 600 + 200, and the run logs `config_error`, reads and deletes nothing, and exits 1. The
schedule refuses to start.

## What it deletes

Package keys are `<skill_id>/<version>/<platform>/package.zip`, the final key approved on 8 December 2026. A key is
only a package key if it matches DE's pattern in full: a lower-case UUID, a version from 1 to 2147483647 with no
leading zero, and `claude_code` or `codex`. The job never touches any other key. That includes Backend's provisional
compile keys (`<project_id>/<compilation_id>/<checksum>/package.zip`), `chatgpt` and `generic` packages, and other
buckets.

| Rule | What goes |
|---|---|
| **Hold** | Overrides everything. A skill with Backend's `retention_hold` set loses nothing, not even rows Backend marked `pending_deletion` before the hold was set. A NULL `retention_hold` counts as a hold. |
| **Retention** | For each skill, the 5 highest *successful* versions stay, and so does every version *in use*. The rule removes the skill's other successful versions, all their platforms together. A version that isn't successful is never removed. Versions are compared as numbers, so 10 comes after 9. This is Backend's rule (`backend/app/services/retention.py`, #123), the one Backend marks by. |
| **Takedown** | Overrides retention, after Backend's **30 days**. Every version and every platform of a taken-down skill goes, in use or not. For the first 30 days nothing of it goes, retention marks made before the takedown included. The 30 days count from the later of the database's `taken_down_at` (its clock, as Backend's `takedown_retention_eligible`) and the ledger event's `created_at`. A skill taken down in the database without a ledger event is protected for its 30 days too. |

The rule keeps a whole version in these cases, as Backend's rule does:

- it has a package on another platform (a row or an object);
- an object has no row in the database. It's kept and reported as a note.

Unlike Backend's marking, the rule ignores `deletion_status`. It's the check on Backend's marks, so a version Backend
marked must still be one the rule removes.

## Where it reads from

| Source | What | How |
|---|---|---|
| Backend's database | `skills` (`taken_down_at`, `retention_hold`); `skill_versions` (`version_number`, `retention_successful`, `retention_in_use`); `packages` (`id`, `target_platform`, `storage_key`, `deletion_status`, `pending_deletion_at`) | The role `skillforge_package_retention` ([init/db-init.sh](init/db-init.sh)) has SELECT on exactly those columns (plus the join ids), and EXECUTE on `report_package_deletion` (Backend's grant, which since #156 also gives SELECT on `skills.retention_hold`; db-init lists it as well). Not `retention_hold_reason`. Its transactions are read-only by default. The job plans in one REPEATABLE READ, READ ONLY transaction for a consistent snapshot, and opens a READ WRITE transaction for each key, under Backend's lock, to re-read that skill and report. |
| `skillforge-ledger` | The takedowns: Backend's BE-14 `TakedownLedgerEvent` files (`ledger/<yyyy>/<mm>/<event_id>.json`) | List and get only. The job's S3 identity ([init/s3-init.sh](init/s3-init.sh)) has no put, copy or delete there. Even a bug in the job can't change the ledger. |
| `skillforge-packages` | The objects | List, and delete. No get, no put. |

**Why takedowns come from the ledger.** Backend writes the ledger event *before* its database commit. A database
restored from a backup can also lose a takedown that the ledger kept (Backend replays it:
`moderation_ledger.replay_takedown_ledger`). So a takedown counts when its ledger event exists:

| Ledger | Database | What the job does |
|---|---|---|
| event | `taken_down_at` set | After the 30 days, the rule removes every version: each goes once Backend has marked its rows |
| event | not taken down | The same (30 days from the event), **and holds** the skill (`takedown_not_in_database`): Backend must replay the ledger |
| no event | `taken_down_at` set | Doesn't treat it as a takedown (Backend's code never does this) and **holds** it (`takedown_without_ledger_event`). Nothing goes for its 30 days; after them, retention applies |

The job reads ledger events strictly. A file it doesn't understand stops the whole run, and nothing is deleted: a
key outside the layout, `schema_version` other than 1, an action other than `takedown`, an `event_id` that doesn't
match the file name, or a `created_at` that isn't UTC or doesn't match the folder. It reads only the event's ids and
time, never the reason.

## Safety

- **Dry run by default.** `run` plans and logs `would_delete` and `would_report_absent` lines. Only `run --apply`
  deletes and reports. The schedules are off too: marking needs `PACKAGE_RETENTION_MARKING_APPLY=true` and
  Backend's `RETENTION_MARKING_ENABLED=true`, deletion `PACKAGE_RETENTION_APPLY=true`.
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
- **Held, not guessed.** A version with `retention_successful` or `retention_in_use` NULL is held
  (`retention_metadata_incomplete`): it is kept and never deleted, even if Backend marked it, and the run exits 3.
  The skill's other versions are processed normally, as Backend's worker does since #156 (it skips the NULL version
  and marks the others), for retention and takedowns alike. For retention a NULL version counts as kept, and a
  version with `retention_successful` true and `retention_in_use` NULL still counts among the 5, as at Backend. A
  package row whose `storage_key` isn't its final key, or whose `deletion_status` is unknown, still holds the whole
  skill (`package_row_not_understood`). Other skills go ahead.
- **Backend's hold and 30 days.** A held skill, and a takedown in its first 30 days, lose nothing, rows already
  marked included. No report is sent for them.
- **Re-checked under Backend's lock.** With `--apply`, each key is read and planned again under Backend's lock, just
  before its delete ([above](#under-backends-lock)). A hold set, a version put in use or a row reported by another
  run since the plan was read: the key is skipped and not reported.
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
`yes`, stops the service from starting. To switch deletion on, put `PACKAGE_RETENTION_APPLY=true` in `.env`, then run
`package-retention.sh up`. The service turns `unhealthy` after a run that didn't exit 0, and stays that way until a
run does. A held skill (exit 3) shows up there too. Backend's marking runs before it, from its own schedule (below);
`up` waits for both to be healthy.

### The marking schedule

`package-retention-mark-schedule` runs Backend's marking worker, `python -m backend.app.services.retention_worker`
(#156), once a day at `PACKAGE_RETENTION_MARK_AT` (HH:MM UTC, default 04:30). That must be at least the grace period
before `PACKAGE_RETENTION_AT` (default 05:00), so what Backend marks is due by the deletion pass. Otherwise both
schedules refuse to start. With a longer grace, move `PACKAGE_RETENTION_MARK_AT` earlier.

It is Backend's code, in Backend's image (`skillforge-api`, built by `migrate`), with Backend's own `DATABASE_URL`, as
`migrate` and the API have it: the marks are Backend's writes, not this job's, and the service holds none of the
job's secrets. This repo provides only the scheduler and the checks around it (`package_retention.py mark`, mounted
read-only).

**Off by default, two switches.** Marking stops Backend's download links for what it marks, so, like deletion, it is
off until switched on, and it takes two switches, both exactly `true`:

| Switch | Whose | Read by | Off (unset, empty, `false`) |
|---|---|---|---|
| `PACKAGE_RETENTION_MARKING_APPLY` | This deployment's | `package_retention.py mark`, before anything else | Backend's worker isn't run; nothing is read |
| `RETENTION_MARKING_ENABLED` | Backend's (#156, `57b8fb9`, `backend/app/core/config.py`) | Backend's settings; its worker returns without opening a session while it's off | The step doesn't run Backend's worker either, so a Backend switched off is never even started |

How they map:

| Ours | Backend's | What happens |
|---|---|---|
| off | off | One `marking_disabled` line, `"switch": "PACKAGE_RETENTION_MARKING_APPLY"`, exit 0 |
| off | `true` | The same: ours is checked first |
| `true` | off | One `marking_disabled` line, `"switch": "RETENTION_MARKING_ENABLED"`, exit 0 |
| `true` | `true` | The step asks Backend's own settings (`settings.RETENTION_MARKING_ENABLED`, in a child process, as Backend's tests do) and runs the worker only if they say `True` |

The compose service passes both from `.env` (default `false` each), so Backend's worker never sees a switch the
deployment didn't set. Backend reads its switch leniently (`" TRUE "` is on, `yes` is off); this deployment takes
only `true`, `false` or empty for either, and any other value stops both schedules from starting. `schedule_run` shows
mode `mark-disabled` unless both are on. Neither switch is a dry run: Backend's worker has no mode that writes nothing,
it only has an off switch. Real marking and deletion need all three: `PACKAGE_RETENTION_MARKING_APPLY=true`,
`RETENTION_MARKING_ENABLED=true` and `PACKAGE_RETENTION_APPLY=true`. With marking off, the deletion pass finds nothing
new to delete. Once both are on, the same fail-closed rules as the deletion pass:

| Line | Exit | When |
|---|---|---|
| `marking_disabled` | 0 | One of the two switches isn't `true` (named in `switch`). Backend's worker isn't run; nothing is read or marked |
| `mark_skipped` | 0 | The worker module isn't in this Backend (before #156), Backend's settings have no `RETENTION_MARKING_ENABLED` (before `57b8fb9`, whose worker marks unconditionally), or `report_package_deletion` isn't installed (before #146). Nothing is marked |
| `mark_error` | 1 | A switch isn't `true`, `false` or empty, Backend's settings can't be read, or the database can't. Nothing is marked |
| `mark_refused` | 1 | The function is there, but `skillforge_package_retention` can't execute it (Backend's grant hasn't run). Nothing is marked, so nothing waits on a report the job can't send |
| `marked` (one per key), `mark_summary` | 0, or 1 | The worker ran; its exit code decides. `marked` is what became `pending_deletion` during the run |

A run now: `docker compose -f compose.yaml -f compose.package-retention.yaml --profile package-retention run --rm
-e PACKAGE_RETENTION_MARKING_APPLY=true -e RETENTION_MARKING_ENABLED=true package-retention-mark-schedule mark`
(without either it only logs `marking_disabled`).

**Exit codes of `run`:** 0 done, or skipped because `report_package_deletion` isn't installed; 1 nothing, or not
everything, deleted because of an error (invalid grace settings included); 3 done, but some skills held.

**Output:** one JSON object per line on stdout (`"event": "package_retention"`), with these `what` values:

- `start`, first, with the mode, `max_deletes` and the grace (`grace_seconds`, `grace`, `presign_ttl_seconds`,
  `grace_margin_seconds`);
- `would_delete` or `delete`, then `deleted` (or `delete_failed`), for each key, with its `reason` (`retention` or
  `takedown`) and `package_id`;
- `reported` for each attempt, with `package_id`, `attempt_id`, `result` (`deleted` or `failed`) and the row's new
  `status`; `report_failed` when the function refused or couldn't be reached;
- `would_report_absent` or `report_absent`, for a marked row whose object is already gone;
- `waiting`, for each key the rule removes that Backend hasn't marked yet (or marked less than a grace period ago);
- `skipped_on_recheck`, for a key that no longer qualified under Backend's lock, with `why`; `retry`, when a key's
  transaction broke and is tried again; `recheck_failed` or `absent_check_failed`, when it couldn't be checked;
- `held` and `note`, for each skill, with a `reason`. The notes `retention_hold` and `takedown_retention_period`
  list the marked rows skipped (`skipped_marked`);
- `config_error`, `input_error` and `refused`, when the run stops;
- `skipped`, the only line after `start` on a Backend without `report_package_deletion`;
- `summary`, last, with the counts and `exit_code`.

Keys hold ids, version numbers and platforms only.

### Held reasons

| `reason` | What it means | Who acts |
|---|---|---|
| `retention_metadata_incomplete` | These versions have `retention_successful` or `retention_in_use` NULL. They are kept; the skill's other versions go on | Backend fills them in |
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
a pinned commit (`BACKEND_REF`, default `57b8fb9`, #156's head, a draft; this pins the test only, not a
deployment's Backend), and Backend's own `retention_permissions.sql`, run by `package-retention-backend-grant` as a
deployment would (twice, to show it's idempotent, and once more without the function, to show it skips). It also runs
the job with a longer grace and with invalid grace settings. Backend's own marking worker marks the packages, through
the job's `mark` step in Backend's image, as the marking schedule runs it with both switches on. With either off,
and with Backend's worker run directly with its own switch off, it checks that nothing is run or marked. Backend's own `set_retention_hold` sets and
clears holds. The fixture ([stack_fixture.py](stack_fixture.py)) seeds the tables and the buckets as Backend would,
and writes ledger events with `If-None-Match` (some 31 days in the past). It also makes the one mark the rule must
refuse, moves `pending_deletion_at` and `taken_down_at` back past the grace and the 30 days, and holds Backend's lock
while jobs wait for it (a hold set under the lock; two jobs racing). The schedules `up` starts are set 12 hours ahead,
so they don't fire during the test. The checks are listed at the top of the script. Results go to
`out/test/results.txt`.

## Open points

- **The ledger bucket comes with #120.** Until #120 is merged, `objectstore-init` doesn't create `skillforge-ledger`,
  and every run exits 1 and deletes nothing. The test makes the bucket itself.
- **Backend #156 is a draft.** The holds, the 30 days and the marking worker are tested here against `57b8fb9`.
  `db-init` needs `skills.retention_hold` (`be_retention_hold`), so it fails on a Backend without #156.
- **Backend's hold doubles as its appeal flag.** `takedown_retention_eligible` gets `appeal_open=retention_hold`, so
  an appeal is a hold, and there is no separate appeal state yet (#156, remaining work).
- **No dry run of the marking.** Backend's `RETENTION_MARKING_ENABLED` (`57b8fb9`) is an off switch, not a no-write
  mode, so nothing shows what the worker would mark before both switches are on.
- **Backend's TTL and the job's are two settings.** If Backend raises `DOWNLOAD_TTL_SECONDS`, raise
  `PACKAGE_RETENTION_PRESIGN_TTL_SECONDS` with it. Nothing checks that they match.
- **Backups keep deleted packages** until the backups expire. After a restore of the bucket alone, the rows say
  `deleted`, and the job keeps those objects (`object_of_deleted_row`). Deleting them again needs a new mark.
