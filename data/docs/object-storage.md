# Object storage (DE-03)

Status: draft for review by Backend and DevOps. Owner: Data Engineering.

Postgres holds metadata, chunks and embeddings. Large files live in S3-compatible object storage:
raw pages, clean text and compiled skill packages. The database stores only the object key.

## 1. What goes where

| Data | Stored in | Why |
| --- | --- | --- |
| Raw fetched page (HTML, PDF, Markdown) | object storage, `raw` bucket | Large, binary, kept 30 days for re-processing and audits |
| Clean text from `extract_page()` | object storage, `clean` bucket | Input to chunking; kept until a newer version replaces it |
| Skill packages (`SKILL.md` + references) | object storage, `packages` bucket | Output of the Compilers, downloaded by users |
| Sources, documents, chunks, embeddings | Postgres (`knowledge` schema) | Queried, filtered and searched |

AI never reads object storage. It reads `knowledge_chunks` only.

## 2. Buckets and key layout

- **Raw pages are content-addressed** by the document's `content_hash` (sha256 of the fetched bytes). The same
  bytes from the same host always get the same key, so a re-run writes nothing new. This keeps DE-05 idempotent.
- **Clean text is keyed by document and extraction version,** not by content hash: `<document_id>/<extract_fingerprint>`.
  `extract_fingerprint` is AI's `ExtractConfig.fingerprint()` (the same value as in `chunk_config`; AI finished the function on
  1 November 2026, so the pipeline always has it and `v0` is no longer written). Re-running the same document with the same extraction
  gives the same key.

| Bucket | Key pattern | Example |
| --- | --- | --- |
| `skillforge-raw` | `<host>/<hash[0:2]>/<hash>.<ext>` | `docs.python.org/3f/3f9a....html` |
| `skillforge-clean` | `<document_id>/<extract_fingerprint>.txt` | `3b9f2c1e-.../f33bf1b5...5483.txt` |
| `skillforge-packages` | `<skill_id>/<version>/<platform>/package.zip` | `3f2b9c1e-8a4d-4e6f-9b2a-7c5d1e0f4a6b/3/claude_code/package.zip` |

- **The packages key in the table is the final key** of a published skill (decisions approved on 8 December 2026; details below).
  Until BE-11 uses it, Backend's code writes a **provisional key per compilation**: `<project_id>/<compilation_id>/<checksum>/package.zip` (Backend, PR #73,
  commit `40e89f3`; read, not run by DE; not on `main`). That key is not part of this decision.
- The 2-character prefix of raw keys spreads objects across prefixes.
- **Why the clean key has the document id.** Two documents can have the same `content_hash` (the same page text on two
  sources). With a hash-only key they would share one clean object, and deleting the old version of one document
  would delete the clean text the other still uses. With `<document_id>` in the key, every document owns its own
  objects, so deleting one can never touch another's.
- **Why the clean key has the extraction version.** The same document, extracted with another config (or after AI
  bumps `EXTRACTION_VERSION`), gives different clean text. A different `extract_fingerprint` is a different key, so the
  old and the new extraction sit side by side during a rebuild and never overwrite each other. Once the new
  extraction is live, DE-05 deletes the document's other `<document_id>/<old fingerprint>.txt` objects.
- Object metadata: `content-type`, `source-url` (normalised), `crawl-run-id`, `fetched-at`.
- `documents` already references the objects by key, in `schema-draft.sql`: `raw_object_key` and
  `clean_object_key` (text, NULL until the object exists), with `raw_deleted_at` and `clean_deleted_at`
  set when the object is removed. `record_document_version()` takes the raw key as `p_raw_object_key`.
  No column needs to be added. The packages bucket is not referenced from the `knowledge` schema.

### The final package key (approved 8 December 2026)

`<skill_id>/<version>/<platform>/package.zip` (AI, Zaid: the compiler produces one package per platform).

| Part | Rule |
| --- | --- |
| `skill_id` | a UUID, 36 characters, lower case: `0-9`, `a-f` and the hyphens in their standard places. No slug and no path separator (Backend, Abdo) |
| `version` | a whole number from 1 to 2147483647, digits `0-9` only, no leading zeros. Versions are ordered **as numbers, not as text** (10 is after 9) |
| `platform` | from the same closed list as DE-12: `claude_code`, `codex` |

**Check a key before any use of it**, against the whole string (in Python `re.fullmatch`, not `re.match`):

```
[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/[1-9][0-9]{0,9}/(claude_code|codex)/package\.zip
```

The expression lets through numbers of ten digits above the maximum, so **also compare `int(version) <= 2147483647`**. No code does this check yet.

## 3. Write order and consistency

Object storage and Postgres cannot share a transaction, so the pipeline follows one order.

**Writing (a fetched page):**

1. Upload the object. If the key already exists, skip the upload (the object keeps its first upload time).
2. In one Postgres transaction: `record_document_version()` and store the key.
3. If step 2 fails, the object stays as an orphan. A daily sweep deletes objects that no row
   references and that are older than 24 hours.

**Deleting raw (the daily job, DE-05):** the order is the reverse, database first:

1. Find raw objects whose first upload is more than 30 days old (the object's `LastModified`).
2. In one Postgres transaction, for every `documents` row with that `raw_object_key`: set `raw_deleted_at = now()` and
   `raw_object_key = NULL`. Update every row with the key, not one: two sources on the same host with the same bytes
   share a raw key.
3. After the commit, delete the object. If the delete fails, the object is an orphan and the orphan sweep removes it.

Because the row is cleared before the object goes, **a row never points to a missing object**: either the key is set
and the object exists, or the key is NULL and `raw_deleted_at` says it was removed. The bucket rule below is not part
of this guarantee. It is a safety net that should never fire.

**Re-fetching an unchanged page does not extend the 30 days.** `record_document_version()` refreshes `fetched_at`,
but the upload is skipped (step 1 above), so the object keeps its first upload time and the job counts 30 days from
that. The 30 days are from the first upload, not from `fetched_at`. If the raw object is already gone when the page
comes back (A, then B, then A again), the pipeline uploads it again, and that new object has its own 30 days; the
row gets the new key and `raw_deleted_at` is cleared.

## 4. Lifecycle (matches the agreed retention)

| Data | Rule | Who deletes |
| --- | --- | --- |
| Raw | Delete 30 days after the first upload | The daily DE-05 job: clears `raw_object_key`, sets `raw_deleted_at`, then deletes the object (section 3) |
| Raw (safety net) | Expire 35 days after upload | Bucket lifecycle rule. It only catches objects the job missed. If it ever fires, the next job run clears the key of any row whose object is gone |
| Clean text | Until a newer clean text replaces it | DE-05, in the transaction that deletes the old chunks and sets `clean_deleted_at` |
| Old chunks and embeddings | Deleted when newer clean text replaces it | DE-05 (`ON DELETE CASCADE` from chunks to embeddings) |
| Old `documents` rows | 90 days | DE-05 retention job |
| Packages | The last 5 versions of a skill are kept (successful ones: Backend, 5 November), **and every version in use**. All platforms of one version are kept or deleted **together**. **A takedown overrides this retention and covers all platforms** (8 December). **The job that does this is not written** | DevOps (the bucket's retention and deletion). Backend never deletes |
| Orphans, `raw` and `clean` only | 24 hours | Daily sweep |
| Compilation packages (provisional key): retention, orphans, and deletion when a project is deleted | **not decided** | Backend and DevOps decide. Not DE |

Clean text is deleted by the pipeline, not by a bucket rule, because it depends on database
state. A bucket rule would delete clean text that is still current.

## 5. Security

- All buckets are private. No public read, no public listing.
- Separate credentials per role:

| Role | raw | clean | packages |
| --- | --- | --- | --- |
| DE pipeline | read and write | read and write | none |
| Backend | none | none | upload and presigned URLs only (see below) |
| AI | none | none | none |

- Users download packages through short-lived presigned URLs (for example 15 minutes) issued by Backend.
- **Who runs the `packages` bucket (Backend review, 5 November 2026).** DevOps manages it: access permissions, retention and
  deletion. Backend is responsible only for the integration: uploading a package and issuing presigned URLs. Data
  Engineering does not read or write this bucket.
- Encryption at rest (server-side) and TLS in transit.
- Credentials come from environment variables, never from the repo.
- Raw pages are untrusted data. They are stored and parsed, never executed or rendered.
- Upload size limit per object (proposed: 20 MB). Larger files are skipped and logged.
- **Packages:** Backend's code limits a package to **20 MiB (20,971,520 bytes)**. It is Backend's limit, DevOps has not confirmed it, and it is a different
  limit from the one on the pages DE fetches (`MAX_BYTES` in `crawler/fetcher.py`), even though the number is the same today.

## 6. Local development: SeaweedFS (DevOps' decision, OPS-12)

The local object store is **SeaweedFS**, not MinIO: DevOps reports that MinIO's community edition has been source-only
since October 2025 and that its repository was archived on 25 April 2026 (`devops/compose.md`, "Object storage"; DE did
not check this itself). SeaweedFS speaks the S3 API, so the same code is meant to run locally and in production (AWS S3,
Cloudflare R2 or similar).

**Where it is:** in `compose.yaml` on the `DevOps` branch, profile `objectstore`, image `chrislusf/seaweedfs:4.53`.
**It is not on `main` yet.** A one-shot `objectstore-init` creates the three buckets and the raw lifecycle rule and reads
it back. Only the S3 port is published, on `127.0.0.1:9000`.

Environment variables the pipeline reads (`S3Storage.from_env`):

| Variable | Example (local) |
| --- | --- |
| `S3_ENDPOINT` | `http://127.0.0.1:9000` (`http://objectstore:8333` from another compose service) |
| `S3_ACCESS_KEY` / `S3_SECRET_KEY` | from `.env` |
| `S3_REGION` | optional, default `us-east-1` |

The bucket names are **constants in the code** (`storage/base.py`: `skillforge-raw`, `skillforge-clean`,
`skillforge-packages`). An earlier version of this document listed `S3_BUCKET_*` variables; the code does not read them.

The local store has one key pair: the per-role credentials of section 5 are not set up locally.

### Backend's variables (`PackageStorage.from_env`, packages bucket only)

Read from `backend/app/services/package_storage.py` at commit `40e89f3` (not on `main`; not run by DE).

| Variable | Required | Meaning |
| --- | --- | --- |
| `S3_ENDPOINT` | yes | where Backend uploads |
| `S3_ACCESS_KEY` | yes | |
| `S3_SECRET_KEY` | yes | |
| `S3_REGION` | no | default `us-east-1` |
| `S3_PUBLIC_ENDPOINT` | no | used to sign download URLs that work from outside the Docker network. **DE does not read it.** **In production it must be `https`** (see below) |

Backend's note also has `PACKAGE_STORAGE_ENABLED=false` (`backend/docs/package-builder.md`).

**`https` in production:** Backend's **PR #77 (still open; not in #73)** refuses to start when `APP_ENV == "production"` and the download endpoint
(`S3_PUBLIC_ENDPOINT`, or `S3_ENDPOINT` when there is none) is not `https` (read at commit `1ba243e`, `backend/app/core/config.py`; not run by DE).

### Test plan for `s3.py` on SeaweedFS (**not run: nothing in this section was tried by DE**)

DevOps' `objectstore-init smoke` makes the same boto3 calls, but not through `S3Storage`, and the unit tests use a fake
client. This plan runs DE's own class against the real store. Use a **scratch compose project** with empty volumes:
several steps delete objects.

| # | What | Expected |
| --- | --- | --- |
| 1 | `head` and `exists` on a missing key | `None` and `False`: the store's error code is one of `404`, `NoSuchKey`, `NotFound` (`head_object`) |
| 2 | `put` a new key, then `head` | `True`; same size; `last_modified` has a time zone (the daily job subtracts it from an aware time) |
| 3 | `put` the same key again, other bytes, some seconds later | `False`; bytes **and `last_modified` unchanged** (the 30 days count from it) |
| 4 | `get`; `get` on a missing key | the bytes; `ObjectNotFound` (`get_object`) |
| 5 | `delete`, then `delete` again | no error both times; `exists` is `False` (`delete_object`) |
| 6 | `list` with and without a prefix, with **more than 1,000 keys** | every key once, with size and time (`list_objects_v2` paginator) |
| 7 | `put` with the content type and the three metadata fields of the pipeline (`source-url`, `crawl-run-id`, `fetched-at`), with a long URL and an empty `crawl-run-id` | stored and returned by `head_object` unchanged. A URL with non-ASCII characters: record what happens |
| 8 | an object of 20 MB | stored and read back identical |
| 9 | a wrong secret key | an error is raised, **not** treated as "missing" |
| 10 | restart the container | objects, their times and the lifecycle rule are still there |
| 11 | read the lifecycle of the three buckets | `skillforge-raw`: one enabled rule, 35 days; the other two: none |
| 12 | expiry itself, on a probe bucket with a rule whose date is in the past, then a manual lifecycle pass | the object is deleted. 35 real days cannot be waited for |
| 13 | `run_daily_storage_job` with a throwaway database and a `now` 31 days ahead; then remove a raw object by hand and run again | raw deleted and the rows cleared first; the missing key repaired; orphans swept |

**The 35 days are only the safety net** behind the daily job that deletes raw pages at 30 days (section 4). DevOps notes
that SeaweedFS runs expiry once a day, so an object can outlive its 35 days by up to a day.

**A restore resets the clock.** DevOps' restore cannot keep `LastModified` (`devops/runbooks/backup-restore.md`), so
after a restore a raw page counts its 30 and 35 days **from the restore** and can live longer than 30 days from its real
first upload. The original time is in the backup's manifest. No step uses it today: **open (DevOps, DE)**.

## 7. Open questions

- ~~Backend: do you own the `packages` bucket, and how many package versions do we keep?~~ **Answered by Backend, 5 November 2026:**
  DevOps manages the bucket (permissions, retention, deletion); Backend does the integration (upload, presigned URLs). Keep the
  last 5 successful versions, and never delete the version currently in use.
- DevOps: confirm you take the `packages` bucket, and what "successful" and "currently in use" mean for the retention job
  (it needs to know which version is in use, which is Backend's data).
- ~~DevOps: approve MinIO in `compose.yaml`~~ **Answered:** SeaweedFS (OPS-12, section 6). Open: which provider is used for staging (OPS-06)?
- DevOps: the 20 MB size limit and the 15-minute presigned URL time are proposals. Backend's 20 MiB package limit is not confirmed either.
- Backend and DevOps: retention and clean-up of the compilation packages (section 4). ~~The form of the final package key and its retention rule~~ **Answered, 8 December** (section 2). The job is not written.
- ~~DevOps: the 35-day safety-net rule on the raw bucket~~ **Set on the `DevOps` branch.** That `LastModified` is kept when the upload is skipped: step 3 of the test plan, not run.
- DevOps and DE: the restore resets `LastModified` (section 6).
