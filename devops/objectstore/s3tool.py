"""Object storage tool for the local stack (OPS-12): runs in the S3 tools image (devops/docker/s3tools.Dockerfile).

    python s3tool.py init          create the buckets and the raw lifecycle rule, then read the rule back (idempotent)
    python s3tool.py smoke         the boto3 calls Data Engineering's storage/s3.py makes, against every bucket
    python s3tool.py backup        every bucket (objects, metadata, lifecycle) as a tar stream on stdout
    python s3tool.py restore       a tar stream from `backup` on stdin, into the buckets (which must be empty)
    python s3tool.py fingerprint   one sorted line per bucket and object, to compare two stores with `diff`
    python s3tool.py check-empty   exit 0 when no bucket holds an object, 3 when one does (read-only; restore.sh)

Settings, from the environment: S3_ENDPOINT, S3_ACCESS_KEY, S3_SECRET_KEY, S3_REGION (default us-east-1): the same
names as data/docs/object-storage.md. Messages go to stderr, so stdout carries only data.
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
import time
import uuid
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

BUCKETS = ("skillforge-raw", "skillforge-clean", "skillforge-packages")
RAW_BUCKET = "skillforge-raw"
# 35 days: the safety net behind Data Engineering's daily 30-day delete job (data/docs/object-storage.md, section 4).
# The job clears the database row first, then deletes the object; this rule only catches objects the job missed.
RAW_EXPIRY_DAYS = 35
RAW_LIFECYCLE_RULES = [{
    "ID": "raw-safety-net-35-days",
    "Status": "Enabled",
    "Filter": {"Prefix": ""},
    "Expiration": {"Days": RAW_EXPIRY_DAYS},
}]
FORMAT = 1
_MISSING_CODES = {"404", "NoSuchKey", "NotFound"}   # as in Data Engineering's storage/s3.py
_NO_LIFECYCLE_CODES = {"NoSuchLifecycleConfiguration", "404", "NotFound"}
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


def client() -> Any:
    missing = [name for name in ("S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY") if not os.environ.get(name)]
    if missing:
        fail(f"missing settings: {', '.join(missing)} (copy them from .env.example to .env)")
    # The same arguments as Data Engineering's S3Storage.from_env(); only retries and timeouts are added.
    return boto3.client(
        "s3", endpoint_url=os.environ["S3_ENDPOINT"], aws_access_key_id=os.environ["S3_ACCESS_KEY"],
        aws_secret_access_key=os.environ["S3_SECRET_KEY"], region_name=os.environ.get("S3_REGION", "us-east-1"),
        config=Config(retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=5, read_timeout=60),
    )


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


def cmd_init() -> None:
    s3 = client()
    wait_ready(s3)
    for bucket in BUCKETS:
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
    for bucket in BUCKETS:
        if bucket != RAW_BUCKET and lifecycle_rules(s3, bucket) is not None:
            fail(f"{bucket}: has a lifecycle rule; only {RAW_BUCKET} may expire objects")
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


def cmd_backup() -> None:
    s3 = client()
    wait_ready(s3)
    manifest: dict[str, Any] = {"format": FORMAT, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                "buckets": []}
    written: set[str] = set()
    count = size = 0
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
        for bucket in existing_buckets(s3):
            entry: dict[str, Any] = {"name": bucket, "lifecycle": lifecycle_rules(s3, bucket), "objects": []}
            for item in list_objects(s3, bucket):
                key = item["Key"]
                obj = s3.get_object(Bucket=bucket, Key=key)
                body = obj["Body"].read()
                digest = hashlib.sha256(body).hexdigest()
                entry["objects"].append({
                    "key": key, "size": len(body), "sha256": digest, "etag": obj.get("ETag"),
                    "content_type": obj.get("ContentType"), "metadata": obj.get("Metadata", {}),
                    # Kept for the record: a restore cannot set it, so restored objects start a new expiry clock.
                    "last_modified_utc": obj["LastModified"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                })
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
        if manifest is None or manifest.get("format") != FORMAT:
            fail("the backup has no manifest.json, or another format")
        assert manifest is not None
        for entry in manifest["buckets"]:
            bucket = entry["name"]
            ensure_bucket(s3, bucket)
            if list_objects(s3, bucket):
                fail(f"{bucket}: is not empty; restore only into empty buckets (a scratch store, or a fresh volume)")
        for entry in manifest["buckets"]:
            bucket = entry["name"]
            if entry["lifecycle"] is not None:
                put_lifecycle(s3, bucket, entry["lifecycle"])
            for obj in entry["objects"]:
                body = (root / "blobs" / obj["sha256"]).read_bytes()
                extra: dict[str, Any] = {"Metadata": obj["metadata"] or {}}
                if obj["content_type"]:
                    extra["ContentType"] = obj["content_type"]
                s3.put_object(Bucket=bucket, Key=obj["key"], Body=body, **extra)
            say(f"{bucket}: {len(entry['objects'])} objects restored")
    say("restore ok")


def cmd_fingerprint() -> None:
    s3 = client()
    wait_ready(s3)
    lines: list[str] = []
    for bucket in existing_buckets(s3):
        lines.append(f"bucket\t{bucket}\tlifecycle={canonical(lifecycle_rules(s3, bucket))}")
        for item in list_objects(s3, bucket):
            obj = s3.get_object(Bucket=bucket, Key=item["Key"])
            digest = hashlib.sha256(obj["Body"].read()).hexdigest()
            # Not LastModified: a restore cannot keep it (see the runbook).
            lines.append("\t".join(["object", bucket, json.dumps(item["Key"]), str(item["Size"]), digest,
                                    str(obj.get("ContentType")), canonical(obj.get("Metadata", {}))]))
    sys.stdout.write("".join(f"{line}\n" for line in sorted(lines)))


EXIT_NOT_EMPTY = 3   # check-empty: a bucket holds objects (restore.sh tells this apart from a failure)


def cmd_check_empty() -> None:
    """Read-only: lists every bucket and asks each for one key. A restore target must be empty, and restore.sh asks
    before it touches the database, so a refusal leaves the database and the buckets as they were."""
    s3 = client()
    wait_ready(s3)
    buckets = existing_buckets(s3)
    full = [bucket for bucket in buckets if s3.list_objects_v2(Bucket=bucket, MaxKeys=1).get("Contents")]
    if full:
        say(f"not empty: {', '.join(full)} (of {len(buckets)} buckets)")
        raise SystemExit(EXIT_NOT_EMPTY)
    say(f"empty: {len(buckets)} buckets, no objects")


def cmd_sample(count: int) -> None:
    """Deterministic sample objects in Data Engineering's key layout (data/docs/object-storage.md), for the seeded
    restore drill only: never run against a store that holds real data."""
    s3 = client()
    wait_ready(s3)
    for i in range(count):
        digest = hashlib.sha256(f"page {i}".encode()).hexdigest()
        bucket, key, body, content_type = {
            0: (RAW_BUCKET, f"h{i % 50}.example.org/{digest[:2]}/{digest}.html",
                f"<html><body>sample page {i}</body></html>\n".encode() * (1 + i % 40), "text/html"),
            1: ("skillforge-clean", f"{uuid.UUID(digest[:32])}/{digest[32:]}.txt",
                f"clean text of sample page {i}\n".encode() * (1 + i % 60), "text/plain"),
            2: ("skillforge-packages", f"sample-skill-{i}/1.{i % 5}.0/package.zip", bytes(range(256)) * (1 + i % 20),
                "application/zip"),
        }[i % 3]
        s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type,
                      Metadata={"sample": "ops-12-drill", "index": str(i)})
    say(f"sample ok: {count} objects")


COMMANDS = {"init": cmd_init, "smoke": cmd_smoke, "backup": cmd_backup, "restore": cmd_restore,
            "fingerprint": cmd_fingerprint, "check-empty": cmd_check_empty}


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "sample" and argv[2].isdigit():
        cmd_sample(int(argv[2]))
        return 0
    if len(argv) != 2 or argv[1] not in COMMANDS:
        say(f"usage: s3tool.py {{{'|'.join(COMMANDS)}}} | sample <count>")
        return 2
    COMMANDS[argv[1]]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
