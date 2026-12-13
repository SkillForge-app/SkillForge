# Package retention

The job that deletes skill packages from `skillforge-packages`. The bucket is DevOps's to prune: Backend uploads
and signs download links, and never deletes (`data/docs/object-storage.md`, sections 4 and 5).

## What it deletes

Package keys are `<skill_id>/<version>/<platform>/package.zip`, the final key approved on 8 December 2026. A key is
only a package key if it matches DE's pattern in full: a lower-case UUID, a version from 1 to 2147483647 with no
leading zero, and `claude_code` or `codex`. The job never touches any other key. That includes Backend's provisional
compile keys (`<project_id>/<compilation_id>/<checksum>/package.zip`), `chatgpt` and `generic` packages, and other
buckets.

| Rule | What goes |
|---|---|
| **Retention** | For each skill, the 5 highest *successful* versions stay, and so does every version *in use*. The job deletes the skill's other successful versions, all their platforms together. A version that isn't successful is never deleted. Versions are compared as numbers, so 10 comes after 9. This is Backend's rule (`backend/app/services/retention.py`, Backend `fb32ce4`, #123). |
| **Takedown** | Overrides retention. Every version and every platform of a taken-down skill goes, in use or not. |

The job keeps a whole version, and doesn't delete it, in these cases (Backend's rule does the same):

- it has a package on another platform (a row or an object);
- one of its package rows isn't `active` (Backend has already started deleting it);
- an object has no row in the database. It's kept and reported as a note.

## Where it reads from

| Source | What | How |
|---|---|---|
| Backend's database | `skills.taken_down_at`; `skill_versions` (`version_number`, `retention_successful`, `retention_in_use`); `packages` (`target_platform`, `storage_key`, `deletion_status`) | The role `skillforge_package_retention` ([init/db-init.sh](init/db-init.sh)) has SELECT on exactly those columns (plus the join ids) and nothing else. Its transactions are read-only by default, and the job opens one REPEATABLE READ, READ ONLY transaction for a consistent snapshot. |
| `skillforge-ledger` | The takedowns: Backend's BE-14 `TakedownLedgerEvent` files (`ledger/<yyyy>/<mm>/<event_id>.json`) | List and get only. The job's S3 identity ([init/s3-init.sh](init/s3-init.sh)) has no put, copy or delete there. Even a bug in the job can't change the ledger. |
| `skillforge-packages` | The objects | List, and delete. No get, no put. |

**Why takedowns come from the ledger.** Backend writes the ledger event *before* its database commit. A database
restored from a backup can also lose a takedown that the ledger kept (Backend replays it:
`moderation_ledger.replay_takedown_ledger`). So a takedown counts when its ledger event exists:

| Ledger | Database | What the job does |
|---|---|---|
| event | `taken_down_at` set | Deletes every version |
| event | not taken down | Deletes every version, **and holds** the skill (`takedown_not_in_database`): Backend must replay the ledger |
| no event | `taken_down_at` set | Doesn't treat it as a takedown (Backend's code never does this) and **holds** it (`takedown_without_ledger_event`). Retention still applies |

The job reads ledger events strictly. A file it doesn't understand stops the whole run, and nothing is deleted: a
key outside the layout, `schema_version` other than 1, an action other than `takedown`, an `event_id` that doesn't
match the file name, or a `created_at` that isn't UTC or doesn't match the folder. It reads only the event's ids and
time, never the reason.

## Safety

- **Dry run by default.** `run` plans and logs `would_delete` lines. Only `run --apply` deletes.
- **Inputs complete, or nothing goes.** If the database, the bucket listing or any ledger file can't be read, the
  run deletes nothing and exits 1. That includes a missing ledger bucket.
- **Held, not guessed.** A skill whose metadata is incomplete is held: nothing of it is deleted, and the run exits
  3. That covers a version with `retention_successful` or `retention_in_use` NULL, a package row whose
  `storage_key` isn't its final key, or an unknown `deletion_status`. Other skills go ahead.
- **Read twice.** With `--apply`, the job reads the database again just before deleting, and deletes only what both
  plans agree on. A version put in use during the run is not deleted.
- **A ceiling.** If the plan has more than `--max-deletes` deletions (default 1000, or
  `PACKAGE_RETENTION_MAX_DELETES`), the run refuses and deletes nothing. Check the dry run, then raise the limit for
  one run.
- **Confirmed.** After deleting, the job lists the affected skills again. A key that is still there means exit 1.
- The only delete call in the code names `skillforge-packages`, and the S3 identity can delete nowhere else.

## Running it

Once, from the repo root, with `.env` in place and Backend's tables migrated (`docker compose --profile api up migrate`):

```bash
bash devops/package-retention/package-retention.sh secrets   # the role's password and the S3 key, in .secrets/ (gitignored)
bash devops/package-retention/package-retention.sh up        # the role, the S3 identity, the daily schedule
```

A run now:

```bash
docker compose -f compose.yaml -f compose.package-retention.yaml run --rm package-retention run            # dry run
docker compose -f compose.yaml -f compose.package-retention.yaml run --rm package-retention run --apply    # deletes
```

**The schedule.** `package-retention-schedule` runs the job once a day at `PACKAGE_RETENTION_AT` (HH:MM UTC, default
05:00). Each run is a dry run unless `PACKAGE_RETENTION_APPLY=true`, exactly. Any other value, such as `True`, `1` or
`yes`, stops the service from starting. To switch deletion on, put `PACKAGE_RETENTION_APPLY=true` in `.env`, then run
`package-retention.sh up`. The service turns `unhealthy` after a run that didn't exit 0, and stays that way until a
run does. A held skill (exit 3) shows up there too.

**Exit codes of `run`:** 0 done; 1 nothing, or not everything, deleted because of an error; 3 done, but some skills
held.

**Output:** one JSON object per line on stdout (`"event": "package_retention"`), with these `what` values:

- `would_delete` or `delete`, then `deleted`, for each key, with its `reason` (`retention` or `takedown`);
- `held` and `note`, for each skill, with a `reason`;
- `input_error` and `refused`, when the run stops;
- `summary`, last, with the counts and `exit_code`.

Keys hold ids, version numbers and platforms only.

### Held reasons

| `reason` | What it means | Who acts |
|---|---|---|
| `retention_metadata_incomplete` | A version has `retention_successful` or `retention_in_use` NULL | Backend fills them in |
| `package_row_not_understood` | A row's `storage_key` isn't `<skill_id>/<version>/<platform>/package.zip`, or its `deletion_status` is unknown | Backend |
| `takedown_not_in_database` | Ledger event, no `taken_down_at`. The packages were deleted anyway | Backend replays the ledger |
| `takedown_without_ledger_event` | `taken_down_at` set, no ledger event | Backend and DevOps find out why |
| `takedown_left_other_keys` | A taken-down skill still has keys this job may not delete (another platform) | DevOps and Backend: delete them by hand, or extend the platform list with DE |

## Tests

```bash
python3 -m unittest discover -s devops/package-retention -p 'test_*.py'   # the plan, no containers (CI: ci.yml)
bash devops/package-retention/test-stack.sh                             # a throwaway stack (CI: package-retention.yml)
```

`test-stack.sh` uses its own compose project (`skillforge-pkgret-test`), image tag, ports, secrets and volumes, and
removes them at the end. Set `KEEP=1` to keep them. Postgres gets Backend's real schema from Backend's migrations at
a pinned commit (`BACKEND_REF`, default `fb32ce4`). The fixture ([stack_fixture.py](stack_fixture.py)) seeds the
tables and the buckets as Backend would, and writes ledger events with `If-None-Match`. The checks are listed at the
top of the script. Results go to `out/test/results.txt`.

## Open points

- **The ledger bucket comes with #120.** Until #120 is merged, `objectstore-init` doesn't create `skillforge-ledger`,
  and every run exits 1 and deletes nothing. The test makes the bucket itself.
- **Backend's rows aren't updated.** The role is read-only, so `packages.deletion_status` stays `active` after the
  object is gone, and Backend would sign a link to a missing object. Backend can either mark the rows from the job's
  `deleted` lines, or this role can get UPDATE on the four deletion columns. To decide.
- **Today there is nothing to act on.** Nothing in Backend's code (`fb32ce4`) writes the final key yet (BE-11), or
  sets `retention_successful` and `retention_in_use`. Once packages arrive under the final key with those columns
  still NULL, each such skill is held (exit 3, the schedule `unhealthy`), and only ledger takedowns are acted on.
- **Backups keep deleted packages** until the backups expire. After a restore, the next run deletes the restored
  packages again, because the ledger and the database still say so.
