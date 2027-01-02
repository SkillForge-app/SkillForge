"""P2-6: remove the files a project or account delete queued.

Each storage_deletions row is one file:
  s3_package    a compilation package object key,
                <project_id>/<compilation_id>/<sha256>/package.zip (package_service.py).
                Registry keys (<skill_id>/<version>/<platform>/package.zip) never
                match, so a queued row can never remove a registry package.
  artifact_dir  a folder under ARTIFACTS_DIR: <compilation_id>,
                workspaces/<compilation_id> or benchmark_runs/<evaluation_run_id>.

A removed file's row goes. A failure keeps the row with attempts + 1, the
error's class name (never its message: it can carry URLs) and a later
next_attempt_at.

The API calls purge_storage right after a delete commits, for the rows it just
queued. What is left is retried by the one-shot command

    python -m backend.app.services.storage_purge

which exits 0 when every due row was removed and 1 when any failed (object
storage not configured counts as a failure of that row). devops/aws runs it
from a systemd timer.
"""

import logging
import re
import shutil
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.db.models import StorageDeletion
from backend.app.services.package_storage import PackageStorage

logger = logging.getLogger(__name__)

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
PACKAGE_KEY = re.compile(rf"^{_UUID}/{_UUID}/[0-9a-f]{{64}}/package\.zip$")
ARTIFACT_DIR = re.compile(rf"^(?:workspaces/|benchmark_runs/)?{_UUID}$")

BATCH_SIZE = 100
MAX_BACKOFF = timedelta(days=1)


class UnsafeTarget(ValueError):
    """A queued target that does not match the allowed shapes."""


@dataclass
class PurgeResult:
    removed: int = 0
    failed: int = 0


def backoff(attempts: int) -> timedelta:
    return min(timedelta(minutes=2 ** min(attempts, 11)), MAX_BACKOFF)


def remove_artifact_dir(target: str, root: Path | None = None) -> None:
    if not ARTIFACT_DIR.fullmatch(target):
        raise UnsafeTarget("artifact_dir target")

    artifacts_root = (root or Path(settings.ARTIFACTS_DIR)).resolve()
    path = artifacts_root / target

    # The same checks as output_cleanup.py: no symlink anywhere on the way,
    # and the folder stays inside ARTIFACTS_DIR.
    if path.is_symlink() or (path.exists() and path.resolve() != path):
        raise UnsafeTarget("artifact_dir path")

    if not path.resolve().is_relative_to(artifacts_root):
        raise UnsafeTarget("artifact_dir path")

    if path.exists():
        shutil.rmtree(path)


def remove_package(target: str, storage: PackageStorage) -> None:
    if not PACKAGE_KEY.fullmatch(target):
        raise UnsafeTarget("s3_package target")

    storage.delete(target)


def purge_storage(
    db: Session,
    ids: Iterable[UUID] | None = None,
    *,
    storage_factory: Callable[[], PackageStorage] | None = None,
    now: datetime | None = None,
    limit: int = BATCH_SIZE,
) -> PurgeResult:
    """Remove due rows (or only `ids`), one commit per row.

    After the first object storage failure the other s3_package rows of this
    pass are left for later: an unreachable endpoint would otherwise cost a
    connect timeout per row.
    """
    moment = now or datetime.now(timezone.utc)
    query = select(StorageDeletion.id).order_by(StorageDeletion.created_at)

    if ids is not None:
        wanted = list(ids)
        if not wanted:
            return PurgeResult()
        query = query.where(StorageDeletion.id.in_(wanted))
    else:
        query = query.where(StorageDeletion.next_attempt_at <= moment)

    row_ids = list(db.execute(query.limit(limit)).scalars().all())
    result = PurgeResult()
    storage: PackageStorage | None = None
    storage_down = False

    for row_id in row_ids:
        row = db.scalar(
            select(StorageDeletion)
            .where(StorageDeletion.id == row_id)
            .with_for_update(skip_locked=True)
        )

        if row is None:  # taken by another purge, or already removed
            db.rollback()
            continue

        if row.kind == "s3_package" and storage_down:
            db.rollback()
            continue

        try:
            if row.kind == "s3_package":
                if storage is None:
                    factory = storage_factory or PackageStorage.from_env
                    storage = factory()
                remove_package(row.target, storage)
            else:
                remove_artifact_dir(row.target)
        except Exception as exc:  # noqa: BLE001 - every failure is recorded and retried
            if row.kind == "s3_package" and not isinstance(exc, UnsafeTarget):
                storage_down = True

            row.attempts += 1
            row.last_error = type(exc).__name__[:200]
            row.next_attempt_at = moment + backoff(row.attempts)
            db.commit()
            result.failed += 1
            logger.warning(
                "Storage deletion failed: id=%s kind=%s attempts=%s error=%s",
                row.id,
                row.kind,
                row.attempts,
                row.last_error,
            )
            continue

        db.delete(row)
        db.commit()
        result.removed += 1

    return result


def main() -> int:
    from backend.app.db.session import SessionLocal

    total = PurgeResult()

    with SessionLocal() as db:
        while True:
            batch = purge_storage(db)
            total.removed += batch.removed
            total.failed += batch.failed

            # Failed rows move to a later next_attempt_at, so a batch that
            # removed nothing ends the run instead of looping.
            if batch.removed == 0:
                break

    logger.info(
        "Storage purge completed: removed=%s failed=%s",
        total.removed,
        total.failed,
    )

    return 1 if total.failed else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(main())
