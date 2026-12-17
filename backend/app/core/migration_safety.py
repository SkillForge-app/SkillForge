import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, text


MIGRATION_LOCK_ID = 742019020

logger = logging.getLogger(__name__)


class MigrationSafetyError(RuntimeError):
    """Migration cannot proceed safely."""


def read_timeout(
    name: str,
    default: int,
    maximum: int,
) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        raise MigrationSafetyError(
            f"Invalid {name}"
        ) from None

    if not 1 <= value <= maximum:
        raise MigrationSafetyError(
            f"Invalid {name}"
        )

    return value


def _set_timeout(
    connection: Connection,
    name: str,
    value: str,
) -> None:
    connection.execute(
        text("SELECT set_config(:name, :value, false)"),
        {"name": name, "value": value},
    )


@contextmanager
def migration_guard(
    connection: Connection,
) -> Iterator[None]:
    if connection.in_transaction():
        raise MigrationSafetyError(
            "Migration requires a clean connection"
        )

    lock_timeout = read_timeout(
        "MIGRATION_LOCK_TIMEOUT_MS",
        5000,
        60000,
    )

    statement_timeout = read_timeout(
        "MIGRATION_STATEMENT_TIMEOUT_MS",
        300000,
        3600000,
    )

    acquired = False
    failed = False
    original_settings: dict[str, str] = {}

    try:
        acquired = bool(
            connection.execute(
                text("SELECT pg_try_advisory_lock(:key)"),
                {"key": MIGRATION_LOCK_ID},
            ).scalar_one()
        )

        connection.commit()

        if not acquired:
            raise MigrationSafetyError(
                "Another migration is already running"
            )

        for name in ("lock_timeout", "statement_timeout"):
            original_settings[name] = str(
                connection.execute(
                    text("SELECT current_setting(:name)"),
                    {"name": name},
                ).scalar_one()
            )

        _set_timeout(
            connection,
            "lock_timeout",
            f"{lock_timeout}ms",
        )

        _set_timeout(
            connection,
            "statement_timeout",
            f"{statement_timeout}ms",
        )

        connection.commit()

        yield

    except BaseException:
        failed = True
        raise

    finally:
        try:
            if connection.in_transaction():
                connection.rollback()

            if acquired:
                for name, value in original_settings.items():
                    _set_timeout(connection, name, value)

                released = connection.execute(
                    text("SELECT pg_advisory_unlock(:key)"),
                    {"key": MIGRATION_LOCK_ID},
                ).scalar_one()

                if not released:
                    raise MigrationSafetyError(
                        "Migration lock release failed"
                    )

                connection.commit()

        except Exception:
            logger.error("Migration connection cleanup failed")

            try:
                connection.invalidate()
            except Exception:
                logger.error(
                    "Migration connection invalidation failed"
                )

            if not failed:
                raise MigrationSafetyError(
                    "Migration connection cleanup failed"
                ) from None
