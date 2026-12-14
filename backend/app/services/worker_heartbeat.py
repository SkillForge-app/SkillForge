"""Redis-backed compilation worker heartbeat."""

import logging
import os
import socket
import time

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from backend.app.core.config import settings


logger = logging.getLogger(__name__)

HEARTBEAT_INTERVAL = 5
HEARTBEAT_TTL = 90
HEARTBEAT_PREFIX = "skillforge:heartbeat:compile-worker"


class WorkerHeartbeat:
    def __init__(self) -> None:
        self.key = (
            f"{HEARTBEAT_PREFIX}:"
            f"{socket.gethostname()}:{os.getpid()}"
        )

        self.connection = Redis.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=2,
            socket_timeout=2,
            retry=Retry(NoBackoff(), 0),
        )

        self._last_update: float | None = None

    def beat(self, *, force: bool = False) -> bool:
        now = time.monotonic()

        if (
            not force
            and self._last_update is not None
            and now - self._last_update < HEARTBEAT_INTERVAL
        ):
            return True

        try:
            self.connection.set(
                self.key,
                str(time.time()),
                ex=HEARTBEAT_TTL,
            )
        except RedisError:
            logger.warning("Compilation worker heartbeat unavailable")
            return False

        self._last_update = now
        return True

    def close(self) -> None:
        try:
            self.connection.delete(self.key)
        except RedisError:
            logger.warning("Compilation worker heartbeat cleanup failed")
        finally:
            self.connection.close()
