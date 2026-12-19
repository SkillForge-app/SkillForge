"""Package retention (DevOps): deletes old and taken-down skill packages from skillforge-packages.

The packages bucket is DevOps's to prune (data/docs/object-storage.md, sections 4 and 5: "Backend never deletes").
Keys: <skill_id>/<version>/<platform>/package.zip (the final key approved on 8 December 2026). The rule:

  retention  per skill, keep the 5 highest successful versions and every version in use; delete the other
             successful versions, all their platforms together. A version that is not successful is never deleted
             by retention. This is Backend's rule (backend/app/services/retention.py, Backend fb32ce4, #123),
             applied per skill: a skill whose metadata is incomplete is held, not guessed.
  takedown   overrides retention: every version and every platform of a taken-down skill goes, in use or not.

Where it reads that from, all read-only:
  Backend's database   skills.taken_down_at; skill_versions (version_number, retention_successful,
                       retention_in_use); packages (target_platform, storage_key, deletion_status). Its own role,
                       skillforge_package_retention, has SELECT on those columns and nothing else (init/db-init.sh).
  skillforge-ledger    the takedown events (ledger/<yyyy>/<mm>/<event_id>.json, Backend's BE-14 TakedownLedgerEvent).
                       Backend writes the event before its database commit, and a database restored from a backup can
                       lose a takedown the ledger kept (backend/app/services/moderation_ledger.py replays it), so a
                       takedown counts when its ledger event exists. The job lists and gets there; its S3 identity
                       has no put or delete on the ledger (init/s3-init.sh), and no code here writes to it.
  skillforge-packages  the objects themselves (list). The only bucket anything is deleted from.

Dry run by default: it plans and logs what it would delete. Deletion only with --apply.

    python package_retention.py run [--apply] [--max-deletes N]
    python package_retention.py schedule [--once]       once a day at PACKAGE_RETENTION_AT (UTC)
    python package_retention.py healthcheck

Exit codes of `run`: 0 done; 1 nothing or not everything was deleted because of an error (an input could not be read
completely, a ledger event is not understood, the plan is over --max-deletes, a delete failed); 3 done, but some
skills were held for a human (see the `held` lines). Every line on stdout is one JSON object (event
"package_retention"); the last is the summary.

Environment: DATABASE_URL, S3_ENDPOINT, S3_ACCESS_KEY, S3_SECRET_KEY, S3_REGION (default us-east-1),
PACKAGE_RETENTION_MAX_DELETES (default 1000). The schedule: PACKAGE_RETENTION_AT (HH:MM UTC, default 05:00),
PACKAGE_RETENTION_APPLY (exactly true or false), PACKAGE_RETENTION_TIMEOUT (seconds, default 3600).
How to run it, and the tests: devops/package-retention/README.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

PACKAGES_BUCKET = "skillforge-packages"
LEDGER_BUCKET = "skillforge-ledger"
KEEP = 5
MAX_VERSION = 2147483647
PLATFORMS = ("claude_code", "codex")  # DE's closed list (object-storage.md, "The final package key")
STATUSES = ("active", "pending_deletion", "deleted")  # Backend's packages.deletion_status
LEDGER_MAX_BYTES = 1 << 20

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_VERSION = r"[1-9][0-9]{0,9}"
FINAL_KEY = re.compile(rf"({_UUID})/({_VERSION})/(claude_code|codex)/package\.zip")
UNDER_SKILL = re.compile(rf"({_UUID})/.+")
UNDER_VERSION = re.compile(rf"({_UUID})/({_VERSION})/.+")
LEDGER_KEY = re.compile(rf"ledger/([0-9]{{4}})/([0-9]{{2}})/({_UUID})\.json")
UUID_ONLY = re.compile(_UUID)

EXIT_OK, EXIT_ERROR, EXIT_HELD = 0, 1, 3
ENTRYPOINT = "/app/entrypoint.sh"
STATE = Path("/tmp/package-retention-schedule.json")
HEARTBEAT_SECONDS = 30
STALE_SECONDS = 120
KILL_GRACE = 30


def log(what: str, **fields: Any) -> None:
    line = {"event": "package_retention", "what": what, "ts": datetime.now(UTC).isoformat(timespec="seconds"), **fields}
    print(json.dumps(line, sort_keys=True), flush=True)


class InputError(Exception):
    """An input could not be read completely or is not understood: nothing is deleted."""


# ------------------------------------------------------------------ what the plan is made from
@dataclass(frozen=True)
class Version:
    successful: bool | None
    in_use: bool | None


@dataclass(frozen=True)
class PackageRow:
    version: int
    platform: str
    storage_key: str
    status: str


@dataclass
class SkillRecord:
    taken_down: bool = False
    versions: dict[int, Version] = field(default_factory=dict)
    packages: list[PackageRow] = field(default_factory=list)


@dataclass(frozen=True)
class Takedown:
    event_id: str
    skill_id: str
    key: str


@dataclass
class Plan:
    deletes: dict[str, str] = field(default_factory=dict)  # key -> "retention" or "takedown"
    held: list[dict[str, Any]] = field(default_factory=list)  # needs a human: the run exits 3
    notes: list[dict[str, Any]] = field(default_factory=list)  # kept on purpose, for the record

    def hold(self, skill_id: str, reason: str, **fields: Any) -> None:
        self.held.append({"skill_id": skill_id, "reason": reason, **fields})

    def note(self, skill_id: str, reason: str, **fields: Any) -> None:
        self.notes.append({"skill_id": skill_id, "reason": reason, **fields})


def parse_takedown(key: str, body: bytes) -> Takedown:
    """One ledger file, checked strictly. Anything not understood is an InputError (the run deletes nothing)."""
    m = LEDGER_KEY.fullmatch(key)
    if not m:
        raise InputError(f"ledger: unexpected key {key!r} (expected ledger/<yyyy>/<mm>/<event_id>.json)")
    year, month, key_event = m.groups()
    try:
        event = json.loads(body)
    except ValueError as exc:
        raise InputError(f"ledger: {key} is not JSON") from exc
    if not isinstance(event, dict):
        raise InputError(f"ledger: {key} is not a JSON object")
    version = event.get("schema_version")
    if type(version) is not int or version != 1:
        raise InputError(f"ledger: {key} has schema_version {version!r}; this job reads 1 only")
    if event.get("action") != "takedown":
        raise InputError(f"ledger: {key} has action {event.get('action')!r}; this job knows takedown only")
    event_id, skill_id = event.get("event_id"), event.get("skill_id")
    if event_id != key_event:
        raise InputError(f"ledger: {key} holds event_id {event_id!r}, not the one in its name")
    if not isinstance(skill_id, str) or not UUID_ONLY.fullmatch(skill_id):
        raise InputError(f"ledger: {key} has no valid skill_id (a lower-case UUID)")
    created = event.get("created_at")
    try:
        when = datetime.fromisoformat(created) if isinstance(created, str) else None
    except ValueError:
        when = None
    if when is None or when.utcoffset() != timedelta(0):
        raise InputError(f"ledger: {key} has no UTC created_at")
    if (f"{when.year:04d}", f"{when.month:02d}") != (year, month):
        raise InputError(f"ledger: {key} is filed under {year}/{month} but created_at is {created}")
    return Takedown(event_id=event_id, skill_id=skill_id, key=key)


# ------------------------------------------------------------------ the plan (pure: no I/O)
def plan(objects: Iterable[str], takedowns: dict[str, Takedown], db: dict[str, SkillRecord]) -> Plan:
    """Which keys of skillforge-packages to delete, and which skills to hold. Never raises on data."""
    final: dict[str, dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))
    other: dict[str, list[str]] = defaultdict(list)  # keys under a skill's prefix that are not final keys
    result = Plan()
    for key in objects:
        m = FINAL_KEY.fullmatch(key)
        if m and int(m[2]) <= MAX_VERSION:
            final[m[1]][int(m[2])].append(key)
        elif (u := UNDER_SKILL.fullmatch(key)) is not None:
            other[u[1]].append(key)
        # Anything else (no skill-id prefix) is not a package key: never touched.

    for skill in sorted(set(final) | set(other) | set(takedowns)):
        record = db.get(skill)
        if skill in takedowns:
            for keys in final[skill].values():
                for key in keys:
                    result.deletes[key] = "takedown"
            if record is None or not record.taken_down:
                # Backend writes the event first; a failed commit or a restored database leaves the DB without it.
                result.hold(
                    skill,
                    "takedown_not_in_database",
                    event=takedowns[skill].key,
                    action="Backend replays the ledger (moderation_ledger.replay_takedown_ledger)",
                )
            if other[skill]:
                # e.g. chatgpt or generic: outside DE's platform list, so not a final key this job may delete.
                result.hold(skill, "takedown_left_other_keys", keys=sorted(other[skill]))
            continue

        if record is None:
            if final[skill]:
                result.note(skill, "no_database_record", versions=sorted(final[skill]), kept=True)
            continue
        if record.taken_down:
            # Never produced by Backend's code (the ledger is written first): not acted on as a takedown.
            result.hold(skill, "takedown_without_ledger_event", action="check the ledger and Backend's database")

        incomplete = sorted(v for v, meta in record.versions.items() if meta.successful is None or meta.in_use is None)
        if incomplete:
            result.hold(skill, "retention_metadata_incomplete", versions=incomplete)
            continue
        bad = sorted(
            {
                p.version
                for p in record.packages
                if p.storage_key != f"{skill}/{p.version}/{p.platform}/package.zip" or p.status not in STATUSES
            }
        )
        if bad:
            result.hold(skill, "package_row_not_understood", versions=bad)
            continue

        successful = sorted((v for v, meta in record.versions.items() if meta.successful), reverse=True)
        protected = set(successful[:KEEP])
        protected |= {v for v, meta in record.versions.items() if meta.in_use}
        # As Backend's rule: a version with a package on another platform, or one Backend has already started to
        # delete (deletion_status not active), is kept whole.
        protected |= {p.version for p in record.packages if p.platform not in PLATFORMS or p.status != "active"}
        protected |= {int(m[2]) for key in other[skill] if (m := UNDER_VERSION.fullmatch(key)) is not None}
        for version in successful:
            if version not in protected:
                for key in final[skill].get(version, []):
                    result.deletes[key] = "retention"
        unknown = sorted(set(final[skill]) - set(record.versions))
        if unknown:
            result.note(skill, "versions_without_database_row", versions=unknown, kept=True)
    return result


def recheck(first: Plan, second: Plan) -> tuple[dict[str, str], list[str]]:
    """Delete only what both plans agree on (the database read again just before deleting)."""
    keep = {key: why for key, why in first.deletes.items() if second.deletes.get(key) == why}
    return keep, sorted(set(first.deletes) - set(keep))


# ------------------------------------------------------------------ reading the inputs
def s3_client() -> Any:
    import boto3
    from botocore.config import Config

    for name in ("S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
        if not os.environ.get(name):
            raise InputError(f"{name} is not set")
    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT"],
        aws_access_key_id=os.environ["S3_ACCESS_KEY"],
        aws_secret_access_key=os.environ["S3_SECRET_KEY"],
        region_name=os.environ.get("S3_REGION") or "us-east-1",
        config=Config(
            s3={"addressing_style": "path"},
            connect_timeout=10,
            read_timeout=60,
            retries={"max_attempts": 5, "mode": "standard"},
        ),
    )


def list_keys(s3: Any, bucket: str, prefix: str = "") -> list[str]:
    keys: list[str] = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        keys.extend(item["Key"] for item in page.get("Contents", []))
    return keys


def read_takedowns(s3: Any) -> dict[str, Takedown]:
    takedowns: dict[str, Takedown] = {}
    for key in sorted(list_keys(s3, LEDGER_BUCKET)):
        body = s3.get_object(Bucket=LEDGER_BUCKET, Key=key)["Body"].read(LEDGER_MAX_BYTES + 1)
        if len(body) > LEDGER_MAX_BYTES:
            raise InputError(f"ledger: {key} is larger than {LEDGER_MAX_BYTES} bytes")
        event = parse_takedown(key, body)
        takedowns.setdefault(event.skill_id, event)  # the first event (sorted keys: oldest month first) is reported
    return takedowns


SQL_SKILLS = "SELECT id::text, taken_down_at IS NOT NULL FROM skills"
SQL_VERSIONS = "SELECT skill_id::text, version_number, retention_successful, retention_in_use FROM skill_versions"
SQL_PACKAGES = """
    SELECT v.skill_id::text, v.version_number, p.target_platform, p.storage_key, p.deletion_status
    FROM packages p JOIN skill_versions v ON v.id = p.skill_version_id
"""


def read_database() -> dict[str, SkillRecord]:
    """One read-only, repeatable-read transaction: a consistent snapshot of the three tables."""
    import psycopg

    url = os.environ.get("DATABASE_URL")
    if not url:
        raise InputError("DATABASE_URL is not set")
    db: dict[str, SkillRecord] = defaultdict(SkillRecord)
    with psycopg.connect(url, connect_timeout=10, options="-c statement_timeout=120000") as conn:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        with conn.transaction(), conn.cursor() as cur:
            for skill, taken_down in cur.execute(SQL_SKILLS):
                db[skill].taken_down = bool(taken_down)
            for skill, version, successful, in_use in cur.execute(SQL_VERSIONS):
                db[skill].versions[int(version)] = Version(successful, in_use)
            for skill, version, platform, key, status in cur.execute(SQL_PACKAGES):
                db[skill].packages.append(PackageRow(int(version), platform, key, status))
    return dict(db)


def delete_keys(s3: Any, keys: list[str]) -> list[str]:
    """Deletes from skillforge-packages, one key at a time, then lists to confirm. Returns the keys still there."""
    failed: list[str] = []
    for key in keys:
        try:
            s3.delete_object(Bucket=PACKAGES_BUCKET, Key=key)
            log("deleted", key=key)
        except Exception as exc:  # noqa: BLE001 - every failure is reported and the run exits 1
            log("delete_failed", key=key, error=type(exc).__name__, detail=str(exc)[:300])
            failed.append(key)
    remaining = set()
    for skill in sorted({key.split("/", 1)[0] for key in keys}):
        remaining |= set(list_keys(s3, PACKAGES_BUCKET, f"{skill}/"))
    return sorted(set(failed) | (set(keys) & remaining))


# ------------------------------------------------------------------ run
def run(apply: bool, max_deletes: int) -> int:
    mode = "apply" if apply else "dry-run"
    summary: dict[str, Any] = {"mode": mode, "deleted": 0}
    try:
        s3 = s3_client()
        objects = list_keys(s3, PACKAGES_BUCKET)
        takedowns = read_takedowns(s3)
        first = plan(objects, takedowns, read_database())
    except Exception as exc:  # noqa: BLE001 - any failure to read means no deletion at all
        log("input_error", error=type(exc).__name__, detail=str(exc)[:500])
        log("summary", **summary, exit_code=EXIT_ERROR, nothing_deleted=True)
        return EXIT_ERROR

    summary |= {
        "objects": len(objects),
        "takedown_events": len(takedowns),
        "held": len(first.held),
        "notes": len(first.notes),
    }
    for item in first.held:
        log("held", **item)
    for item in first.notes:
        log("note", **item)
    deletes = dict(first.deletes)
    if apply and deletes:
        try:
            deletes, dropped = recheck(first, plan(objects, takedowns, read_database()))
        except Exception as exc:  # noqa: BLE001
            log("input_error", error=type(exc).__name__, detail=f"re-reading the database: {str(exc)[:400]}")
            log("summary", **summary, exit_code=EXIT_ERROR, nothing_deleted=True)
            return EXIT_ERROR
        for key in dropped:
            log("dropped_on_recheck", key=key)
        summary["dropped_on_recheck"] = len(dropped)
    by_reason = {why: sum(1 for r in deletes.values() if r == why) for why in ("retention", "takedown")}
    summary["planned"] = by_reason
    if len(deletes) > max_deletes:
        log(
            "refused",
            planned=len(deletes),
            max_deletes=max_deletes,
            detail="more deletions than --max-deletes: check the plan (dry run), then raise the limit for one run",
        )
        log("summary", **summary, exit_code=EXIT_ERROR, nothing_deleted=True)
        return EXIT_ERROR
    for key in sorted(deletes):
        log("delete" if apply else "would_delete", key=key, reason=deletes[key])
    code = EXIT_HELD if first.held else EXIT_OK
    if apply and deletes:
        try:
            left = delete_keys(s3, sorted(deletes))
        except Exception as exc:  # noqa: BLE001 - the confirming list failed: some deletes may have happened
            log("verify_error", error=type(exc).__name__, detail=str(exc)[:500])
            left = sorted(deletes)
        summary["deleted"] = len(deletes) - len(left)
        if left:
            summary["not_deleted"] = left
            code = EXIT_ERROR
    log("summary", **summary, exit_code=code)
    return code


# ------------------------------------------------------------------ schedule
def schedule_settings() -> tuple[tuple[int, int], bool, int]:
    at = os.environ.get("PACKAGE_RETENTION_AT", "05:00").strip()
    hh, sep, mm = at.partition(":")
    if not (sep and hh.isdigit() and mm.isdigit() and 0 <= int(hh) < 24 and 0 <= int(mm) < 60):
        raise SystemExit(f"schedule: PACKAGE_RETENTION_AT must be HH:MM (UTC), got {at!r}")
    flag = os.environ.get("PACKAGE_RETENTION_APPLY", "false")
    if flag not in ("true", "false", ""):
        raise SystemExit(
            f"schedule: PACKAGE_RETENTION_APPLY must be exactly true or false, got {flag!r}; nothing was run"
        )
    timeout = os.environ.get("PACKAGE_RETENTION_TIMEOUT", "3600")
    if not timeout.isdigit() or int(timeout) <= 0:
        raise SystemExit(f"schedule: PACKAGE_RETENTION_TIMEOUT must be a positive number of seconds, got {timeout!r}")
    return (int(hh), int(mm)), flag == "true", int(timeout)


def read_state() -> dict[str, Any]:
    try:
        return json.loads(STATE.read_text()) if STATE.exists() else {}
    except (OSError, ValueError):
        return {}


def write_state(**fields: Any) -> None:
    state = read_state()
    state.update(fields, heartbeat=time.time())
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(STATE)


class Stop(Exception):
    pass


def on_signal(signum: int, _frame: Any) -> None:
    raise Stop(signal.Signals(signum).name)


def scheduled_run(apply: bool, timeout: int) -> int:
    # Through the entrypoint every time: it reads the secret files again, so a rotated key is used by the next run.
    argv = [ENTRYPOINT, sys.executable, str(Path(__file__).resolve()), "run"] + (["--apply"] if apply else [])
    mode = "apply" if apply else "dry-run"
    log("schedule_run", mode=mode)
    started = time.monotonic()
    child = subprocess.Popen(argv)
    try:
        code = child.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        log("schedule_timeout", mode=mode, seconds=timeout)
        child.terminate()
        try:
            child.wait(timeout=KILL_GRACE)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        code = 124
    except Stop:
        child.terminate()
        try:
            child.wait(timeout=KILL_GRACE)
        except subprocess.TimeoutExpired:
            child.kill()
        raise
    log("schedule_done", mode=mode, exit_code=code, seconds=round(time.monotonic() - started, 3))
    write_state(last={"exit_code": code, "mode": mode, "run": datetime.now(UTC).isoformat(timespec="seconds")})
    return code


def next_run(now: datetime, at: tuple[int, int]) -> datetime:
    due = now.replace(hour=at[0], minute=at[1], second=0, microsecond=0)
    return due if due > now else due + timedelta(days=1)


def schedule(once: bool) -> int:
    at, apply, timeout = schedule_settings()
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    try:
        if once:
            return scheduled_run(apply, timeout)
        write_state()
        due = next_run(datetime.now(UTC), at)
        while True:
            log("schedule_waiting", next_run=due.isoformat(timespec="seconds"), mode="apply" if apply else "dry-run")
            while (left := (due - datetime.now(UTC)).total_seconds()) > 0:
                time.sleep(min(HEARTBEAT_SECONDS, left))
                write_state()
            scheduled_run(apply, timeout)
            due = next_run(max(datetime.now(UTC), due), at)
    except Stop as stop:
        log("schedule_stopped", signal=str(stop))
        return 0


def healthcheck() -> int:
    """Unhealthy when the heartbeat is older than 120 s, or the last run did not exit 0 (until the next one does)."""
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return 1
    if time.time() - float(state.get("heartbeat", 0)) > STALE_SECONDS:
        return 1
    return 0 if state.get("last", {}).get("exit_code", 0) == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run_p = sub.add_parser("run", help="plan, and with --apply delete")
    run_p.add_argument("--apply", action="store_true", help="really delete (default: dry run)")
    run_p.add_argument(
        "--max-deletes",
        type=int,
        default=None,
        help="refuse to delete anything if the plan has more (default PACKAGE_RETENTION_MAX_DELETES or 1000)",
    )
    sched = sub.add_parser("schedule", help="run once a day at PACKAGE_RETENTION_AT (UTC)")
    sched.add_argument("--once", action="store_true", help="run now, once, with PACKAGE_RETENTION_APPLY, and exit")
    sub.add_parser("healthcheck")
    args = parser.parse_args(argv)
    if args.command == "healthcheck":
        return healthcheck()
    if args.command == "schedule":
        return schedule(args.once)
    limit = args.max_deletes
    if limit is None:
        raw = os.environ.get("PACKAGE_RETENTION_MAX_DELETES", "1000")
        if not raw.isdigit():
            parser.error(f"PACKAGE_RETENTION_MAX_DELETES must be a whole number, got {raw!r}")
        limit = int(raw)
    if limit < 0:
        parser.error("--max-deletes must be 0 or more")
    return run(args.apply, limit)


if __name__ == "__main__":
    sys.exit(main())
