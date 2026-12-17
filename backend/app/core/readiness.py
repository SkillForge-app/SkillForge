from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from backend.app.core.config import settings
from backend.app.db.session import get_database_url


def check_database() -> bool:
    try:
        engine = create_engine(
            get_database_url(),
            poolclass=NullPool,
            connect_args={
                "connect_timeout": 3,
                "options": "-c statement_timeout=3000",
            },
        )

        try:
            with engine.connect() as connection:
                return connection.execute(
                    text("SELECT 1")
                ).scalar() == 1

        finally:
            engine.dispose()

    except Exception:
        return False


def check_redis() -> bool:
    try:
        client = Redis.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=2,
            socket_timeout=2,
            retry=Retry(NoBackoff(), 0),
        )

        try:
            return bool(client.ping())

        finally:
            client.close()

    except Exception:
        return False


def check_readiness() -> dict[str, bool]:
    return {
        "database": check_database(),
        "redis": check_redis(),
    }
