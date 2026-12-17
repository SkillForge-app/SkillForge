from unittest.mock import MagicMock, patch

import pytest

from backend.app.core.readiness import (
    check_database,
    check_redis,
)


def test_database_available():
    engine = MagicMock()

    connection = (
        engine.connect.return_value
        .__enter__.return_value
    )

    connection.execute.return_value.scalar.return_value = 1

    with patch(
        "backend.app.core.readiness.create_engine",
        return_value=engine,
    ):
        assert check_database() is True

    engine.dispose.assert_called_once()


def test_database_unavailable():
    engine = MagicMock()
    engine.connect.side_effect = RuntimeError("Unavailable")

    with patch(
        "backend.app.core.readiness.create_engine",
        return_value=engine,
    ):
        assert check_database() is False

    engine.dispose.assert_called_once()


def test_database_cleanup_failure():
    engine = MagicMock()

    connection = (
        engine.connect.return_value
        .__enter__.return_value
    )

    connection.execute.return_value.scalar.return_value = 1

    engine.dispose.side_effect = RuntimeError("Cleanup failure")

    with patch(
        "backend.app.core.readiness.create_engine",
        return_value=engine,
    ):
        assert check_database() is False


@pytest.mark.parametrize("available", [True, False])
def test_redis_ping(available):
    client = MagicMock()
    client.ping.return_value = available

    with patch(
        "backend.app.core.readiness.Redis.from_url",
        return_value=client,
    ):
        assert check_redis() is available

    client.close.assert_called_once()


def test_redis_unavailable():
    client = MagicMock()
    client.ping.side_effect = RuntimeError("Unavailable")

    with patch(
        "backend.app.core.readiness.Redis.from_url",
        return_value=client,
    ):
        assert check_redis() is False

    client.close.assert_called_once()


def test_redis_cleanup_failure():
    client = MagicMock()
    client.ping.return_value = True
    client.close.side_effect = RuntimeError("Cleanup failure")

    with patch(
        "backend.app.core.readiness.Redis.from_url",
        return_value=client,
    ):
        assert check_redis() is False


def test_redis_initialization_failure():
    with patch(
        "backend.app.core.readiness.Redis.from_url",
        side_effect=RuntimeError("Initialization failed"),
    ):
        assert check_redis() is False
