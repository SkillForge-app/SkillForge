# Does our SeaweedFS honour conditional writes? (12 December 2026)

**Yes.** `PUT` with `If-None-Match: *` on a key that exists returns **412 PreconditionFailed** and keeps the first
object. Under concurrent writers it is atomic: exactly one `PUT` wins. Two limits shaped the design:

1. SeaweedFS's `Write` permission includes `DeleteObject`, so a key scoped to `Read`+`Write` on one bucket can still
   delete. A **bucket policy** that denies `s3:DeleteObject` closes that, for every key, the admin key included.
2. SeaweedFS **does not evaluate** the `s3:if-none-match` policy condition key. A policy can't make the header
   mandatory, so a `PUT` or `CopyObject` **without** the header still succeeds. The writer must always send it.
   The fallback, added on 13 December: **versioning** on the ledger. A header-less overwrite then becomes a new
   current version, and the original stays as a prior version that nobody can delete
   ([Versioning](#versioning-13-december-2026)).

## Setup

- `chrislusf/seaweedfs:4.53@sha256:ccad23e18639c8b98cee17e7100b95830a06077b56d8e5b006d6dcf8ec5e94a0`
  (`weed version`: `30GB 4.53 4ab66fb76 linux amd64`), `weed mini`: one process, one filer. This is the image and
  command `compose.yaml` runs.
- Docker 29.9.3 (Docker Desktop, Windows 11), Compose 5.7.0. boto3 1.44.3 (the S3 tools image), curl 8.21.0
  (`--aws-sigv4`).
- Throwaway stores only: a scratch container, then isolated compose projects (`-p <name>` with
  `devops/backup/compose.isolated.yaml`), each removed with its volume afterwards. Random throwaway keys, never
  printed. The main project was not touched.

## Results

### Raw HTTP (curl, signed), on the bare image

| Request | Key | Answer |
|---|---|---|
| `PUT` new key, `If-None-Match: *` | ledger | 200 |
| `PUT` same key, `If-None-Match: *` | ledger | **412** |
| `GET` it | ledger | 200, the first body |
| `CopyObject` onto an existing key, `If-None-Match: *` | ledger | **412** |
| `CopyObject` onto an existing key, no header | ledger | 200: **overwritten** |
| `PUT` onto an existing key, no header | ledger | 200: **overwritten** |
| `DELETE` an object, identity `Read:skillforge-ledger` + `Write:skillforge-ledger`, **no bucket policy** | ledger | **204: deleted** (why the policy is needed) |
| `DELETE`, with the bucket policy `Deny s3:DeleteObject, s3:DeleteObjectVersion` | ledger | 403 AccessDenied |
| `DELETE`, with the bucket policy | admin | 403 AccessDenied |
| `POST ?delete` (DeleteObjects, batch), with the bucket policy | ledger | 200 with `<Error><Code>AccessDenied</Code>` for the key; object still there |
| `PUT` / `DELETE ?policy` | ledger | 403 / 403 |
| `PUT ?lifecycle` (1-day expiry) | ledger | 403 |
| `PUT ?versioning`, `PUT ?acl` (public-read), `PUT ?tagging` | ledger | 403, 403, 403 |
| `DELETE` the bucket, `PUT` a new bucket | ledger | 403, 403 |
| `GET ?list-type=2` (list) | ledger | 403 |
| `PUT` into `skillforge-raw` | ledger | 403 |
| `GET ?policy` | ledger | 200 (it may read the policy; harmless) |
| Multipart: create, then abort | ledger | 200, 204; no upload left open (what init uses to check `Write` without an object) |
| Policy `Deny s3:PutObject` if `{"Null": {"s3:if-none-match": "true"}}` | ledger, admin | **403 for every PUT, with the header or without**: the condition key is never set, so the rule can't tell them apart. Removed again |

### Concurrent writers (boto3, `IfNoneMatch="*"`, a thread barrier, a new key per round)

| Writers x rounds | 200 | 412 | Rounds with != 1 winner, or a stored body that is not the winner's |
|---|---|---|---|
| 16 x 50 (bare image) | 50 | 750 | 0 |
| 32 x 200 (bare image) | 200 | 6,200 | 0 |
| 16 x 50 (`s3tool.py ledger-check`, the compose wiring) | 50 | 750 | 0 ([ledger-check.txt](ledger-check.txt)) |

Single node (`weed mini`, one filer). A cluster with several filers was not tested. The conclusion holds for the
stack we run, not for every SeaweedFS layout.

### The compose wiring (`compose.yaml` on this branch)

- `objectstore-init`: 4 buckets, the raw lifecycle and the ledger policy read back, and 11 checks of the ledger key
  (it can read the ledger and start a write there; it is refused a delete, a list, a policy change, and any read or
  write in the three other buckets). A second run changed nothing. `smoke` passed; `check-empty` said
  `4 buckets, no objects` after init: init writes no object.
- `s3tool.py ledger-check 16 50`: every check passed ([ledger-check.txt](ledger-check.txt), rerun on 13 December
  with versioning). Its `note` line records the overwrite without the header, and the checks after it record what
  versioning kept.
- Key rotation: with a new `S3_LEDGER_ACCESS_KEY`, `up -d` recreated the store. The new key worked, and the old one
  got `InvalidAccessKeyId`. A base64 secret (with `+`, `/`, `=`) worked.
- The start guards: an empty key or secret, a key equal to `S3_ACCESS_KEY`, a `"` or a space in either: the store
  refused to start (exit 1) with its message.
- Next to OPS-09's crawler identity (created with `weed shell s3.user.create`, stored in the filer): both keys
  worked as before, after a restart, and after the ledger key was rotated. The crawler was refused the ledger.
- Backup and restore: `drill.sh seeded 2000 300` passed (75 ledger objects, the policy line in the fingerprint
  equal). On the restored target, deletes by both keys were refused and a re-put got 412. A format-1 backup (the
  previous S3 tools image) restored with the new tool; the previous tool refused a format-2 backup. Details:
  `devops/runbooks/backup-restore.md`, "The ledger bucket".

## Versioning, 13 December 2026

The same pinned image. A scratch container first (curl and boto3), then the compose wiring.

| Step | Answer |
|---|---|
| `PUT ?versioning` `Enabled` (admin), then `GET ?versioning` | 200, `Enabled` |
| `PUT` new key, `If-None-Match: *` | 200 |
| `PUT` same key, `If-None-Match: *` | **412**: still enforced with versioning on |
| `PUT` same key, **no header** | 200: the new bytes are current |
| `ListObjectVersions` (admin) | 2 versions, newest `IsLatest`, no delete marker |
| `GET ?versionId=<the first>` (ledger key) | 200, **the original body** |
| `DELETE ?versionId=<the first>`, ledger key / admin key | 403 / 403 |
| `DeleteObjects` of that version, ledger key / admin key | `AccessDenied` / `AccessDenied` |
| `DELETE` without a version (would add a delete marker), ledger key / admin key | 403 / 403; still 2 versions, no marker |
| `CopyObject` onto the key, no header | 200: a third version, the others kept |
| `ListObjectVersions`, `PUT ?versioning` `Suspended` (ledger key) | 403, 403; versioning still `Enabled` |
| Race, 16 writers x 30 rounds, `If-None-Match: *` | one 200 per key, **one version per key**, every round |
| An object written **before** versioning was enabled, then overwritten without the header | kept as version `null`, body intact |
| `docker restart`, then all of the above read again | versioning `Enabled`, every version and body unchanged |

Then through `compose.yaml` on this branch: `objectstore-init` turned versioning on after the policy and read it
back (a second run: `already enabled`), and checked that the ledger key can't change versioning or list versions.
`s3tool.py ledger-check 16 50` ran its versioning checks too: the overwrite kept the original as version 0, its
deletes were refused, and there was one version per race key ([ledger-check.txt](ledger-check.txt)).
Backup and restore of every version: `devops/runbooks/backup-restore.md`, "The ledger bucket". A backup refuses
a ledger with a delete marker (tested), because there can be one only if someone removed the policy.

## Why not more

Not built.

- **A small ledger-writer service** holding the only key, with one call (`append(event)`) that always sends
  `If-None-Match: *`. It makes the rule structural instead of a review item. With versioning, a missed header
  loses nothing but leaves a key with two versions; the service would keep that from happening at all. Not
  wanted for now (decision of 13 December).
- **Re-test the condition key on each SeaweedFS upgrade:** if `s3:if-none-match` starts being evaluated, add the
  `Deny PutObject` rule above to `LEDGER_POLICY`.
