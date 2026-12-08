# Backup and restore of the local stack (OPS-12)

How to back up the local stack's PostgreSQL (with pgvector) and object storage, how to restore a backup, and
the restore drill that proves both work. Scripts: `devops/backup/`. Scope: the **local** stack (`compose.yaml`).
Staging and production backups are still open (see [Open for production](#open-for-production)).

## What is in a backup

| What | How | File in `backups/<project>-<UTC time>/` |
|---|---|---|
| The database `skillforge`: every schema (Data Engineering's `knowledge`, Backend's `public`), data, indexes, views, functions, grants, the `vector` extension | `pg_dump -Fc` | `postgres/skillforge.dump` |
| Roles, memberships, password hashes (`skillforge`, `skillforge_ai_reader`) | `pg_dumpall --globals-only` | `postgres/globals.sql` |
| What a correct restore must reproduce: row count and checksum of every table, and the definitions | `devops/backup/fingerprint.sql` | `postgres/fingerprint.tsv` |
| Every bucket (only when the `objectstore` profile is running): objects, content types, user metadata, lifecycle rules, and each object's original `LastModified` | `devops/objectstore/s3tool.py backup` | `objects/objects.tar`, `objects/fingerprint.tsv` |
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
- **A restore never merges or overwrites data.** It refuses a target database or bucket that already holds
  data, and it refuses a damaged backup (`SHA256SUMS`).
- **Restoring into the main project** needs `--into-main` and typing `restore skillforge` at the prompt (see
  [Restore into the main stack](#restore-into-the-main-stack)).
- Everything goes through `docker compose -p <project>` and service names, never container names.

## Back up

From the repo root, with the stack running (`docker compose up -d`, plus `--profile objectstore` for the buckets):

```
bash devops/backup/backup.sh
```

The last line it prints is the backup's folder. The buckets are included when `objectstore` is running in the
project; `--no-objects` skips them. `-p <project>` backs up another project.

## Before a migration
**Back up first, then migrate: never the other way round.** A migration changes the schema in place, and
production is never downgraded (Backend's `backend/docs/production-deployment.md`, BE-20), so the backup taken
just before it is the way back.

- **Locally**, before an `up` that brings new migrations (a new Backend pin in `devops/release/sources.env`, or
  `SOURCES=heads`): with the data you want to keep, start only the stores, back up, then go on.
  `docker compose up -d` (postgres and redis; `migrate` is in the `api` and `worker` profiles, so it doesn't run),
  and `docker compose --profile objectstore up -d objectstore` for the buckets. Then
  `bash devops/backup/backup.sh`, check it exits 0 and prints its folder, and only then
  `bash devops/compose/integration-day.sh`.
  - Example: the Backend pin `cb91c5e` brings `be17_project_ownership` (projects get an owner column; old
    projects have none) and a trace-context column on compile jobs.
- **OPS-16 deployments:** the deploy job backs up and checks the backup before it runs `migrate` as its own step
  ([release.md](../release.md), "Backup before migrate"). No backup, no migration.
- **If the migration fails:** stop; don't start the new version. Locally, restore the backup into the main stack
  ([Restore into the main stack](#restore-into-the-main-stack)) and go back to the previous pin. In production,
  the same restore, through a reviewer.

## Restore into a scratch project (the normal case)

```
bash devops/backup/restore.sh -p skillforge-restore backups/skillforge-<UTC time>
```

What it does:
1. Checks `SHA256SUMS`.
2. Starts `skillforge-restore` (its own volumes, no ports) and checks its mounts.
3. Refuses a target that holds data.
4. Restores the roles (`CREATE ROLE` becomes create-if-missing, then the `ALTER ROLE` lines set the attributes
   and password hashes).
5. Drops and recreates the database from the dump (`pg_restore --create --exit-on-error`). This rebuilds every
   index, the HNSW one included.
6. Runs `ANALYZE` (statistics are not in a dump; without them the planner may skip the HNSW index).
7. Restores the buckets.
8. **Compares** the restored fingerprints with the backup's and exits 1 if they differ.

The report (fingerprints, diffs, logs, timings) goes to `backups/restore-<project>-<UTC time>/`.

To look at the restored data: `docker compose -p skillforge-restore exec postgres psql -U skillforge -d skillforge`.
To remove it: `docker compose -p skillforge-restore down --volumes`.

## Restore into the main stack

Only to replace the main database. For example, after `docker compose down -v` deleted something you need.

1. Back up the current state first, even if it is broken: `bash devops/backup/backup.sh`.
2. Stop what writes to the database: `docker compose --profile api --profile worker stop api worker`.
3. Give postgres an empty volume. This **deletes the current database**:
   `docker compose rm -sf postgres`, then `docker volume rm skillforge_pgdata`, then `docker compose up -d postgres`.
   The first-start init creates the empty schema.
4. For the buckets too: `docker compose --profile objectstore rm -sf objectstore`, then
   `docker volume rm skillforge_objectdata`, then `docker compose --profile objectstore up -d objectstore`. Don't
   run `objectstore-init` first; the restore brings the buckets and their lifecycle rules.
5. Run `bash devops/backup/restore.sh -p skillforge --into-main backups/<backup>` and type `restore skillforge`.
6. Start the rest again: `docker compose up -d` with your usual profiles.

Steps 2 to 4 are deliberately manual: no script deletes a main volume. The `--into-main` path has not been run
against a real main stack. Its steps are the same as a scratch restore's, which the drill runs every time,
except for the confirmation prompt.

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

## The restore drill

```
bash devops/backup/drill.sh main                      # source: the running main project, read-only
bash devops/backup/drill.sh seeded [CHUNKS] [OBJECTS] # source: a new seeded project (default 20000 and 300)
```

- **`main`:** backs up the running main project (read-only), restores it into `skillforge-drill-<id>`, compares,
  and removes the scratch project. Start postgres yourself first; the drill never does.
- **`seeded`:** builds a separate source project `skillforge-drillsrc-<id>` (own volumes, no ports). It gets
  Data Engineering's schema through the normal first-start init, `data/bench/generate.sql` and
  `build_index.sql` (random unit vectors, 10 chunks per document, HNSW), the buckets, and sample objects in
  their key layout. Then the same backup, restore and compare as `main`. Both projects are removed at the end.
- **Checks:**
  - the Postgres fingerprint: row count and checksum of every table, columns, constraints, indexes (the HNSW
    one valid), views, functions, sequences, grants, extensions, roles with their password hashes;
  - the objects fingerprint: keys, sizes, sha256, content types, metadata, lifecycle rules;
  - when there are embeddings: the exact top-10 of a stored vector is identical in source and restore, and
    the planner uses the restored HNSW index.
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

## Open for production

Answers to Data Engineering's questions for OPS-12 (`data/docs/backup-restore.md`, section 4), for the local
stack. Production waits for the staging environment (OPS-06).

| Question | Local stack (now) | Production |
|---|---|---|
| 1. Method | Logical: `pg_dump -Fc` + `pg_dumpall --globals-only` | Open. Likely physical base backups with WAL archiving (point-in-time recovery, keeps the HNSW index), or the provider's snapshots |
| 2. How often, how long, where | By hand, to the gitignored `backups/` | Open |
| 3. RPO and RTO | None set. Measured restore: 9 s for 20,000 chunks | Open. With logical dumps, the RTO of a large database is hours (index rebuild) |
| 4. A staging database for the drill | The drill makes its own scratch project | OPS-06 |
| 5. Object storage | A full copy of every bucket (`objects.tar`), restored and compared by the drill | Open: versioning or replication |
| 6. Roles and grants | In the backup (`globals.sql`), restored and compared | Open: from the secret store, not from a dump |
| 7. Who runs the drill, how often | DevOps, as listed under [The restore drill](#the-restore-drill); results in this file | The same, on staging |
| 8. Scheduled backups and alerts | None (local) | Open: a missing or failed backup should alert through OPS-10's Alertmanager |
