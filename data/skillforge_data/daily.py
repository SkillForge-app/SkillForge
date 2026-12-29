"""DE-14: run the scheduled jobs of Data Engineering from the command line. Nothing here schedules anything.

    python -m skillforge_data.daily [--storage] [--retention] [--checks] [--apply]

| Option | Function | Changes data |
|---|---|---|
| `--storage` | `storage.jobs.run_daily_storage_job` (raw expiry, repair, orphan sweep) | with `--apply` |
| `--retention` | `storage.daily.run_daily_jobs` (the same raw expiry, repair and sweep, **plus** the retention rules) | with `--apply` |
| `--checks` | `monitoring.run_checks` with `LogNotifier` | never |

With none of the three, all three run, in this order. The connection comes from `DATABASE_URL`, the object store from `S3_ENDPOINT`,
`S3_ACCESS_KEY`, `S3_SECRET_KEY` and `S3_REGION` (only for `--storage` and `--retention`).

**Without `--apply` it is a dry run.** The jobs have no dry-run mode of their own, so the real functions run inside one database
transaction that is always rolled back, over an object store that only remembers what it was asked to delete. The counts are those of an
apply at the same moment; the database rows are locked until the dry run ends.

Exit code: 0 when every step ran without an error, 1 otherwise. An alert raised by a check is a finding, not an error; a check that
crashes or an alert that could not be sent is an error. One log line per step: a JSON object with the event `daily.step`.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import psycopg

from .monitoring import LogNotifier, Severity, run_checks
from .storage.base import ObjectNotFound, ObjectStorage, StoredObject
from .storage.daily import run_daily_jobs
from .storage.jobs import run_daily_storage_job
from .storage.s3 import S3Storage

logger = logging.getLogger("skillforge.data.daily")

STEPS = ("storage", "retention", "checks")
CONNECT_TIMEOUT = 10
DRY_RUN_NOTICE = ("DRY RUN: nothing is deleted. The database changes below are rolled back at the end and the object store is only "
                  "read, so lines of the jobs such as 'cleared the key' did not happen.")
Outcome = tuple[dict[str, Any], list[str]]          # (the counts of the step, its errors)


class _DryRunStorage:
    """Reads the real store, never changes it. A "deleted" object is hidden afterwards, as it would be after a real delete."""

    def __init__(self, real: ObjectStorage) -> None:
        self._real = real
        self._gone: set[tuple[str, str]] = set()

    def put(self, bucket: str, key: str, data: bytes, *, content_type: str | None = None,
            metadata: Mapping[str, str] | None = None) -> bool:
        raise RuntimeError("a dry run writes nothing")

    def get(self, bucket: str, key: str) -> bytes:
        if (bucket, key) in self._gone:
            raise ObjectNotFound(f"{bucket}/{key}")
        return self._real.get(bucket, key)

    def exists(self, bucket: str, key: str) -> bool:
        return (bucket, key) not in self._gone and self._real.exists(bucket, key)

    def head(self, bucket: str, key: str) -> StoredObject | None:
        return None if (bucket, key) in self._gone else self._real.head(bucket, key)

    def delete(self, bucket: str, key: str) -> None:
        self._gone.add((bucket, key))

    def list(self, bucket: str, prefix: str = "") -> Iterator[StoredObject]:
        return (o for o in self._real.list(bucket, prefix) if (bucket, o.key) not in self._gone)


def _connect(url: str) -> psycopg.Connection:
    try:
        return psycopg.connect(url, autocommit=True, connect_timeout=CONNECT_TIMEOUT)
    except psycopg.Error as exc:      # the text of the error can quote the connection string, so only its type is kept
        raise RuntimeError(f"cannot connect to the database ({type(exc).__name__})") from None


def _storage_job(conn: psycopg.Connection, storage: ObjectStorage, now: datetime) -> Outcome:
    report = run_daily_storage_job(conn, storage, now=now)
    return ({"raw_expired": report.raw_expired, "rows_cleared": report.rows_cleared,
             "orphans_deleted": report.orphans_deleted}, report.errors)


def _retention_job(conn: psycopg.Connection, storage: ObjectStorage, now: datetime) -> Outcome:
    report = run_daily_jobs(conn, storage, now=now)
    raw, retention = report.storage, report.retention
    return ({"raw_expired": raw.raw_expired, "rows_cleared": raw.rows_cleared, "orphans_deleted": raw.orphans_deleted,
             "documents_deleted": retention.documents_deleted, "crawl_runs_deleted": retention.crawl_runs_deleted,
             "objects_deleted": retention.objects_deleted}, report.errors)


def _checks(url: str, now: datetime) -> Outcome:
    with _connect(url) as conn:
        report = run_checks(conn, LogNotifier(), now=now)
    crashed = [a for a in report.alerts if a.check == "monitoring_error"]
    counts = {"checks_run": report.checks_run, "alerts": len(report.alerts),
              "critical": sum(a.severity is Severity.CRITICAL for a in report.alerts),
              "crashed_checks": len(crashed), "notify_errors": len(report.notify_errors)}
    return counts, [a.message for a in crashed] + report.notify_errors


JOBS = {"storage": _storage_job, "retention": _retention_job}


def _step(name: str, work: Callable[[], Outcome], **fields: Any) -> bool:
    """Run one step and write its one log line. Never raises: the next step must still run."""
    started, clock = datetime.now(UTC), time.monotonic()
    try:
        counts, errors = work()
        result: dict[str, Any] = {**counts, "ok": not errors, "errors": [e[:200] for e in errors[:5]], "error_count": len(errors)}
    except Exception as exc:  # noqa: BLE001 - reported in the step's line and in the exit code
        result = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
    line = {"event": "daily.step", "step": name, **fields, "started_at": started.isoformat(),
            "seconds": round(time.monotonic() - clock, 3), **result}
    logger.log(logging.INFO if result["ok"] else logging.ERROR, json.dumps(line, sort_keys=True, default=str))
    return result["ok"]


def _apply(url: str, steps: Sequence[str], now: datetime) -> bool:
    """Each step has its own connection in autocommit mode, so the jobs commit as they were written to."""
    def work(name: str) -> Outcome:
        storage = S3Storage.from_env()
        with _connect(url) as conn:
            return JOBS[name](conn, storage, now)

    results = [_step(name, lambda name=name: work(name), mode="apply") for name in steps]
    return all(results)


def _dry_run(url: str, steps: Sequence[str], now: datetime) -> bool:
    """One connection, one transaction that is rolled back, one view of the store: a later step sees what an earlier one "deleted"."""
    try:
        conn, no_connection = _connect(url), None
    except RuntimeError as exc:
        conn, no_connection = None, exc
    storage: list[_DryRunStorage] = []

    def work(name: str) -> Outcome:
        if conn is None:
            raise no_connection
        if not storage:
            storage.append(_DryRunStorage(S3Storage.from_env()))
        with conn.transaction():                          # a savepoint: a failed step does not spoil the next one
            return JOBS[name](conn, storage[0], now)

    def run_all() -> bool:
        results = [_step(name, lambda name=name: work(name), mode="dry-run") for name in steps]
        return all(results)

    if conn is None:
        return run_all()
    with conn, conn.transaction(force_rollback=True):
        return run_all()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m skillforge_data.daily", description="Run the Data Engineering jobs once. Without --apply nothing is deleted.")
    parser.add_argument("--storage", action="store_true", help="raw expiry, repair and orphan sweep (run_daily_storage_job)")
    parser.add_argument("--retention", action="store_true",
                        help="run_daily_jobs: the work of --storage and also the retention rules (old documents and crawl runs)")
    parser.add_argument("--checks", action="store_true", help="the data-quality checks (run_checks); they only read")
    parser.add_argument("--apply", action="store_true", help="really delete; without it the run is a dry run")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    url = os.environ.get("DATABASE_URL", "").replace("postgresql+psycopg://", "postgresql://")
    if not url:
        logger.error("DATABASE_URL is not set; nothing was run")
        return 1
    selected = [name for name in STEPS if getattr(args, name)] or list(STEPS)
    now = datetime.now(UTC)
    ok = True
    deleting = [name for name in selected if name in JOBS]
    if deleting:
        if not args.apply:
            logger.info(DRY_RUN_NOTICE)         # before the first line of a job
        ok = (_apply if args.apply else _dry_run)(url, deleting, now)
    if "checks" in selected:
        ok = _step("checks", lambda: _checks(url, now)) and ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
