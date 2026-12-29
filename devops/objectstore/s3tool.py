"""Object storage tool for the local stack (OPS-12): runs in the S3 tools image (devops/docker/s3tools.Dockerfile).

    python s3tool.py init          create the buckets, the raw lifecycle rule, the ledger policy and versioning, read
                                   them back, and check what the ledger key may do (idempotent; writes no object)
    python s3tool.py smoke         the boto3 calls Data Engineering's storage/s3.py makes, against DE's three buckets
    python s3tool.py backup        every bucket (objects, metadata, lifecycle, policy, versioning, and every version of
                                   a versioned bucket) as a tar stream on stdout
    python s3tool.py restore       a tar stream from `backup` on stdin, into the buckets (which must be empty)
    python s3tool.py fingerprint   one sorted line per bucket and object, to compare two stores with `diff`
    python s3tool.py check-empty   exit 0 when no bucket holds an object, 3 when one does (read-only; restore.sh)
    python s3tool.py ledger-dump   the ledger's takedown events as JSONL on stdout, for Backend's replay (read-only;
                                   restore.sh). Each key's FIRST version: the write-once record
    python s3tool.py ledger-check T R   the ledger's write-once rules and a T-writer race, R rounds. WRITES objects
                                   that cannot be deleted: a scratch store only

Settings, from the environment: S3_ENDPOINT, S3_ACCESS_KEY, S3_SECRET_KEY, S3_REGION (default us-east-1): the same
names as data/docs/object-storage.md; init and ledger-check also S3_LEDGER_ACCESS_KEY and S3_LEDGER_SECRET_KEY.
Messages go to stderr, so stdout carries only data.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

BUCKETS = ("skillforge-raw", "skillforge-clean", "skillforge-packages")   # Data Engineering's; `smoke` tests these
RAW_BUCKET = "skillforge-raw"
# Write-once: ledger/<yyyy>/<mm>/<event_id>.json, written with If-None-Match: * by the ledger key alone
# (S3_LEDGER_ACCESS_KEY, an identity the objectstore service defines with Read and Write on this bucket only).
# SeaweedFS's Write includes DeleteObject, so this policy denies every delete, to the admin key too. SeaweedFS 4.53
# keeps but does not evaluate the s3:if-none-match condition key (devops/objectstore/evidence/), so the policy cannot
# require the header: an overwrite is refused only when the writer sends If-None-Match: * (devops/compose.md). The
# fallback is versioning: a PUT without the header adds a version, and the original stays as a prior version that
# nobody can delete (the policy covers DeleteObjectVersion, and a delete marker needs DeleteObject).
LEDGER_BUCKET = "skillforge-ledger"
VERSIONED_BUCKETS = (LEDGER_BUCKET,)
LEDGER_POLICY = {
    "Version": "2012-10-17",
    "Statement": [{
        "Sid": "LedgerNoDelete",
        "Effect": "Deny",
        "Principal": "*",
        "Action": ["s3:DeleteObject", "s3:DeleteObjectVersion"],
        "Resource": f"arn:aws:s3:::{LEDGER_BUCKET}/*",
    }],
}
ALL_BUCKETS = (*BUCKETS, LEDGER_BUCKET)
# 35 days: the safety net behind Data Engineering's daily 30-day delete job (data/docs/object-storage.md, section 4).
# The job clears the database row first, then deletes the object; this rule only catches objects the job missed.
RAW_EXPIRY_DAYS = 35
RAW_LIFECYCLE_RULES = [{
    "ID": "raw-safety-net-35-days",
    "Status": "Enabled",
    "Filter": {"Prefix": ""},
    "Expiration": {"Days": RAW_EXPIRY_DAYS},
}]
# 2: each bucket also carries its policy and its versioning status, and a versioned bucket every version of every
# key (oldest first, `version` 0, 1, ...). `restore` reads 1 and 2; an older image refuses 2, so it can never restore
# the ledger without its no-delete policy or with only its current versions.
FORMAT = 2
READ_FORMATS = (1, 2)
_MISSING_CODES = {"404", "NoSuchKey", "NotFound"}   # as in Data Engineering's storage/s3.py
_NO_LIFECYCLE_CODES = {"NoSuchLifecycleConfiguration", "404", "NotFound"}
_NO_POLICY_CODES = {"NoSuchBucketPolicy", "404", "NotFound"}
_BLOB_NAME = re.compile(r"^blobs/[0-9a-f]{64}$")


def say(message: str) -> None:
    print(f"s3tool: {message}", file=sys.stderr, flush=True)


def fail(message: str) -> None:
    say(f"FAILED: {message}")
    raise SystemExit(1)


def error_code(exc: Exception) -> str | None:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return str(response.get("Error", {}).get("Code", "")) or None
    return None


def client(id_var: str = "S3_ACCESS_KEY", signing_var: str = "S3_SECRET_KEY", pool: int = 10) -> Any:
    missing = [name for name in ("S3_ENDPOINT", id_var, signing_var) if not os.environ.get(name)]
    if missing:
        fail(f"missing settings: {', '.join(missing)} (copy them from .env.example to .env)")
    # The same arguments as Data Engineering's S3Storage.from_env(); only retries, timeouts and the pool are added.
    return boto3.client(
        "s3", endpoint_url=os.environ["S3_ENDPOINT"], aws_access_key_id=os.environ[id_var],
        aws_secret_access_key=os.environ[signing_var], region_name=os.environ.get("S3_REGION", "us-east-1"),
        config=Config(retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=5, read_timeout=60,
                      max_pool_connections=pool),
    )


def ledger_client(pool: int = 10) -> Any:
    return client("S3_LEDGER_ACCESS_KEY", "S3_LEDGER_SECRET_KEY", pool)


_AUTH_CODES = {"SignatureDoesNotMatch", "InvalidAccessKeyId", "AccessDenied", "InvalidToken"}


def wait_ready(s3: Any, seconds: int = 120) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            s3.list_buckets()
            return
        except (BotoCoreError, ClientError) as exc:
            if error_code(exc) in _AUTH_CODES:   # the store is up and said no: waiting will not help
                fail(f"the object store refused the credentials ({error_code(exc)}): check S3_ACCESS_KEY and S3_SECRET_KEY")
            if time.monotonic() > deadline:
                fail(f"the object store did not answer within {seconds} s: {exc}")
            time.sleep(2)


def lifecycle_rules(s3: Any, bucket: str) -> list[dict[str, Any]] | None:
    try:
        return s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"]
    except ClientError as exc:
        if error_code(exc) in _NO_LIFECYCLE_CODES:
            return None
        raise


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def rules_match(actual: list[dict[str, Any]] | None, wanted: list[dict[str, Any]]) -> bool:
    if actual is None or len(actual) != len(wanted):
        return False
    keys = ("ID", "Status", "Filter", "Expiration")
    return all(canonical({k: a.get(k) for k in keys}) == canonical({k: w.get(k) for k in keys})
               for a, w in zip(actual, wanted))


def ensure_bucket(s3: Any, bucket: str) -> bool:
    try:
        s3.create_bucket(Bucket=bucket)
        return True
    except ClientError as exc:
        if error_code(exc) in {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}:
            return False
        raise


def put_lifecycle(s3: Any, bucket: str, rules: list[dict[str, Any]]) -> None:
    s3.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={"Rules": rules})
    back = lifecycle_rules(s3, bucket)
    if not rules_match(back, rules):
        fail(f"{bucket}: the lifecycle read back is not the one set: {canonical(back)}")


def bucket_policy(s3: Any, bucket: str) -> dict[str, Any] | None:
    try:
        return json.loads(s3.get_bucket_policy(Bucket=bucket)["Policy"])
    except ClientError as exc:
        if error_code(exc) in _NO_POLICY_CODES:
            return None
        raise


def put_policy(s3: Any, bucket: str, policy: dict[str, Any]) -> None:
    s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy))
    back = bucket_policy(s3, bucket)
    if canonical(back) != canonical(policy):
        fail(f"{bucket}: the policy read back is not the one set: {canonical(back)}")


def versioning(s3: Any, bucket: str) -> str | None:
    """"Enabled", "Suspended", or None for a bucket that never had versioning."""
    return s3.get_bucket_versioning(Bucket=bucket).get("Status") or None


def put_versioning(s3: Any, bucket: str, status: str) -> None:
    s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": status})
    if versioning(s3, bucket) != status:
        fail(f"{bucket}: versioning read back is {versioning(s3, bucket)!r}, not {status!r}")


def list_versions(s3: Any, bucket: str) -> list[dict[str, Any]]:
    """Every version of every key, each key's oldest first, with `version` = 0, 1, ... in that order. The store lists a
    key's versions newest first (as S3 does); that order is the only one used: version IDs are not sortable. Fails on
    a delete marker: under the no-delete policy there can be none, so one means someone removed the policy, and a
    backup that silently dropped it would hide that."""
    by_key: dict[str, list[dict[str, Any]]] = {}
    for page in s3.get_paginator("list_object_versions").paginate(Bucket=bucket):
        if page.get("DeleteMarkers"):
            fail(f"{bucket}: holds delete markers ({page['DeleteMarkers'][0]['Key']!r} ...), which the no-delete policy "
                 "should make impossible: find out who deleted, before backing up")
        for item in page.get("Versions", []):
            by_key.setdefault(item["Key"], []).append(item)
    out = []
    for key in sorted(by_key):
        newest_first = by_key[key]
        if [v["IsLatest"] for v in newest_first][:1] != [True] or sum(v["IsLatest"] for v in newest_first) != 1:
            fail(f"{bucket}: {key!r}: the store did not list the latest version first")
        for index, item in enumerate(reversed(newest_first)):
            out.append({**item, "version": index})
    return out


def refused(call: Any) -> bool:
    """True when the store answers AccessDenied; any other answer, success included, is False."""
    try:
        call()
    except ClientError as exc:
        return error_code(exc) == "AccessDenied"
    return False


def check_ledger_key() -> None:
    """What the ledger key may do, checked without writing an object: init leaves every bucket as empty as it found
    it, so a restore target that only ran init still passes restore.sh's check-empty."""
    s3 = ledger_client()
    probe = f"_init/{uuid.uuid4().hex}"
    try:
        s3.get_object(Bucket=LEDGER_BUCKET, Key=probe)
        fail(f"{LEDGER_BUCKET}: {probe} should not exist")
    except ClientError as exc:
        if error_code(exc) in _AUTH_CODES:
            fail(f"the object store refused S3_LEDGER_ACCESS_KEY ({error_code(exc)}): objectstore and objectstore-init "
                 "must read the same .env; after changing the key, recreate objectstore (docker compose --profile "
                 "objectstore up -d --force-recreate objectstore)")
        if error_code(exc) not in _MISSING_CODES:
            raise
    checks = [("reads the ledger (a missing key gives NoSuchKey)", True)]
    upload = s3.create_multipart_upload(Bucket=LEDGER_BUCKET, Key=probe)["UploadId"]
    s3.abort_multipart_upload(Bucket=LEDGER_BUCKET, Key=probe, UploadId=upload)
    checks.append(("writes to the ledger (a multipart upload, started and aborted: no object)", True))
    checks.append(("may not delete in the ledger", refused(lambda: s3.delete_object(Bucket=LEDGER_BUCKET, Key=probe))))
    checks.append(("may not list the ledger", refused(lambda: s3.list_objects_v2(Bucket=LEDGER_BUCKET, MaxKeys=1))))
    for bucket in BUCKETS:
        checks.append((f"may not read {bucket}", refused(lambda b=bucket: s3.get_object(Bucket=b, Key=probe))))
        checks.append((f"may not write to {bucket}",
                       refused(lambda b=bucket: s3.create_multipart_upload(Bucket=b, Key=probe))))
    # The same policy again: should the key be allowed, the check fails without having changed anything.
    checks.append(("may not change the ledger's policy",
                   refused(lambda: s3.put_bucket_policy(Bucket=LEDGER_BUCKET, Policy=json.dumps(LEDGER_POLICY)))))
    checks.append(("may not change the ledger's versioning", refused(lambda: s3.put_bucket_versioning(
        Bucket=LEDGER_BUCKET, VersioningConfiguration={"Status": "Enabled"}))))
    checks.append(("may not list the ledger's versions",
                   refused(lambda: s3.list_object_versions(Bucket=LEDGER_BUCKET, MaxKeys=1))))
    for name, ok in checks:
        say(f"ledger key: {'ok  ' if ok else 'FAIL'} {name}")
    if not all(ok for _, ok in checks):
        fail("the ledger key can do more than put and get in the ledger: check the objectstore service's identity file")


def cmd_init() -> None:
    s3 = client()
    wait_ready(s3)
    for bucket in ALL_BUCKETS:
        say(f"{bucket}: {'created' if ensure_bucket(s3, bucket) else 'already exists'}")
    current = lifecycle_rules(s3, RAW_BUCKET)
    if rules_match(current, RAW_LIFECYCLE_RULES):
        say(f"{RAW_BUCKET}: lifecycle already set")
    else:
        put_lifecycle(s3, RAW_BUCKET, RAW_LIFECYCLE_RULES)
        say(f"{RAW_BUCKET}: lifecycle set")
    # Read back, always: proves the rule the store holds now, not the one we sent.
    back = lifecycle_rules(s3, RAW_BUCKET)
    if not rules_match(back, RAW_LIFECYCLE_RULES):
        fail(f"{RAW_BUCKET}: lifecycle read back does not match: {canonical(back)}")
    say(f"{RAW_BUCKET}: lifecycle read back: {canonical(back)}")
    # The ledger included: an expiry rule there would delete past its no-delete policy.
    for bucket in ALL_BUCKETS:
        if bucket != RAW_BUCKET and lifecycle_rules(s3, bucket) is not None:
            fail(f"{bucket}: has a lifecycle rule; only {RAW_BUCKET} may expire objects")
    if canonical(bucket_policy(s3, LEDGER_BUCKET)) == canonical(LEDGER_POLICY):
        say(f"{LEDGER_BUCKET}: policy already set")
    else:
        put_policy(s3, LEDGER_BUCKET, LEDGER_POLICY)
        say(f"{LEDGER_BUCKET}: policy set")
    back_policy = bucket_policy(s3, LEDGER_BUCKET)
    if canonical(back_policy) != canonical(LEDGER_POLICY):
        fail(f"{LEDGER_BUCKET}: policy read back does not match: {canonical(back_policy)}")
    say(f"{LEDGER_BUCKET}: policy read back: {canonical(back_policy)}")
    # After the policy: versioning without it would keep old versions that anyone could delete.
    for bucket in VERSIONED_BUCKETS:
        if versioning(s3, bucket) == "Enabled":
            say(f"{bucket}: versioning already enabled")
        else:
            put_versioning(s3, bucket, "Enabled")
            say(f"{bucket}: versioning enabled")
        say(f"{bucket}: versioning read back: {versioning(s3, bucket)}")
    check_ledger_key()
    say("init ok")


def head(s3: Any, bucket: str, key: str) -> dict[str, Any] | None:
    # storage/s3.py S3Storage.head()
    try:
        return s3.head_object(Bucket=bucket, Key=key)
    except Exception as exc:  # noqa: BLE001 - the same handling as storage/s3.py
        if error_code(exc) in _MISSING_CODES:
            return None
        raise


def cmd_smoke() -> None:
    s3 = client()
    wait_ready(s3)
    run = uuid.uuid4().hex
    for bucket in BUCKETS:
        key = f"_smoke/{run}/object.txt"
        data = f"smoke {run}\n".encode()
        metadata = {"source": "ops-12-smoke", "run": run}
        checks: list[tuple[str, bool]] = []
        try:
            checks.append(("head_object of a missing key returns 404", head(s3, bucket, key) is None))
            # S3Storage.put(): head first, then put_object with Metadata and ContentType.
            s3.put_object(Bucket=bucket, Key=key, Body=data, Metadata=metadata, ContentType="text/plain")
            info = head(s3, bucket, key)
            checks.append(("head_object after put_object", info is not None
                           and int(info["ContentLength"]) == len(data) and "LastModified" in info))
            checks.append(("metadata and content type kept", info is not None and info.get("Metadata") == metadata
                           and info.get("ContentType") == "text/plain"))
            # S3Storage.get(): get_object(...)["Body"].read()
            checks.append(("get_object returns the bytes", s3.get_object(Bucket=bucket, Key=key)["Body"].read() == data))
            # S3Storage.list(): the list_objects_v2 paginator with Bucket and Prefix
            listed = [item for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"_smoke/{run}/")
                      for item in page.get("Contents", [])]
            checks.append(("list_objects_v2 finds it, with Size and LastModified",
                           [(i["Key"], int(i["Size"])) for i in listed] == [(key, len(data))]
                           and all("LastModified" in i for i in listed)))
            try:
                s3.get_object(Bucket=bucket, Key=f"_smoke/{run}/missing.txt")
                checks.append(("get_object of a missing key fails with NoSuchKey", False))
            except ClientError as exc:
                checks.append(("get_object of a missing key fails with NoSuchKey", error_code(exc) in _MISSING_CODES))
        finally:
            s3.delete_object(Bucket=bucket, Key=key)
        checks.append(("delete_object removes it", head(s3, bucket, key) is None))
        s3.delete_object(Bucket=bucket, Key=key)   # S3Storage.delete(): no error for a missing key
        checks.append(("delete_object of a missing key does not fail", True))
        for name, ok in checks:
            say(f"{bucket}: {'ok  ' if ok else 'FAIL'} {name}")
        if not all(ok for _, ok in checks):
            fail(f"{bucket}: smoke test failed")
    say("smoke ok")


def list_objects(s3: Any, bucket: str) -> list[dict[str, Any]]:
    return [item for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket)
            for item in page.get("Contents", [])]


def existing_buckets(s3: Any) -> list[str]:
    return sorted(b["Name"] for b in s3.list_buckets().get("Buckets", []))


def contents(s3: Any, bucket: str, status: str | None) -> list[dict[str, Any]]:
    """What a backup copies: every version of a bucket that has (or had) versioning, else the current objects. Each
    item has Key and Size, and for versions VersionId, IsLatest and `version` (0 = the key's oldest)."""
    return list_versions(s3, bucket) if status else list_objects(s3, bucket)


def holds_anything(s3: Any, bucket: str) -> bool:
    if s3.list_objects_v2(Bucket=bucket, MaxKeys=1).get("Contents"):
        return True
    if versioning(s3, bucket) is None:
        return False
    page = s3.list_object_versions(Bucket=bucket, MaxKeys=1)   # old versions or delete markers without a current one
    return bool(page.get("Versions") or page.get("DeleteMarkers"))


def get_item(s3: Any, bucket: str, item: dict[str, Any]) -> dict[str, Any]:
    extra = {"VersionId": item["VersionId"]} if "VersionId" in item else {}
    return s3.get_object(Bucket=bucket, Key=item["Key"], **extra)


def cmd_backup() -> None:
    s3 = client()
    wait_ready(s3)
    manifest: dict[str, Any] = {"format": FORMAT, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                "buckets": []}
    written: set[str] = set()
    count = size = 0
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
        for bucket in existing_buckets(s3):
            status = versioning(s3, bucket)
            entry: dict[str, Any] = {"name": bucket, "lifecycle": lifecycle_rules(s3, bucket),
                                     "policy": bucket_policy(s3, bucket), "versioning": status, "objects": []}
            for item in contents(s3, bucket, status):
                key = item["Key"]
                obj = get_item(s3, bucket, item)
                body = obj["Body"].read()
                digest = hashlib.sha256(body).hexdigest()
                record = {
                    "key": key, "size": len(body), "sha256": digest, "etag": obj.get("ETag"),
                    "content_type": obj.get("ContentType"), "metadata": obj.get("Metadata", {}),
                    # Kept for the record: a restore cannot set it, so restored objects start a new expiry clock.
                    "last_modified_utc": obj["LastModified"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
                if "version" in item:   # kept for the record too: a restore gives each version a new VersionId
                    record.update(version=item["version"], latest=item["IsLatest"], version_id=item["VersionId"])
                entry["objects"].append(record)
                if digest not in written:   # content-addressed: keys never become file paths
                    info = tarfile.TarInfo(f"blobs/{digest}")
                    info.size = len(body)
                    tar.addfile(info, io.BytesIO(body))
                    written.add(digest)
                count += 1
                size += len(body)
            manifest["buckets"].append(entry)
            say(f"{bucket}: {len(entry['objects'])} objects")
        data = json.dumps(manifest, indent=1, sort_keys=True).encode()
        info = tarfile.TarInfo("manifest.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    say(f"backup ok: {len(manifest['buckets'])} buckets, {count} objects, {size} bytes")


def cmd_restore() -> None:
    s3 = client()
    wait_ready(s3)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "blobs").mkdir()
        manifest: dict[str, Any] | None = None
        # Read the stream; accept only the two kinds of entry `backup` writes, never a path from the archive.
        with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as tar:
            for member in tar:
                handle = tar.extractfile(member) if member.isfile() else None
                if handle is None:
                    fail(f"unexpected entry in the backup: {member.name!r}")
                if member.name == "manifest.json":
                    manifest = json.loads(handle.read())
                elif _BLOB_NAME.match(member.name):
                    body = handle.read()
                    digest = member.name.split("/", 1)[1]
                    if hashlib.sha256(body).hexdigest() != digest:
                        fail(f"{member.name}: content does not match its sha256")
                    (root / "blobs" / digest).write_bytes(body)
                else:
                    fail(f"unexpected entry in the backup: {member.name!r}")
        if manifest is None or manifest.get("format") not in READ_FORMATS:
            fail("the backup has no manifest.json, or another format")
        assert manifest is not None
        for entry in manifest["buckets"]:
            bucket = entry["name"]
            ensure_bucket(s3, bucket)
            if holds_anything(s3, bucket):
                fail(f"{bucket}: is not empty; restore only into empty buckets (a scratch store, or a fresh volume)")
        for entry in manifest["buckets"]:
            bucket = entry["name"]
            # The policy first: the ledger is never without its no-delete rule, even if the restore stops halfway.
            if entry.get("policy") is not None:
                put_policy(s3, bucket, entry["policy"])
            # Then versioning, before any object, so the second and later versions of a key are added, not replaced.
            status = entry.get("versioning")
            if status:
                put_versioning(s3, bucket, "Enabled")
            if entry["lifecycle"] is not None:
                put_lifecycle(s3, bucket, entry["lifecycle"])
            # Each key's versions oldest first, so the store makes the newest the current one again. The first put of
            # a key sends If-None-Match (the bucket was checked empty); later versions of the key must not.
            for obj in sorted(entry["objects"], key=lambda o: (o["key"], o.get("version", 0))):
                body = (root / "blobs" / obj["sha256"]).read_bytes()
                extra: dict[str, Any] = {"Metadata": obj["metadata"] or {}}
                if obj["content_type"]:
                    extra["ContentType"] = obj["content_type"]
                if obj.get("version", 0) == 0:
                    extra["IfNoneMatch"] = "*"
                s3.put_object(Bucket=bucket, Key=obj["key"], Body=body, **extra)
            if status and status != "Enabled":
                put_versioning(s3, bucket, status)
            keys = len({obj["key"] for obj in entry["objects"]})
            say(f"{bucket}: {len(entry['objects'])} objects restored"
                + (f" ({keys} keys, every version, versioning {status})" if status else ""))
    say("restore ok")


def cmd_fingerprint() -> None:
    s3 = client()
    wait_ready(s3)
    lines: list[str] = []
    for bucket in existing_buckets(s3):
        line = f"bucket\t{bucket}\tlifecycle={canonical(lifecycle_rules(s3, bucket))}"
        policy, status = bucket_policy(s3, bucket), versioning(s3, bucket)
        # Each only when set, so a bucket without them prints as it did before (older backups' fingerprints).
        if policy is not None:
            line += f"\tpolicy={canonical(policy)}"
        if status:
            line += f"\tversioning={status}"
        lines.append(line)
        for item in contents(s3, bucket, status):
            obj = get_item(s3, bucket, item)
            digest = hashlib.sha256(obj["Body"].read()).hexdigest()
            # Not LastModified, not VersionId: a restore cannot keep them (see the runbook). The version's place in
            # its key's history (0 = oldest) and whether it is the current one, it does keep.
            fields = ["object", bucket, json.dumps(item["Key"]), str(item["Size"]), digest,
                      str(obj.get("ContentType")), canonical(obj.get("Metadata", {}))]
            if "version" in item:
                fields += [f"version={item['version']}", "latest" if item["IsLatest"] else "noncurrent"]
            lines.append("\t".join(fields))
    sys.stdout.write("".join(f"{line}\n" for line in sorted(lines)))


EXIT_NOT_EMPTY = 3   # check-empty: a bucket holds objects (restore.sh tells this apart from a failure)


def cmd_check_empty() -> None:
    """Read-only: lists every bucket and asks each for one key. A restore target must be empty, and restore.sh asks
    before it touches the database, so a refusal leaves the database and the buckets as they were."""
    s3 = client()
    wait_ready(s3)
    buckets = existing_buckets(s3)
    full = [bucket for bucket in buckets if holds_anything(s3, bucket)]
    if full:
        say(f"not empty: {', '.join(full)} (of {len(buckets)} buckets)")
        raise SystemExit(EXIT_NOT_EMPTY)
    say(f"empty: {len(buckets)} buckets, no objects")


_LEDGER_KEY = re.compile(r"^ledger/(\d{4})/(\d{2})/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.json$")


def cmd_ledger_dump() -> None:
    """Read-only. Backend's replay (backend/scripts/moderation_ledger.py replay) reads JSONL, one event per line; the
    ledger holds one event per key, written by Backend's LedgerStorage.append as a single line of JSON. So: every key
    under ledger/, its FIRST version (the write-once record: a later version can only come from a put without
    If-None-Match, which Backend never sends, so the first is the event and a later one is reported, not replayed),
    one line each, sorted by key. Keys outside ledger/ (ledger-check's _check/) are skipped and counted. A key under
    ledger/ that is not ledger/<yyyy>/<mm>/<event_id>.json, a body that is not one line of JSON, or an event_id or
    month that does not match its key stops the dump: the replay would otherwise get something nobody checked."""
    s3 = client()
    wait_ready(s3)
    if LEDGER_BUCKET not in existing_buckets(s3):
        fail(f"no {LEDGER_BUCKET} bucket in this store: there is no ledger to replay")
    status = versioning(s3, LEDGER_BUCKET)
    first: dict[str, dict[str, Any]] = {}
    later: dict[str, int] = {}
    skipped = 0
    for item in contents(s3, LEDGER_BUCKET, status):   # fails on a delete marker (see list_versions)
        key = item["Key"]
        if not key.startswith("ledger/"):
            skipped += 1
            continue
        if item.get("version", 0) == 0:
            first[key] = item
        else:
            later[key] = later.get(key, 0) + 1
    lines = []
    for key in sorted(first):
        match = _LEDGER_KEY.match(key)
        if not match:
            fail(f"{LEDGER_BUCKET}: {key!r} is not ledger/<yyyy>/<mm>/<event_id>.json")
        body = get_item(s3, LEDGER_BUCKET, first[key])["Body"].read()
        try:
            text = body.decode("utf-8").strip()
            event = json.loads(text)
        except (UnicodeDecodeError, ValueError):
            fail(f"{LEDGER_BUCKET}: {key!r} is not JSON")
        if "\n" in text or not isinstance(event, dict):
            fail(f"{LEDGER_BUCKET}: {key!r} is not one line holding one JSON object")
        year, month, event_id = match.groups()
        if event.get("event_id") != event_id:
            fail(f"{LEDGER_BUCKET}: {key!r} holds event_id {event.get('event_id')!r}, not the one in its key")
        if not str(event.get("created_at", "")).startswith(f"{year}-{month}-"):
            fail(f"{LEDGER_BUCKET}: {key!r} holds created_at {event.get('created_at')!r}, not in {year}-{month}")
        lines.append(text)
    sys.stdout.write("".join(f"{line}\n" for line in lines))
    sys.stdout.flush()
    if later:
        say(f"WARNING: {len(later)} ledger key(s) have later versions ({sum(later.values())} in all), written without "
            f"If-None-Match: only each key's first version is dumped. Find out who wrote them: {sorted(later)[:5]}")
    say(f"ledger-dump ok: {len(lines)} events from {LEDGER_BUCKET} (versioning {status or 'never enabled'}; "
        f"{skipped} keys outside ledger/ skipped; {len(later)} keys with later versions)")


def cmd_sample(count: int) -> None:
    """Deterministic sample objects in Data Engineering's key layout (data/docs/object-storage.md), for the seeded
    restore drill only: never run against a store that holds real data. The ledger's samples are well-formed takedown
    events (Backend's TakedownLedgerEvent, as LedgerStorage.append writes them) for skills that do not exist, so the
    drill's restore can replay them."""
    s3 = client()
    wait_ready(s3)
    extra_versions = 0
    for i in range(count):
        digest = hashlib.sha256(f"page {i}".encode()).hexdigest()
        event_id = str(uuid.UUID(digest[:32]))
        month = 1 + i % 12
        bucket, key, body, content_type = {
            0: (RAW_BUCKET, f"h{i % 50}.example.org/{digest[:2]}/{digest}.html",
                f"<html><body>sample page {i}</body></html>\n".encode() * (1 + i % 40), "text/html"),
            1: ("skillforge-clean", f"{uuid.UUID(digest[:32])}/{digest[32:]}.txt",
                f"clean text of sample page {i}\n".encode() * (1 + i % 60), "text/plain"),
            2: ("skillforge-packages", f"sample-skill-{i}/1.{i % 5}.0/package.zip", bytes(range(256)) * (1 + i % 20),
                "application/zip"),
            3: (LEDGER_BUCKET, f"ledger/2026/{month:02d}/{event_id}.json",
                json.dumps({"schema_version": 1, "event_id": event_id, "action": "takedown",
                            "skill_id": str(uuid.UUID(digest[32:])), "spec_fingerprints": [digest],
                            "package_checksums": [], "admin_id": str(uuid.UUID(digest[:32][::-1])),
                            "reason": f"drill sample {i}", "created_at": f"2026-{month:02d}-01T00:00:00Z"},
                           separators=(",", ":")).encode(), "application/json"),
        }[i % 4]
        s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type,
                      Metadata={"sample": "ops-12-drill", "index": str(i)})
        if bucket == LEDGER_BUCKET and i % 8 == 7:   # every other ledger key gets a second version (no If-None-Match)
            s3.put_object(Bucket=bucket, Key=key, Body=body.replace(b"}", b',"rewritten":true}'),
                          ContentType=content_type, Metadata={"sample": "ops-12-drill", "index": str(i), "v": "2"})
            extra_versions += 1
    say(f"sample ok: {count} objects, plus {extra_versions} second versions in {LEDGER_BUCKET}")


def status(exc: ClientError) -> str:
    return f"{exc.response['ResponseMetadata']['HTTPStatusCode']} {error_code(exc)}"


def attempt(call: Any) -> str:
    try:
        call()
        return "200"
    except ClientError as exc:
        return status(exc)


def cmd_ledger_check(threads: int, rounds: int) -> None:
    """The ledger's write-once behaviour, end to end. It WRITES objects that can never be deleted (under _check/), so
    run it only against a scratch store: never one that holds real data."""
    admin, s3 = client(), ledger_client(pool=threads * 2)
    wait_ready(admin)
    run = uuid.uuid4().hex[:12]
    key, first = f"_check/{run}/event.json", b'{"v":1}'
    checks: list[tuple[str, bool]] = []

    def put(body: bytes, target: str = key, **extra: Any) -> str:
        return attempt(lambda: s3.put_object(Bucket=LEDGER_BUCKET, Key=target, Body=body, **extra))

    def stored(target: str = key) -> bytes:
        return s3.get_object(Bucket=LEDGER_BUCKET, Key=target)["Body"].read()

    checks.append(("If-None-Match: * on a new key: 200", put(first, IfNoneMatch="*") == "200"))
    checks.append(("If-None-Match: * on the same key again: 412 PreconditionFailed",
                   put(b'{"v":2}', IfNoneMatch="*") == "412 PreconditionFailed"))
    checks.append(("the first body is still the one stored", stored() == first))
    checks.append(("ledger key: DeleteObject refused (AccessDenied)",
                   refused(lambda: s3.delete_object(Bucket=LEDGER_BUCKET, Key=key))))
    errors = s3.delete_objects(Bucket=LEDGER_BUCKET, Delete={"Objects": [{"Key": key}]}).get("Errors", [])
    checks.append(("ledger key: DeleteObjects (batch) refused for the key",
                   [(e["Key"], e["Code"]) for e in errors] == [(key, "AccessDenied")]))
    checks.append(("admin key: DeleteObject refused too (the bucket policy)",
                   refused(lambda: admin.delete_object(Bucket=LEDGER_BUCKET, Key=key))))
    checks.append(("the object survived every delete", stored() == first))
    checks.append(("ledger key: PutObject in another bucket refused",
                   refused(lambda: s3.put_object(Bucket=BUCKETS[0], Key=key, Body=b"x"))))
    checks.append(("ledger key: ListObjects refused", refused(lambda: s3.list_objects_v2(Bucket=LEDGER_BUCKET))))

    # The race: `threads` writers PUT the same new key at once, `rounds` times. Exactly one may win each round, and
    # the stored body must be the winner's: a check-then-write store would let several through.
    tally: dict[str, int] = {}
    bad_rounds = 0
    for r in range(rounds):
        target = f"_check/{run}/race-{r}.json"
        results: dict[int, str] = {}
        barrier = threading.Barrier(threads)

        def racer(i: int, target: str = target, results: dict[int, str] = results,
                  barrier: threading.Barrier = barrier) -> None:
            barrier.wait()
            results[i] = put(f'{{"writer":{i}}}'.encode(), target, IfNoneMatch="*")

        pool = [threading.Thread(target=racer, args=(i,)) for i in range(threads)]
        for thread in pool:
            thread.start()
        for thread in pool:
            thread.join()
        winners = [i for i, outcome in results.items() if outcome == "200"]
        for outcome in results.values():
            tally[outcome] = tally.get(outcome, 0) + 1
        if len(winners) != 1 or stored(target) != f'{{"writer":{winners[0]}}}'.encode():
            bad_rounds += 1
            say(f"race round {r}: winners {winners}, outcomes {sorted(results.values())}")
    race = (f"race: {threads} writers x {rounds} rounds, exactly one 200 per key and its body stored "
            f"(outcomes {canonical(dict(sorted(tally.items())))})")
    checks.append((race, bad_rounds == 0))

    # A put WITHOUT the header (SeaweedFS cannot be told to require it; evidence README): versioning keeps the original.
    checks.append(("versioning is Enabled on the ledger", versioning(admin, LEDGER_BUCKET) == "Enabled"))
    loose = f"_check/{run}/no-header.json"
    put(b'{"v":1}', loose, IfNoneMatch="*")
    outcome = put(b'{"v":2}', loose)
    say(f"note: PutObject WITHOUT If-None-Match onto an existing key: {outcome}, current now {stored(loose).decode()}")
    history = [v for v in list_versions(admin, LEDGER_BUCKET) if v["Key"] == loose]
    checks.append(("the overwrite added a version: 2 versions, the newest current",
                   [(v["version"], v["IsLatest"]) for v in history] == [(0, False), (1, True)]))
    original = history[0]["VersionId"] if history else "none"
    checks.append(("the original body is still there, as the prior version (get with its VersionId)",
                   s3.get_object(Bucket=LEDGER_BUCKET, Key=loose, VersionId=original)["Body"].read() == b'{"v":1}'))
    checks.append(("ledger key: deleting the prior version refused", refused(
        lambda: s3.delete_object(Bucket=LEDGER_BUCKET, Key=loose, VersionId=original))))
    checks.append(("admin key: deleting the prior version refused too", refused(
        lambda: admin.delete_object(Bucket=LEDGER_BUCKET, Key=loose, VersionId=original))))
    errors = admin.delete_objects(Bucket=LEDGER_BUCKET, Delete={"Objects": [{"Key": loose, "VersionId": original}]}
                                  ).get("Errors", [])
    checks.append(("admin key: DeleteObjects (batch) of the version refused",
                   [(e["Key"], e["Code"]) for e in errors] == [(loose, "AccessDenied")]))
    checks.append(("a delete without a version (a delete marker) refused",
                   refused(lambda: s3.delete_object(Bucket=LEDGER_BUCKET, Key=loose))))
    after = admin.list_object_versions(Bucket=LEDGER_BUCKET, Prefix=loose)
    checks.append(("still 2 versions and no delete marker",
                   len(after.get("Versions", [])) == 2 and not after.get("DeleteMarkers")))
    checks.append(("ledger key: ListObjectVersions refused",
                   refused(lambda: s3.list_object_versions(Bucket=LEDGER_BUCKET))))
    checks.append(("ledger key: suspending versioning refused", refused(lambda: s3.put_bucket_versioning(
        Bucket=LEDGER_BUCKET, VersioningConfiguration={"Status": "Suspended"}))))
    races = [v for v in list_versions(admin, LEDGER_BUCKET) if v["Key"].startswith(f"_check/{run}/race-")]
    checks.append((f"race keys: one version each ({len(races)} versions, {rounds} keys)", len(races) == rounds))
    for name, ok in checks:
        say(f"{'ok  ' if ok else 'FAIL'} {name}")
    if not all(ok for _, ok in checks):
        fail("ledger-check failed")
    say("ledger-check ok")


COMMANDS = {"init": cmd_init, "smoke": cmd_smoke, "backup": cmd_backup, "restore": cmd_restore,
            "fingerprint": cmd_fingerprint, "check-empty": cmd_check_empty, "ledger-dump": cmd_ledger_dump}


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "sample" and argv[2].isdigit():
        cmd_sample(int(argv[2]))
        return 0
    if len(argv) == 4 and argv[1] == "ledger-check" and argv[2].isdigit() and argv[3].isdigit():
        cmd_ledger_check(max(2, int(argv[2])), max(1, int(argv[3])))
        return 0
    if len(argv) != 2 or argv[1] not in COMMANDS:
        say(f"usage: s3tool.py {{{'|'.join(COMMANDS)}}} | sample <count> | ledger-check <threads> <rounds>")
        return 2
    COMMANDS[argv[1]]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
