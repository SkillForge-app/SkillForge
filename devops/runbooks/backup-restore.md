# Backup and restore of the local stack (OPS-12)

How to back up the local stack's PostgreSQL (with pgvector) and object storage, how to restore a backup, and
the restore drill that proves both work. Scripts: `devops/backup/`. Scope: the **local** stack (`compose.yaml`).
The AWS staging host runs these same scripts daily and keeps the archives in S3
([aws/README.md, Backups](../aws/README.md#backups); restore: [staging-restore.md](staging-restore.md)). Production
backups are still open (see [Open for production](#open-for-production)).

## What is in a backup

| What | How | File in `backups/<project>-<UTC time>/` |
|---|---|---|
| The database `skillforge`: every schema (Data Engineering's `knowledge`, Backend's `public`), data, indexes, views, functions, grants, the `vector` extension | `pg_dump -Fc` | `postgres/skillforge.dump` |
| Roles, memberships, password hashes (`skillforge`, `skillforge_ai_reader`) | `pg_dumpall --globals-only` | `postgres/globals.sql` |
| What a correct restore must reproduce: row count and checksum of every table, and the definitions | `devops/backup/fingerprint.sql` | `postgres/fingerprint.tsv` |
| Every bucket (only when the `objectstore` profile is running), `skillforge-ledger` included: objects, content types, user metadata, lifecycle rules, bucket policies (the ledger's no-delete rule), versioning, every version of a versioned bucket's keys (the ledger), and each object's original `LastModified` | `devops/objectstore/s3tool.py backup` | `objects/objects.tar`, `objects/fingerprint.tsv` |
| The scraping deny-list (only when the volume `<project>_scraping-deny-list` exists, OPS-09): DE-13's sha256 of every removed URL (`deny-list.txt`) and `remove-url`'s audit lines. Not in the database: without it, a restored stack could crawl removed pages again | `tar` of the volume, mounted read-only | `scraping/deny-list.tar`, `scraping/fingerprint.tsv` |
| Versions, timings, and a sha256 of every file | | `postgres/versions.txt`, `timings.tsv`, `SHA256SUMS` |

**Not in it:**
- Other databases in the same server (for example Data Engineering's `drill_*` or `skillforge_bench`). `backup.sh`
  lists them in `versions.txt` and warns.
- Redis: a queue and a cache, rebuilt by the app.
- The `models` volume: `model-init` downloads it again from the pinned revision.
- Monitoring data.

**A backup holds real data and password hashes.** `backups/` is gitignored. Never commit it, never attach it to an
issue, and delete the old ones.

## Safety rules (enforced by the scripts, in `devops/backup/lib.sh`)

- **The main project (`skillforge`) is only read.** That means `pg_dump`, `pg_dumpall --globals-only`, SELECTs in
  one `READ ONLY` transaction, and S3 GETs. A backup never starts, stops or changes a stack: if postgres isn't
  running, it stops and says so. The PostgreSQL server itself still writes its own files (WAL, pid file,
  checkpoints) while it runs, as it always does.
- **Restores go into a scratch project.** It has its own containers and volumes (`<project>_pgdata`,
  `<project>_objectdata`), no published ports, and no first-start init (`compose.isolated.yaml` +
  `compose.scratch.yaml`). Before writing, the scripts check that every volume the target's containers mount
  is the project's own.
- **A restore never merges or overwrites data**, with one exception, the deny-list (below). It refuses a target database or bucket that already holds
  data, and it refuses a damaged backup (`SHA256SUMS`). Both the database and the buckets are checked **before
  anything is written**, so a refusal leaves both as they were.
- **The database and the buckets go together.** A backup without `objects/objects.tar` is refused, because
  restoring it would leave the target's buckets as they are, beside a database from another time. Restoring
  the database alone needs `--db-only` (see [A backup without the buckets](#a-backup-without-the-buckets)).
- **The deny-list is merged, never replaced**, in every mode (`--db-only` included): the union of the target's
  keys and the backup's, and both audits. A removal made after the backup must survive the restore. It is written
  first, before the database, and owned by uid 10001 (the crawler image's `remove-url`).
- **Restoring into the main project** needs `--into-main` and typing `restore skillforge` at the prompt (see
  [Restore into the main stack](#restore-into-the-main-stack)).
- **The registry opens only after the ledger replay.** Every restore replays Backend's takedown ledger from the
  **live** ledger into the restored database, and exits 0 only when every event is there. Exit 4 means the data is
  restored but the registry must stay closed (see [The ledger replay](#the-ledger-replay)).
- Everything goes through `docker compose -p <project>` and service names, never container names.

## Back up

From the repo root, with the stack running (`docker compose up -d`, plus `--profile objectstore` for the buckets):

```
bash devops/backup/backup.sh
```

The last line it prints is the backup's folder. The buckets are included when `objectstore` is running in the
project; `--no-objects` skips them. `-p <project>` backs up another project.

## Restore into a scratch project (the normal case)

```
bash devops/backup/restore.sh -p skillforge-restore backups/skillforge-<UTC time>
```

It replays the ledger from the main project's objectstore (`--ledger-from skillforge`, the default), which must be
running, and it needs the API image (see [The ledger replay](#the-ledger-replay)).

What it does:
1. Refuses a backup without `objects/objects.tar`, unless `--db-only`.
2. Checks `SHA256SUMS`.
3. Starts `skillforge-restore` (its own volumes, no ports) and checks its mounts.
4. Refuses a target whose database holds data, or whose buckets hold objects (`s3tool.py check-empty`,
   read-only). Then checks that the ledger replay can run: the API image exists and has Backend's replay, and the
   live ledger can be read (`s3tool.py ledger-dump`, read-only). Nothing has been written yet.
5. Restores the roles (`CREATE ROLE` becomes create-if-missing, then the `ALTER ROLE` lines set the attributes
   and password hashes).
6. Drops and recreates the database from the dump (`pg_restore --create --exit-on-error`). This rebuilds every
   index, the HNSW one included.
7. Runs `ANALYZE` (statistics are not in a dump; without them the planner may skip the HNSW index).
8. Restores the buckets.
9. **Compares** the restored fingerprints with the backup's and exits 1 if they differ. For the deny-list:
   every key of the backup must be in the target's volume.
10. **Replays the takedown ledger** (the gate): reads the live ledger again, runs Backend's replay in the target,
    and checks that every event is in the database. Exit 0: the registry may open. Exit 4: it must stay closed.

If the backup has `scraping/deny-list.tar`, the deny-list is merged into `<project>_scraping-deny-list` (made, with
compose's labels, if missing) between steps 4 and 5. A scratch project's volume is removed with the project
(`bk_remove_project`), since `down --volumes` with compose.yaml alone does not know it.

The report (fingerprints, diffs, logs, timings) goes to `backups/restore-<project>-<UTC time>/`.

If it stops with `could not check the buckets` and prints `s3tool.py`'s usage, the S3 tools image was built
before `check-empty` existed. Rebuild it with `docker compose --profile objectstore build objectstore-init`
and run the restore again. Nothing was changed.

### A backup without the buckets

`backup.sh` leaves out the buckets when no `objectstore` is running in the project, or with `--no-objects`.
`restore.sh` refuses such a backup:

```
restore: ERROR: backups/<backup> has no objects/objects.tar (...). Restoring it would leave the target's buckets
as they are, so the database and the files could disagree. Back up again with the objectstore running, or pass
--db-only to restore the database alone
```

- **Best:** back up again with the objectstore running, so the database and the files come from the same moment.
- **`--db-only`:** restore the database alone. With a backup that has `objects.tar`, it skips the buckets too.
  The target must still hold no objects: its buckets must be empty, or it must have no `<project>_objectdata`
  volume at all. If the objectstore is stopped but its volume exists, the restore stops and asks you to start
  it, so the buckets can be checked.
- **`--db-only --keep-buckets`:** leave the target's buckets as they are, objects and all, without checking
  them. Use it only when you know those objects belong to this backup's database, for example when the
  database was lost and the buckets were not. The restore then compares only the database.

A database-only restore says `(database only)` on its last line and `objects: not restored and not compared`.

To look at the restored data: `docker compose -p skillforge-restore exec postgres psql -U skillforge -d skillforge`.
To remove it: `docker compose -p skillforge-restore down --volumes`.

## Restore into the main stack

Only to replace the main database. For example, after `docker compose down -v` deleted something you need.

1. Back up the current state first, even if it is broken: `bash devops/backup/backup.sh`.
2. Stop what serves or writes to the database: `docker compose --profile api --profile worker stop api worker
   compile-worker`. The restore refuses to start while any of the three runs: the registry stays closed until the
   ledger has been replayed.
3. Give postgres an empty volume. This **deletes the current database**:
   `docker compose rm -sf postgres`, then `docker volume rm skillforge_pgdata`, then `docker compose up -d postgres`.
   The first-start init creates the empty schema.
4. For the buckets too: `docker compose --profile objectstore rm -sf objectstore`, then
   `docker volume rm skillforge_objectdata`, then `docker compose --profile objectstore up -d objectstore`. Don't
   run `objectstore-init` first; the restore brings the buckets, their lifecycle rules and the ledger's policy.
   (Init writes no object, so an init that ran anyway leaves the buckets empty and the restore still goes ahead.)
   If the backup has no `objects.tar`, keep the objectstore running on its new empty volume anyway, so the restore
   can check it. The alternative is to use `--db-only --keep-buckets` (see
   [A backup without the buckets](#a-backup-without-the-buckets)) and accept that the buckets may not match.
5. Run `bash devops/backup/restore.sh -p skillforge --into-main backups/<backup>` (add `--db-only` for a backup
   without the buckets). It first checks, read-only, that the database is empty and the buckets hold no
   objects, and that the ledger replay can run. Only then does it ask you to type `restore skillforge`, so a
   refusal never comes after the confirmation and never after anything was dropped.
6. **Only if it exited 0**, start the rest again: `docker compose up -d` with your usual profiles. Exit 4: the
   database is restored but the ledger replay did not succeed. Keep api and the workers stopped and follow
   [When the gate stays closed](#when-the-gate-stays-closed).

Which ledger it replays: with `--db-only --keep-buckets` (the database was lost, the buckets were not), main's own
`skillforge-ledger` is the live ledger, and the replay brings back every takedown made after the backup. When step 4
emptied the buckets, main's ledger comes back from the backup, which lacks those takedowns. The restore then replays
that copy and exits 4, because nothing can prove the later takedowns are back.

Steps 2 to 4 are deliberately manual: no script deletes a main volume. The `--into-main` path has not been run
against a real main stack. Its steps are the same as a scratch restore's, which the drill runs every time,
except for the confirmation prompt. Its checks, and the order of the checks before the prompt, are covered by
the self-test (`devops/backup/test-restore-guards.sh`, below).

## Things to know

- **Restored objects start a new expiry clock.** S3 can't set `LastModified`, so a restored object counts its 35
  days (and Data Engineering's job its 30) from the restore. The original time is kept in `objects.tar`'s
  `manifest.json` (`last_modified_utc`) if old raw pages ever need clearing by their real age.
- **Expiry is not on time.** `skillforge-raw` expires objects 35 days after upload, the safety net behind Data
  Engineering's daily 30-day delete job. SeaweedFS's maintenance worker runs the lifecycle job once a day
  (scheduler: `s3_lifecycle`, enabled, every 1440 minutes), so an object can outlive its 35 days by **up to a
  day**. To run it now: see [compose.md, Object storage](../compose.md#object-storage). Checked on 28 November
  2026 with a probe bucket: an object with a past `Expiration.Date` was deleted by a manual pass.
- **Some constraints print differently after a restore.** PostgreSQL doesn't print every expression back the way
  it parses it. Backend's four `status IN (...)` CHECKs on varchar columns (`chk_job_status`,
  `chk_compilation_status`, `chk_design_run_status`, `chk_evaluation_run_status`) print as
  `ARRAY['a'::character varying, ...]::text[]` before and `ARRAY[('a'::character varying)::text, ...]` after.
  That's the same rule. The fingerprint therefore compares constraints by type, columns and definition with the
  common casts and the parentheses removed (strict). It also keeps the exact text, and `restore.sh` lists every
  constraint whose text changed in `constraint-text.diff`, as a note. A real change, such as a value removed
  from a CHECK, still fails the drill (tested).
- **Restore time grows with the HNSW index.** `pg_restore` rebuilds the index, and the build time grows faster
  than the data. Data Engineering's benchmark: 40 s for 100k vectors, 23.7 min for 500k, more than 5 hours
  estimated for 1M on a small machine (`data/docs/de-02-benchmark.md`). That's a reason to choose physical
  backups for production.
- **Checksums are of the text form of each row** (`md5(row::text)`, sorted, then hashed) with fixed session
  settings (UTC, ISO dates, shortest exact floats), so vectors compare exactly. The checks were tested to catch
  a 0.000001 change in one vector component, a changed role password, and a changed object's metadata.

## The ledger replay

Backend records every takedown (BE-14) in two places: first in the write-once bucket `skillforge-ledger`
(`ledger/<yyyy>/<mm>/<event_id>.json`, [compose.md](../compose.md#the-ledger-bucket)), then in the database. A
restored database comes from before the backup, so it has lost every takedown made since. Without the replay, a
skill taken down after the backup would be public again the moment the registry opens.

**What `restore.sh` does**, after the fingerprints matched (the replay changes the database on purpose):

1. **Reads the live ledger**, never the backup's copy: `s3tool.py ledger-dump` in the objectstore of the
   `--ledger-from` project (default `skillforge`; the drill passes its source). It's read-only and uses the admin
   key, since the ledger key may not list. For each key under `ledger/` it takes the **first version**. The bucket is
   write-once and Backend always writes with `If-None-Match: *`, so the first version is the event. A later version
   could only come from a write without the header: it is not replayed, and the dump warns and names the keys. The
   dump stops on:
   - a key under `ledger/` with another shape;
   - a body that is not one line of JSON;
   - an `event_id` or month that doesn't match its key;
   - a delete marker.
   Keys outside `ledger/` (`ledger-check`'s `_check/`) are skipped.
2. **Runs Backend's replay**, `replay_takedown_ledger` (`backend/app/services/moderation_ledger.py`, the function
   Backend's `scripts/moderation_ledger.py replay` wraps). It runs in the API image as the compose service `migrate`,
   in the target project, through `devops/backup/ledger_replay.py` (mounted read-only). The image has Backend's
   `app/` but not `scripts/`. The replay is idempotent and runs in one transaction: every event is applied, or none.
3. **Checks the result** in a new session. Every event needs its audit row, its blocked fingerprints and checksums,
   and its skill, if the database has one, private and taken down. A skill the database lacks (created after the
   backup) only needs its fingerprints blocked. The report's `ledger-replay.tsv` records the source, the counts and
   `gate open` or `gate closed` with the reason.

The ledger is read once before anything is written (to refuse early) and again for the replay, so a takedown
recorded while the restore runs is included.

**Exit codes:**

| Exit | Meaning | The registry |
|---|---|---|
| 0 | Restored, fingerprints equal, every ledger event in the database | May open |
| 1 | Refused or failed before or during the restore (as before), or the fingerprints differ | Stays closed (nothing to open) |
| 4 | Restored and equal to the backup, but the replay failed, or there was no live ledger to replay | **Must stay closed** |

**Refused before anything is written** (exit 1, `Nothing was changed`):
- no API image `skillforge-api:${SKILLFORGE_IMAGE_TAG:-local}`;
- an image built from a backend without the replay (before BE-14);
- the `--ledger-from` project's objectstore not running;
- no `skillforge-ledger` bucket there;
- an S3 tools image without `ledger-dump` (rebuild it: `docker compose --profile objectstore build
  objectstore-init`);
- `--into-main` while `api`, `worker` or `compile-worker` runs.

**The API image.** The restore never builds it, so build it from the backend you will run:
`docker compose --profile api build migrate`, with `SKILLFORGE_BACKEND_SRC` pointing at that `backend/` when the
checkout has none. The replay needs a backend with BE-14 **and Backend's #160**: before #160 it fails on every
takedown by an admin the restored database lacks (an admin created after the backup), because of
`fk_skills_taken_down_by` (tested below). Neither pinned commit (`devops/release/sources.env`: release 6401120,
perf cb91c5e) has BE-14 yet.

### When the gate stays closed

The data is restored and verified; only the ledger is not. Don't start api or the workers.
- **The replay failed** (`restore/ledger-replay.log` says why): fix the cause, then run the replay alone. It is
  idempotent:
  ```
  docker compose -p <project> -f compose.yaml [-f devops/backup/compose.isolated.yaml -f devops/backup/compose.scratch.yaml] \
    run --rm --no-deps -T -v "$PWD/devops/backup/ledger_replay.py:/opt/ledger_replay.py:ro" \
    --entrypoint python migrate /opt/ledger_replay.py < backups/restore-<project>-<time>/ledger.jsonl
  ```
  The registry may open when it exits 0. Use a fresh `ledger-dump` if time has passed.
- **No live ledger** (the buckets came from the backup): find a surviving copy of `skillforge-ledger`, dump it with
  `s3tool.py ledger-dump`, and replay that file as above. If none survives, the takedowns made after the backup
  are lost. Opening the registry is then a decision for Backend and whoever owns moderation, not for this runbook.

## The restore drill

```
bash devops/backup/drill.sh main                      # source: the running main project, read-only
bash devops/backup/drill.sh seeded [CHUNKS] [OBJECTS] # source: a new seeded project (default 20000 and 300)
```

- **`main`:** backs up the running main project (read-only), restores it into `skillforge-drill-<id>`, compares,
  and removes the scratch project. Start postgres yourself first; the drill never does. Without an objectstore
  running in the main project, the backup has no buckets. The drill then restores it with `--db-only`, and the
  report says so.
- **`seeded`:** builds a separate source project `skillforge-drillsrc-<id>` (own volumes, no ports). It gets
  Data Engineering's schema through the normal first-start init, `data/bench/generate.sql` and
  `build_index.sql` (random unit vectors, 10 chunks per document, HNSW), the buckets, and sample objects in
  their key layout. The ledger's samples are well-formed takedown events, for skills that don't exist. It also
  gets Backend's schema (`migrate`) and two public skills. Then the same backup, restore and compare as `main`.
  **Between the backup and the restore**, an admin who is not in the backup takes one skill down through
  Backend's own `takedown_skill` (ledger first, then the database). Both projects are removed at the end.
- **Both need** the API image (see [The ledger replay](#the-ledger-replay)). `main` also needs the main objectstore
  running, since its ledger is the live one.
- **Checks:**
  - the Postgres fingerprint: row count and checksum of every table, columns, constraints, indexes (the HNSW
    one valid), views, functions, sequences, grants, extensions, roles with their password hashes;
  - the objects fingerprint: keys, sizes, sha256, content types, metadata, lifecycle rules, bucket policies,
    versioning, and each version of a versioned bucket in its order;
  - when there are embeddings: the exact top-10 of a stored vector is identical in source and restore, and
    the planner uses the restored HNSW index;
  - the ledger gate: `restore.sh` exited 0, and every event of the live ledger is in the restored database;
  - `seeded`: the takedown made after the backup is back. The skill is private and taken down by the admin who is
    not in the backup, with one audit row. The other skill is still public.
- **Output:** the report, with timings, goes to `backups/drill-<kind>-<id>/drill-report.md`. Copy its tables
  below.
- **When:** after every change to `data/db/` or to Backend's migrations, after a change to these scripts or to
  the postgres or objectstore image, and at least once a month.

### Results, 28 November 2026

Laptop (Windows 11, Docker Desktop 29.9.3, Compose 5.7.0), PostgreSQL 18.6, pgvector 0.8.6, SeaweedFS 4.53.

| | `main` (the local main stack, read-only) | `seeded` (20,000 chunks, 300 objects) |
|---|---|---|
| Result | **pass** | **pass** |
| Tables compared (row counts and checksums) | 20 (Data Engineering's 7, Backend's 13), 2 rows in total | 7, 44,001 rows |
| Fingerprint lines compared (strict) | 536 | 257 |
| Constraint text printed differently (note) | 4 (Backend's CHECKs, above) | 0 |
| Objects compared | none (no objectstore in the main stack) | 300, in 3 buckets |
| Exact top-10 equal, HNSW index used | n/a (no embeddings) | pass, pass |
| Source unchanged during the drill | yes | yes |
| Dump size | 60 KB | 43 MB |
| `pg_dump` | 0.4 s | 5.2 s |
| `pg_dumpall --globals-only` | 0.3 s | 0.3 s |
| Buckets backup | n/a | 2.6 s |
| Start the scratch target | 6.1 s | 6.0 s |
| Roles restore | 0.4 s | 0.4 s |
| `pg_restore` (includes the index builds) | 0.8 s | 9.0 s |
| `ANALYZE` | 0.4 s | 0.6 s |
| Buckets restore | n/a | 3.5 s |
| Verify (fingerprints) | 0.6 s | 3.9 s |
| Whole drill | 13.0 s | 66.2 s (with 24.7 s of seeding) |

For comparison, Data Engineering's own DE-14 drill (`data/scripts/restore_drill.py`, on their branch) measured
11.0 s for the backup and 22.0 s for the restore at the same 20,000 chunks (45 MB). It covers the `knowledge`
schema only, in databases it creates inside the main container. This drill restores the whole database into a
separate project and adds roles, Backend's tables and the buckets.

Negative checks, same day, each one caught:
- a damaged backup (one byte appended to `globals.sql`): refused by `SHA256SUMS`;
- a restore into a target that already holds data: refused;
- a restore into `skillforge` without `--into-main`: refused;
- one vector component changed by 0.000001, a role password changed, an object's metadata replaced, a value
  removed from a CHECK constraint: each shows in the fingerprint diff.

### The restore guards, 12 December 2026

A review found that a backup without `objects.tar` restored the database and left the buckets as they were.
Also, `s3tool.py restore` refused non-empty buckets only *after* the database had been replaced. Both could
leave the database and the files out of step. Both are now refused before anything is written (see
[A backup without the buckets](#a-backup-without-the-buckets)).

- **Self-test, in CI:** `bash devops/backup/test-restore-guards.sh` (job `repo-checks`). It runs the real
  `restore.sh` against a fake `docker`, so it needs no containers, and it touches no volume or bucket. Its 19
  checks: each refusal (no `objects.tar`; buckets with objects, with and without `--db-only`, into main and
  into a scratch project; a stopped objectstore with a volume; an S3 tools image without `check-empty`;
  `--keep-buckets` without `--db-only`) exits 1 with its message and writes nothing. No roles, no
  `DROP DATABASE`, no `pg_restore`, no bucket restore. Into main, the checks run before the confirmation
  prompt. The allowed cases get through. Against the previous `restore.sh`, 16 of the 19 checks fail.
- **Live, same day,** against real PostgreSQL and SeaweedFS in throwaway projects:
  - refused, and the target database was untouched (same oid, no restored table):
    - a backup with buckets, into buckets that hold objects;
    - a backup without buckets, with no flag;
    - the same with `--db-only`, with the objectstore running and holding objects;
    - the same with the objectstore stopped and its volume still there;
  - restored:
    - with `--db-only --keep-buckets` (database only);
    - with `--db-only` into a fresh project with no objectstore volume;
    - a backup with buckets into a fresh project (both fingerprints equal).
- **`drill.sh seeded`** (20,000 chunks, 300 objects): pass. All four checks passed. It took 238 s on a busier
  laptop, with every step 3 to 5 times slower than on 28 November, `pg_dump` included.

### The ledger bucket, 12 December 2026

`skillforge-ledger` is write-once and versioned ([compose.md, "The ledger bucket"](../compose.md#the-ledger-bucket)).
Its no-delete rule is a **bucket policy**, and its history is in **old versions**, so the backup has to carry both:
a restore target runs no `objectstore-init`, and without them a restored ledger could be deleted from, or would
have lost the bytes a header-less overwrite replaced.

- **What changed:** `s3tool.py backup` writes each bucket's policy and versioning status into the manifest
  (format 2). For a versioned bucket it copies **every version of every key**, each key's oldest first (`version`
  0, 1, ...), with a note of which one is current. `restore` sets the policy **before** anything else, so the
  ledger is never without it even if the restore stops halfway. It then turns versioning on, and puts each key's
  versions oldest first, so the newest is current again. The first version of a key goes in with
  `If-None-Match: *` (the buckets were checked empty), and later versions without it, since adding them is the
  point. Every other object also goes in with `If-None-Match: *`. `fingerprint` adds `policy=` and `versioning=`
  to a bucket's line when they are set, and to each version's line its place in the key's history and
  `latest`/`noncurrent`. A bucket with neither prints as before, so older backups' fingerprints still compare.
- **What a restore keeps, and what it can't:** every version's bytes, content type and metadata, their order, and
  which one is current. **Not** the `VersionId`s (the store makes new ones; the old ones are in the manifest as
  `version_id`) and not `LastModified`, as for every object.
- **Refused: a ledger with a delete marker.** Under the policy there can be none, so one means someone removed the
  policy and deleted. `backup` stops (exit 1) and names the key, rather than make a backup that hides it: find out
  what happened first. Tested by removing the policy in a scratch project and deleting a key with the admin key.
- **Older backups:** `restore` reads format 1 and 2. A format-1 backup has no policies, no versioning and only
  current objects, so its ledger comes back with one version per key and without the rule, until the next
  `objectstore-init` sets the policy and turns on versioning (tested: 75 ledger objects restored, then init said
  `policy set` and `versioning enabled`). An old image backing up a versioned ledger also copies the current versions
  only. An S3 tools image from before this change refuses a format-2 backup ("another format") without writing
  anything: rebuild it (`docker compose --profile objectstore build objectstore-init`).
- **`drill.sh seeded 2000 300`:** pass. The sample spreads its objects over the four buckets (75 of the 300 in the
  ledger), and every other ledger key gets a second version written without the header: 37 keys, 337 versions and
  objects in all. The objects fingerprint was equal, including the ledger's policy and versioning, and all 112 ledger
  versions with their order. On the restored target, one of those keys had 2 versions, the newest current. The
  first body came back by its new `VersionId`. Deleting that version (ledger key, admin key) and a plain delete were
  all refused, and a re-put with `If-None-Match: *` got 412. Whole drill 50.2 s; buckets backup 2.5 s, buckets
  restore 4.9 s.

### The ledger replay gate, 20 December 2026

Laptop as above. API image built from Backend's #160 (a88a00c) and the S3 tools image from this branch, both
under a scratch tag (`SKILLFORGE_IMAGE_TAG`). No pin changed.

- **`drill.sh seeded 2000 300` against a88a00c:** pass, run three times. All six checks passed:
  - Postgres fingerprint: 33 tables, 837 lines, Backend's tables included;
  - objects fingerprint: 337 objects;
  - exact top-10 and HNSW;
  - the gate opened: 76 events from the live ledger, 75 samples and the drill's takedown;
  - the post-backup takedown is back: taken down by an admin the restored database lacks, 1 audit row, the
    control skill still public.

  `ledger-dump` replayed the first version of each of the 37 sample keys that have a second version, and named
  them in its warning. Whole drill 66.4 s; ledger replay 4.5 s.
- **Replay again** into the restored target: same counts, same checksum of `skills`. It's idempotent.
- **Negative control, against Backend's head before #160 (fb32ce4):** the drill FAILED as it should. The replay
  hit `ForeignKeyViolation ... fk_skills_taken_down_by` (the admin is not in the restored database) and applied
  nothing. `restore.sh` exited 4 with `LEDGER GATE: Backend's ledger replay FAILED` and "the registry must stay
  closed".
- **Refused before any write, live:**
  - no API image;
  - a `--ledger-from` project without a running objectstore.

  Both targets had no tables afterwards.
- **Self-test** (`test-restore-guards.sh`, in CI): 39 checks, 20 of them new, covering:
  - the replay runs after `pg_restore` and the objects fingerprint;
  - the live ledger is read before `DROP DATABASE` and again after;
  - each refusal above writes nothing;
  - a failed replay and a replay of the backup's copy exit 4;
  - into main, the ledger isn't read before the confirmation when the buckets will come from the backup.

  Against the previous `restore.sh`, 26 of the 39 fail.
- **Not run:** `--into-main` against a real main stack (as before), and `drill.sh main`.

## Open for production

Answers to Data Engineering's questions for OPS-12 (`data/docs/backup-restore.md`, section 4), for the local
stack. Production waits for the staging environment (OPS-06).

| Question | Local stack (now) | Production |
|---|---|---|
| 1. Method | Logical: `pg_dump -Fc` + `pg_dumpall --globals-only` | Open. Likely physical base backups with WAL archiving (point-in-time recovery, keeps the HNSW index), or the provider's snapshots |
| 2. How often, how long, where | By hand, to the gitignored `backups/` | Open |
| 3. RPO and RTO | None set. Measured restore: 9 s for 20,000 chunks | Open. With logical dumps, the RTO of a large database is hours (index rebuild) |
| 4. A staging database for the drill | The drill makes its own scratch project | OPS-06 |
| 5. Object storage | A full copy of every bucket (`objects.tar`), the ledger with its policy and every version included, restored and compared by the drill | Open: versioning (beyond the ledger) or replication |
| 6. Roles and grants | In the backup (`globals.sql`), restored and compared | Open: from the secret store, not from a dump |
| 7. Who runs the drill, how often | DevOps, as listed under [The restore drill](#the-restore-drill); results in this file | The same, on staging |
| 8. Scheduled backups and alerts | None (local) | Open: a missing or failed backup should alert through OPS-10's Alertmanager |
