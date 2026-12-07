from unittest.mock import MagicMock

import pytest

from backend.app.core.migration_safety import (
    MigrationSafetyError,
    migration_guard,
    read_timeout,
)


def make_connection(acquired=True):
    connection = MagicMock()
    connection.in_transaction.return_value = False

    def execute(statement, params=None):
        result = MagicMock()
        query = str(statement)

        if "pg_try_advisory_lock" in query:
            result.scalar_one.return_value = acquired
        elif "current_setting" in query:
            result.scalar_one.return_value = "0"
        elif "pg_advisory_unlock" in query:
            result.scalar_one.return_value = True

        return result

    connection.execute.side_effect = execute

    return connection


def test_default_timeout(monkeypatch):
    monkeypatch.delenv(
        "MIGRATION_LOCK_TIMEOUT_MS",
        raising=False,
    )

    assert read_timeout(
        "MIGRATION_LOCK_TIMEOUT_MS", 5000, 60000
    ) == 5000


@pytest.mark.parametrize(
    "value",
    ["invalid", "0", "-1", "60001"],
)
def test_invalid_timeout(monkeypatch, value):
    monkeypatch.setenv(
        "MIGRATION_LOCK_TIMEOUT_MS", value
    )

    with pytest.raises(MigrationSafetyError):
        read_timeout(
            "MIGRATION_LOCK_TIMEOUT_MS", 5000, 60000
        )


def test_valid_custom_timeout(monkeypatch):
    monkeypatch.setenv(
        "MIGRATION_LOCK_TIMEOUT_MS", "10000"
    )

    assert read_timeout(
        "MIGRATION_LOCK_TIMEOUT_MS", 5000, 60000
    ) == 10000


def test_concurrent_migration_rejected():
    connection = make_connection(acquired=False)

    with pytest.raises(
        MigrationSafetyError,
        match="Another migration",
    ):
        with migration_guard(connection):
            pytest.fail("Migration should not execute")


def test_existing_transaction_rejected():
    connection = make_connection()
    connection.in_transaction.return_value = True

    with pytest.raises(
        MigrationSafetyError,
        match="clean connection",
    ):
        with migration_guard(connection):
            pytest.fail("Migration should not execute")

    connection.execute.assert_not_called()
    connection.commit.assert_not_called()


def test_lock_released_after_success():
    connection = make_connection()

    with migration_guard(connection):
        pass

    queries = [
        str(call.args[0])
        for call in connection.execute.call_args_list
    ]

    assert any(
        "pg_advisory_unlock" in query
        for query in queries
    )


def test_lock_released_after_failure():
    connection = make_connection()

    with pytest.raises(RuntimeError, match="test failure"):
        with migration_guard(connection):
            raise RuntimeError("test failure")

    queries = [
        str(call.args[0])
        for call in connection.execute.call_args_list
    ]

    assert any(
        "pg_advisory_unlock" in query
        for query in queries
    )


def test_original_timeouts_restored():
    connection = make_connection()

    with migration_guard(connection):
        pass

    restored = [
        call.args[1]
        for call in connection.execute.call_args_list
        if "set_config" in str(call.args[0])
    ]

    assert restored[-2:] == [
        {"name": "lock_timeout", "value": "0"},
        {"name": "statement_timeout", "value": "0"},
    ]


def test_cleanup_failure_invalidates_connection():
    connection = make_connection()
    original_execute = connection.execute.side_effect

    def execute(statement, params=None):
        if "pg_advisory_unlock" in str(statement):
            raise RuntimeError("cleanup failure")

        return original_execute(statement, params)

    connection.execute.side_effect = execute

    with pytest.raises(
        MigrationSafetyError,
        match="cleanup failed",
    ):
        with migration_guard(connection):
            pass

    connection.invalidate.assert_called_once()


def test_cleanup_preserves_original_error():
    connection = make_connection()
    original_execute = connection.execute.side_effect

    def execute(statement, params=None):
        if "pg_advisory_unlock" in str(statement):
            raise RuntimeError("cleanup failure")

        return original_execute(statement, params)

    connection.execute.side_effect = execute

    with pytest.raises(ValueError, match="original error"):
        with migration_guard(connection):
            raise ValueError("original error")

    connection.invalidate.assert_called_once()
