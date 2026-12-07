"""Safety checks for dedicated backend test databases."""

import os
import re

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


LEGACY_TEST_DATABASES = frozenset({
    "skillforge_test",
    "skillforge_be05_test",
    "skillforge_be10_test",
})


def is_safe_test_database_name(name: str | None) -> bool:
    if not name:
        return False

    environment = os.getenv(
        "APP_ENV", "development"
    ).strip().lower()

    if environment not in {"development", "test"}:
        return False

    if name in LEGACY_TEST_DATABASES:
        return True

    return (
        environment == "test"
        and name == os.getenv("BE20_REGRESSION_DATABASE")
        and re.fullmatch(
            r"skillforge_be20_regression_[a-f0-9]{12}",
            name,
        ) is not None
    )


def is_safe_test_database(database_url: str) -> bool:
    try:
        url = make_url(database_url)
    except (ArgumentError, ValueError, TypeError):
        return False

    if url.get_backend_name() != "postgresql":
        return False

    if url.host not in {"localhost", "127.0.0.1", "::1"}:
        return False

    if url.query:
        return False

    return is_safe_test_database_name(url.database)
