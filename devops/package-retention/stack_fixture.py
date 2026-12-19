"""test-stack.sh's fixture: seeds Backend's tables and the buckets, takes snapshots, checks the job's rights.

Runs inside the package retention image (boto3, psycopg), mounted by test-stack.sh, against a THROWAWAY compose project
only: it writes ledger events, which nothing can delete once the ledger's no-delete policy (#120) is on.

    seed1 | ... | seed8              as the database owner and the admin S3 key (DATABASE_URL, S3_ACCESS_KEY/SECRET_KEY)
    mark SKILL VERSION...            as the database owner: those versions' active rows -> pending_deletion, now (what
                                     Backend's mark_pending_deletion does; for marks its code would not make)
    backdate MINUTES                 every pending_deletion row's pending_deletion_at, MINUTES earlier (past the grace)
    backdate_takedown SKILL DAYS     the skill's taken_down_at, DAYS earlier (past Backend's 30 days)
    lock_then WAITERS [hold SKILL]   takes Backend's lock (140014) as Backend does, waits until WAITERS sessions wait
                                     for it, then (optionally) sets SKILL's retention_hold in the same transaction, and
                                     commits: the waiting jobs then run, in turn, on what was committed
    hold_state SKILL                 the skill's retention_hold: "true" or "false"
    remove KEY                       deletes one object from skillforge-packages (a run that crashed before reporting)
    state SKILL                      each version's rows: "<version>=<status>/<attempts>", per platform if they differ
    reports                          package_deletion_reports by result: "deleted=N failed=N"
    snapshot                         to stdout: each object of the 4 buckets (key, size, ETag, time, body sha256)
    keys BUCKET [PREFIX]             one key per line
    rights MARKED_KEY ACTIVE_KEY     with the JOB's credentials (through entrypoint.sh): every refusal it must get, and
                                     report_package_deletion on MARKED_KEY's row (pending, due; the job keeps it)
"""

import hashlib
import json
import os
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta

import boto3
import psycopg
from botocore.config import Config
from botocore.exceptions import ClientError

PACKAGES, LEDGER = "skillforge-packages", "skillforge-ledger"
BUCKETS = ("skillforge-raw", "skillforge-clean", PACKAGES, LEDGER)
PLATFORMS = ("claude_code", "codex")
# Fixed ids, so test-stack.sh can name them.
ADMIN = "00000000-0000-4000-8000-0000000000ad"
SKILL = {name: f"5c111000-0000-4000-8000-00000000000{n}" for n, name in enumerate("ABCDEFGH", start=1)}
LOCK_KEY = 140014  # Backend's lock_moderation_transaction
PROVISIONAL = f"{uuid.UUID(int=7)}/{uuid.UUID(int=8)}/{'a' * 64}/package.zip"


def s3():
    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT"],
        aws_access_key_id=os.environ["S3_ACCESS_KEY"],
        aws_secret_access_key=os.environ["S3_SECRET_KEY"],
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 2, "mode": "standard"}),
    )


def db():
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=False)


def key(skill: str, version: int, platform: str) -> str:
    return f"{SKILL[skill]}/{version}/{platform}/package.zip"


def add_versions(conn, s3c, skill: str, versions: dict[int, tuple]) -> None:
    """versions: number -> (retention_successful, retention_in_use). A row, a package row and an object per platform."""
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO skills (id, user_id, name) VALUES (%s, %s, %s) ON CONFLICT (id) DO NOTHING",
            (SKILL[skill], ADMIN, f"retention test {skill}"),
        )
        for number, (successful, in_use) in versions.items():
            cur.execute(
                "INSERT INTO skill_versions"
                " (skill_id, version_number, spec_data, retention_successful, retention_in_use)"
                " VALUES (%s, %s, '{}'::jsonb, %s, %s) RETURNING id",
                (SKILL[skill], number, successful, in_use),
            )
            version_id = cur.fetchone()[0]
            for platform in PLATFORMS:
                k = key(skill, number, platform)
                cur.execute(
                    "INSERT INTO packages (skill_version_id, target_platform, storage_key, checksum)"
                    " VALUES (%s, %s, %s, %s)",
                    (version_id, platform, k, hashlib.sha256(k.encode()).hexdigest()),
                )
                s3c.put_object(Bucket=PACKAGES, Key=k, Body=f"package {k}".encode())


def ledger_takedown(s3c, skill: str, days_ago: int = 0) -> str:
    """As Backend's LedgerStorage.append: a TakedownLedgerEvent, written once (If-None-Match). days_ago files it in
    the past (a ledger can't be backdated afterwards): the 30 days count from the event too."""
    event_id, now = str(uuid.uuid4()), datetime.now(UTC) - timedelta(days=days_ago)
    body = {
        "schema_version": 1,
        "event_id": event_id,
        "action": "takedown",
        "skill_id": SKILL[skill],
        "spec_fingerprints": [],
        "package_checksums": [],
        "admin_id": ADMIN,
        "reason": "retention test",
        "created_at": now.isoformat().replace("+00:00", "Z"),
    }
    k = f"ledger/{now:%Y/%m}/{event_id}.json"
    s3c.put_object(
        Bucket=LEDGER, Key=k, Body=json.dumps(body).encode(), ContentType="application/json", IfNoneMatch="*"
    )
    return event_id


def db_takedown(conn, skill: str, event_id: str) -> None:
    """As Backend's takedown_skill after the ledger write."""
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE skills SET is_public = false, taken_down_at = now(), taken_down_by = %s,"
            " takedown_reason = 'retention test' WHERE id = %s",
            (ADMIN, SKILL[skill]),
        )
        cur.execute(
            "INSERT INTO moderation_audit_log (id, skill_id, admin_id, action, reason)"
            " VALUES (%s, %s, %s, 'takedown', 'retention test')",
            (event_id, SKILL[skill], ADMIN),
        )


def seed1() -> None:
    s3c = s3()
    existing = {b["Name"] for b in s3c.list_buckets().get("Buckets", [])}
    if LEDGER not in existing:
        # The ledger bucket comes with #120 (objectstore-init); on a DevOps branch without it, the test makes it.
        s3c.create_bucket(Bucket=LEDGER)
        print(f"fixture: created {LEDGER} (objectstore-init does not make it on this branch)")
    with db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (id, email, role) VALUES (%s, 'retention-admin@test.invalid', 'admin')", (ADMIN,)
            )
        add_versions(conn, s3c, "A", {v: (True, False) for v in range(1, 6)})
        add_versions(conn, s3c, "B", {v: (True, v == 3) for v in range(1, 4)})
    # Not package keys of the final form, and other buckets: never touched.
    s3c.put_object(Bucket=PACKAGES, Key=PROVISIONAL, Body=b"provisional compile package")
    s3c.put_object(Bucket="skillforge-raw", Key="example.org/ab/ab12.html", Body=b"raw page")


def seed2() -> None:
    s3c = s3()
    with db() as conn:
        add_versions(conn, s3c, "A", {6: (True, False)})
        add_versions(conn, s3c, "C", {v: (True, v == 1) for v in range(1, 8)})
        # The ledger's event is 31 days old; the database's taken_down_at is now (backdate_takedown moves it).
        db_takedown(conn, "B", ledger_takedown(s3c, "B", days_ago=31))


def seed3() -> None:
    s3c = s3()
    with db() as conn:
        # D: version 3's success is not known yet -> the skill is held. E: the ledger has a takedown the DB lost.
        add_versions(conn, s3c, "D", {v: (None if v == 3 else True, False) for v in range(1, 8)})
        add_versions(conn, s3c, "E", {v: (True, False) for v in range(1, 3)})
    ledger_takedown(s3c, "E")


def seed4() -> None:
    with db() as conn:
        add_versions(conn, s3(), "A", {7: (True, False)})


def seed5() -> None:
    with db() as conn:
        add_versions(conn, s3(), "A", {8: (True, False)})


def seed6() -> None:
    # F: six versions, so Backend marks version 1; then a hold is set on F.
    with db() as conn:
        add_versions(conn, s3(), "F", {v: (True, False) for v in range(1, 7)})


def seed6b() -> None:
    # F version 7: version 2 would go, but F is held, so Backend marks nothing more of it.
    with db() as conn:
        add_versions(conn, s3(), "F", {7: (True, False)})


def seed7() -> None:
    # G: six versions; version 1 is raced over by two jobs.
    with db() as conn:
        add_versions(conn, s3(), "G", {v: (True, False) for v in range(1, 7)})


def seed8() -> None:
    # H: taken down 31 days ago (ledger and database); version 2's in_use is not known, so Backend skips it.
    s3c = s3()
    with db() as conn:
        add_versions(conn, s3c, "H", {1: (True, False), 2: (True, None)})
        db_takedown(conn, "H", ledger_takedown(s3c, "H", days_ago=31))
    backdate_takedown("H", "31")


def mark(skill: str, *versions: str) -> None:
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE packages p SET deletion_status = 'pending_deletion', pending_deletion_at = now()"
            " FROM skill_versions v WHERE v.id = p.skill_version_id AND v.skill_id = %s"
            " AND v.version_number = ANY(%s) AND p.deletion_status = 'active'",
            (SKILL[skill], [int(v) for v in versions]),
        )
        print(f"fixture: marked {cur.rowcount} rows of {skill} {' '.join(versions)}")


def backdate(minutes: str) -> None:
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE packages SET pending_deletion_at = pending_deletion_at - make_interval(mins => %s)"
            " WHERE deletion_status = 'pending_deletion'",
            (int(minutes),),
        )
        print(f"fixture: backdated {cur.rowcount} pending rows by {minutes} minutes")


def backdate_takedown(skill: str, days: str) -> None:
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE skills SET taken_down_at = taken_down_at - make_interval(days => %s) WHERE id = %s",
            (int(days), SKILL[skill]),
        )
        print(f"fixture: {skill}'s takedown backdated by {days} days ({cur.rowcount} row)")


def lock_then(waiters: str, *action: str) -> int:
    want = int(waiters)
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s::bigint)", (LOCK_KEY,))
        print(f"fixture: holding Backend's lock {LOCK_KEY}", flush=True)
        deadline = time.monotonic() + 600
        while True:
            # pg_locks is the lock manager's state now, not this transaction's snapshot.
            waiting = conn.execute(
                "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND classid = 0 AND objid = %s"
                " AND objsubid = 1 AND NOT granted",
                (LOCK_KEY,),
            ).fetchone()[0]
            if waiting >= want:
                break
            if time.monotonic() > deadline:
                print(f"fixture: only {waiting} of {want} sessions waited for the lock", flush=True)
                conn.rollback()
                return 1
            time.sleep(0.5)
        if action:
            if action[0] != "hold" or len(action) != 2:
                sys.exit("lock_then: the only action is `hold SKILL`")
            conn.execute(
                "UPDATE skills SET retention_hold = true, retention_hold_reason = 'retention test: set while the job"
                " waited for the lock' WHERE id = %s",
                (SKILL[action[1]],),
            )
            print(f"fixture: set {action[1]}'s retention_hold under the lock", flush=True)
        conn.commit()
        print(f"fixture: {waiting} sessions waited; lock released", flush=True)
    return 0


def hold_state(skill: str) -> None:
    with db() as conn:
        value = conn.execute("SELECT retention_hold FROM skills WHERE id = %s", (SKILL[skill],)).fetchone()[0]
    print("true" if value else "false", end="")


def remove(k: str) -> None:
    s3().delete_object(Bucket=PACKAGES, Key=k)


def state(skill: str) -> None:
    with db() as conn, conn.cursor() as cur:
        rows = cur.execute(
            "SELECT v.version_number, p.target_platform, p.deletion_status, p.deletion_attempts"
            " FROM packages p JOIN skill_versions v ON v.id = p.skill_version_id WHERE v.skill_id = %s"
            " ORDER BY 1, 2",
            (SKILL[skill],),
        ).fetchall()
    by_version: dict[int, list[tuple[str, str]]] = {}
    for version, platform, status, attempts in rows:
        by_version.setdefault(version, []).append((platform, f"{status}/{attempts}"))
    out = []
    for version, rows_ in by_version.items():
        values = {v for _, v in rows_}
        out.append(f"{version}=" + (values.pop() if len(values) == 1 else ",".join(f"{p}:{v}" for p, v in rows_)))
    print(" ".join(out), end="")


def reports() -> None:
    with db() as conn, conn.cursor() as cur:
        counts = dict(cur.execute("SELECT result, count(*) FROM package_deletion_reports GROUP BY 1").fetchall())
    print(f"deleted={counts.get('deleted', 0)} failed={counts.get('failed', 0)}", end="")


def snapshot() -> None:
    s3c, out = s3(), {}
    for bucket in BUCKETS:
        for page in s3c.get_paginator("list_objects_v2").paginate(Bucket=bucket):
            for item in page.get("Contents", []):
                body = s3c.get_object(Bucket=bucket, Key=item["Key"])["Body"].read()
                out[f"{bucket}/{item['Key']}"] = {
                    "size": item["Size"],
                    "etag": item["ETag"],
                    "last_modified": item["LastModified"].isoformat(),
                    "sha256": hashlib.sha256(body).hexdigest(),
                }
    print(json.dumps(out, indent=1, sort_keys=True))


def keys(bucket: str, prefix: str = "") -> None:
    for page in s3().get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            print(item["Key"])


def rights(marked_key: str, active_key: str) -> int:
    """With the job's own key and role: each of these must be refused. One JSON line each, then a summary."""
    s3c, ledger_key, failed, checks = s3(), None, 0, 0
    page = s3c.list_objects_v2(Bucket=LEDGER, Prefix="ledger/")
    ledger_key = page["Contents"][0]["Key"]
    package_key = s3c.list_objects_v2(Bucket=PACKAGES, Prefix=SKILL["A"] + "/")["Contents"][0]["Key"]

    def refused(name: str, call, sqlstates=("42501", "25006")) -> None:
        nonlocal failed, checks
        checks += 1
        try:
            call()
            ok, detail = False, "ALLOWED"
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            ok, detail = code in ("AccessDenied", "Forbidden", "403"), code
        except psycopg.Error as exc:
            ok, detail = exc.sqlstate in sqlstates, f"{exc.sqlstate} {type(exc).__name__}"
        failed += not ok
        print(json.dumps({"check": name, "ok": ok, "detail": detail}))

    refused("s3: put into the ledger", lambda: s3c.put_object(Bucket=LEDGER, Key="ledger/2026/12/x.json", Body=b"{}"))
    refused("s3: overwrite a ledger event", lambda: s3c.put_object(Bucket=LEDGER, Key=ledger_key, Body=b"{}"))
    refused("s3: delete a ledger event", lambda: s3c.delete_object(Bucket=LEDGER, Key=ledger_key))
    refused(
        "s3: batch-delete a ledger event",
        lambda: _batch_errors(s3c.delete_objects(Bucket=LEDGER, Delete={"Objects": [{"Key": ledger_key}]})),
    )
    refused(
        "s3: copy over a ledger event",
        lambda: s3c.copy_object(
            Bucket=LEDGER, Key=ledger_key, CopySource={"Bucket": LEDGER, "Key": ledger_key}, MetadataDirective="REPLACE"
        ),
    )
    refused("s3: put a package", lambda: s3c.put_object(Bucket=PACKAGES, Key=package_key, Body=b"x"))
    refused("s3: get a package", lambda: s3c.get_object(Bucket=PACKAGES, Key=package_key))
    refused("s3: list raw", lambda: s3c.list_objects_v2(Bucket="skillforge-raw"))
    refused("s3: delete in raw", lambda: s3c.delete_object(Bucket="skillforge-raw", Key="example.org/ab/ab12.html"))
    refused("s3: create a bucket", lambda: s3c.create_bucket(Bucket="retention-test-bucket"))
    refused(
        "s3: change the packages bucket's policy",
        lambda: s3c.put_bucket_policy(Bucket=PACKAGES, Policy=json.dumps({"Version": "2012-10-17", "Statement": []})),
    )

    def sql(statement: str):
        def call():
            with psycopg.connect(os.environ["DATABASE_URL"]) as conn, conn.cursor() as cur:
                cur.execute(statement)

        return call

    refused("db: update packages", sql("UPDATE packages SET deletion_status = 'active'"))
    refused("db: delete skill_versions", sql("DELETE FROM skill_versions"))
    refused("db: insert into skills", sql("INSERT INTO skills (user_id, name) VALUES (gen_random_uuid(), 'x')"))
    refused("db: read the specs", sql("SELECT spec_data FROM skill_versions"))
    refused("db: read the checksums", sql("SELECT checksum FROM packages"))
    refused("db: read users", sql("SELECT email FROM users"))
    refused("db: read the takedown reason", sql("SELECT takedown_reason FROM skills"))
    refused("db: read the retention hold's reason", sql("SELECT retention_hold_reason FROM skills"))
    refused("db: read the audit log", sql("SELECT * FROM moderation_audit_log"))
    refused("db: read the deletion reports", sql("SELECT * FROM package_deletion_reports"))
    refused("db: read deletion_attempts", sql("SELECT deletion_attempts FROM packages"))
    refused("db: create a table", sql("CREATE TABLE public.retention_probe (x int)"))
    # The same writes with the read-only default switched off for the transaction: the privileges refuse them too.
    read_write = "SET TRANSACTION READ WRITE; "
    refused(
        "db: update packages, in a read-write transaction",
        sql(read_write + "UPDATE packages SET deletion_status = 'active'"),
        sqlstates=("42501",),
    )
    refused(
        "db: delete skill_versions, in a read-write transaction",
        sql(read_write + "DELETE FROM skill_versions"),
        sqlstates=("42501",),
    )
    refused(
        "db: insert into skills, in a read-write transaction",
        sql(read_write + "INSERT INTO skills (user_id, name) VALUES (gen_random_uuid(), 'x')"),
        sqlstates=("42501",),
    )
    refused(
        "db: create a table, in a read-write transaction",
        sql(read_write + "CREATE TABLE public.retention_probe (x int)"),
        sqlstates=("42501",),
    )
    refused(
        "db: write a deletion report itself, in a read-write transaction",
        sql(
            read_write + "INSERT INTO package_deletion_reports (attempt_id, package_id, result)"
            " SELECT gen_random_uuid(), id, 'deleted' FROM packages LIMIT 1"
        ),
        sqlstates=("42501",),
    )
    refused(
        "db: mark a package deleted itself, in a read-write transaction",
        sql(read_write + "UPDATE packages SET deletion_status = 'deleted', deleted_at = now()"),
        sqlstates=("42501",),
    )
    refused("db: clear a retention hold", sql("UPDATE skills SET retention_hold = false"))
    refused(
        "db: clear a retention hold, in a read-write transaction",
        sql(read_write + "UPDATE skills SET retention_hold = false"),
        sqlstates=("42501",),
    )
    refused(
        "db: mark a package pending itself, in a read-write transaction",
        sql(read_write + "UPDATE packages SET deletion_status = 'pending_deletion', pending_deletion_at = now()"),
        sqlstates=("42501",),
    )

    # Backend's function, with the job's role. The marked row is one the job holds (the rule keeps it), so only these
    # calls report on it.
    def package_id(storage_key: str) -> str:
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn, conn.cursor() as cur:
            return str(cur.execute("SELECT id FROM packages WHERE storage_key = %s", (storage_key,)).fetchone()[0])

    marked, active, attempt = package_id(marked_key), package_id(active_key), str(uuid.uuid4())

    def report(pid: str, attempt_id: str, result: str, read_write: bool = True):
        def call():
            with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
                conn.read_only = not read_write
                with conn.transaction():
                    return conn.execute(
                        "SELECT public.report_package_deletion(%s::uuid, %s::uuid, %s)", (pid, attempt_id, result)
                    ).fetchone()[0]

        return call

    refused("db: report in a read-only transaction", report(marked, attempt, "failed", False), sqlstates=("25006",))
    refused("db: report on an active package", report(active, str(uuid.uuid4()), "deleted"), sqlstates=("P0001",))
    refused("db: report an unknown result", report(marked, str(uuid.uuid4()), "gone"), sqlstates=("P0001",))

    def allowed(name: str, call, expect=None) -> None:
        nonlocal failed, checks
        checks += 1
        try:
            got = call()
            ok, detail = (expect is None or got == expect), f"got {got!r}"
        except (ClientError, psycopg.Error) as exc:
            ok, detail = False, f"refused: {type(exc).__name__}"
        failed += not ok
        print(json.dumps({"check": name, "ok": ok, "detail": detail}))

    def scalar(statement: str):
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn, conn.cursor() as cur:
            return cur.execute(statement).fetchone()[0]

    # What it needs must still work, or the refusals above would prove nothing.
    allowed("s3: list the packages", lambda: bool(s3c.list_objects_v2(Bucket=PACKAGES).get("Contents")), True)
    allowed("s3: get a ledger event", lambda: s3c.get_object(Bucket=LEDGER, Key=ledger_key)["Body"].read()[:1], b"{")
    allowed(
        "db: read what the job reads",
        lambda: scalar(
            "SELECT count(*) > 0 FROM packages p JOIN skill_versions v ON v.id = p.skill_version_id"
            " JOIN skills s ON s.id = v.skill_id WHERE s.taken_down_at IS NULL OR v.retention_in_use"
        ),
        True,
    )
    allowed("db: every transaction is read-only by default", lambda: scalar("SHOW default_transaction_read_only"), "on")
    allowed(
        "db: read retention_hold (Backend's grant, #156)",
        lambda: scalar("SELECT count(*) >= 0 FROM skills WHERE NOT retention_hold"),
        True,
    )
    allowed(
        "db: take Backend's lock, read-only",
        lambda: scalar(f"SELECT count(*) = 1 FROM (SELECT pg_advisory_xact_lock({LOCK_KEY})) AS taken"),
        True,
    )
    allowed(
        "db: report a failed attempt (the row stays pending)", report(marked, attempt, "failed"), "pending_deletion"
    )
    allowed("db: the same attempt again is a no-op", report(marked, attempt, "failed"), "pending_deletion")
    refused("db: the same attempt_id with another result", report(marked, attempt, "deleted"), sqlstates=("P0001",))
    print(json.dumps({"summary": True, "checks": checks, "failed": failed}))
    return 1 if failed else 0


def _batch_errors(response: dict) -> None:
    errors = response.get("Errors", [])
    if errors:
        raise ClientError({"Error": {"Code": errors[0].get("Code", "")}}, "DeleteObjects")


if __name__ == "__main__":
    command, args = sys.argv[1], sys.argv[2:]
    steps = {
        "seed1": seed1,
        "seed2": seed2,
        "seed3": seed3,
        "seed4": seed4,
        "seed5": seed5,
        "seed6": seed6,
        "seed6b": seed6b,
        "seed7": seed7,
        "seed8": seed8,
    }
    if command in steps:
        steps[command]()
    elif command == "snapshot":
        snapshot()
    elif command == "keys":
        keys(*args)
    elif command == "rights":
        sys.exit(rights(*args))
    elif command == "lock_then":
        sys.exit(lock_then(*args))
    elif command in ("mark", "backdate", "backdate_takedown", "hold_state", "remove", "state", "reports"):
        {
            "mark": mark,
            "backdate": backdate,
            "backdate_takedown": backdate_takedown,
            "hold_state": hold_state,
            "remove": remove,
            "state": state,
            "reports": reports,
        }[command](*args)
    else:
        sys.exit(f"unknown command {command}")
