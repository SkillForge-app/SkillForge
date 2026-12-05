import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine


def get_job_lock_key(job_id: UUID) -> int:
    """Generate a deterministic PostgreSQL advisory lock key."""

    digest = hashlib.sha256(job_id.bytes).digest()

    return int.from_bytes(
        digest[:8],
        byteorder="big",
        signed=True,
    )


@contextmanager
def acquire_job_lock(
    engine: Engine,
    job_id: UUID,
    *,
    wait: bool = False,
) -> Iterator[bool]:
    """Hold an exclusive job lock without a long-running transaction."""

    lock_key = get_job_lock_key(job_id)

    with engine.connect() as connection:
        connection = connection.execution_options(
            isolation_level="AUTOCOMMIT"
        )

        try:
            if wait:
                connection.execute(
                    text("SELECT pg_advisory_lock(:lock_key)"),
                    {"lock_key": lock_key},
                )
                acquired = True
            else:
                acquired = bool(
                    connection.execute(
                        text("SELECT pg_try_advisory_lock(:lock_key)"),
                        {"lock_key": lock_key},
                    ).scalar_one()
                )

        except Exception:
            connection.invalidate()
            raise

        try:
            yield acquired

        finally:
            if acquired:
                try:
                    released = bool(
                        connection.execute(
                            text(
                                "SELECT pg_advisory_unlock(:lock_key)"
                            ),
                            {"lock_key": lock_key},
                        ).scalar_one()
                    )

                    if not released:
                        raise RuntimeError(
                            "Could not release job advisory lock."
                        )

                except Exception:
                    connection.invalidate()
                    raise