from unittest.mock import patch

from redis.exceptions import RedisError

from backend.app.services.worker_heartbeat import (
    HEARTBEAT_PREFIX,
    HEARTBEAT_TTL,
    WorkerHeartbeat,
)


@patch("backend.app.services.worker_heartbeat.Redis.from_url")
def test_heartbeat_sets_expiring_key(redis_factory):
    heartbeat = WorkerHeartbeat()

    assert heartbeat.beat() is True
    assert heartbeat.key.startswith(HEARTBEAT_PREFIX)

    connection = redis_factory.return_value

    connection.set.assert_called_once()

    assert connection.set.call_args.kwargs["ex"] == HEARTBEAT_TTL


@patch("backend.app.services.worker_heartbeat.Redis.from_url")
def test_heartbeat_is_rate_limited(redis_factory):
    heartbeat = WorkerHeartbeat()

    heartbeat.beat()
    heartbeat.beat()

    redis_factory.return_value.set.assert_called_once()


@patch("backend.app.services.worker_heartbeat.Redis.from_url")
def test_forced_heartbeat(redis_factory):
    heartbeat = WorkerHeartbeat()

    heartbeat.beat()
    heartbeat.beat(force=True)

    assert redis_factory.return_value.set.call_count == 2


@patch("backend.app.services.worker_heartbeat.Redis.from_url")
def test_redis_failure_does_not_crash_worker(redis_factory):
    redis_factory.return_value.set.side_effect = RedisError()

    heartbeat = WorkerHeartbeat()

    assert heartbeat.beat() is False


@patch("backend.app.services.worker_heartbeat.Redis.from_url")
def test_heartbeat_cleanup(redis_factory):
    heartbeat = WorkerHeartbeat()
    heartbeat.close()

    connection = redis_factory.return_value

    connection.delete.assert_called_once_with(heartbeat.key)
    connection.close.assert_called_once()
