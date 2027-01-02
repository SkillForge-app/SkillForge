from secrets import token_urlsafe
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.core.security import create_access_token
from backend.app.db.models import User


@pytest.fixture
def auth_headers_factory(monkeypatch):
    monkeypatch.setattr(
        settings,
        "JWT_SECRET_KEY",
        token_urlsafe(48),
    )

    def create_headers(
        db: Session,
        role: str = "user",
        is_active: bool = True,
    ) -> dict[str, str]:
        user = User(
            email=f"{uuid4()}@example.com",
            full_name="BE17 Test User",
            password_hash=None,
            role=role,
            is_active=is_active,
        )

        db.add(user)
        db.flush()

        return {
            "Authorization": (
                f"Bearer {create_access_token(user.id)}"
            )
        }

    return create_headers


@pytest.fixture(autouse=True)
def be14_external_ledger_test_storage(monkeypatch):
    """Keep automated tests independent of external storage."""
    from unittest.mock import Mock
    from backend.app.services.moderation_ledger_storage import LedgerStorage

    storage = LedgerStorage(Mock())

    monkeypatch.setattr(
        LedgerStorage,
        "from_env",
        classmethod(lambda cls: storage),
    )

    return storage


@pytest.fixture(autouse=True)
def p1_auth_rate_limit_isolation(monkeypatch):
    """P1-1: each test starts with empty sign-in counters.

    With real Redis (CI sets BE13_REDIS_INTEGRATION=1) only the auth limit keys
    are cleared, before and after the test. Without it, the check-and-count
    runs in memory with the same semantics, so tests that register accounts
    do not need Redis (the limiter fails closed when Redis is down).
    """
    import os
    import time

    from backend.app.services import auth_rate_limit

    if os.getenv("BE13_REDIS_INTEGRATION") == "1":
        def clear():
            keys = list(
                auth_rate_limit.redis_connection.scan_iter(
                    match=f"{auth_rate_limit.KEY_PREFIX}:*", count=500
                )
            )
            if keys:
                auth_rate_limit.redis_connection.delete(*keys)

        clear()
        yield
        clear()
        return

    counters: dict[str, tuple[int, float]] = {}

    def run_quota(keys, limit):
        now = time.monotonic()
        windows = (
            (keys[0], limit.per_minute, auth_rate_limit.MINUTE),
            (keys[1], limit.per_day, auth_rate_limit.DAY),
        )
        live = {}
        for key, _, window in windows:
            count, expires = counters.get(key, (0, now + window))
            if expires <= now:
                count, expires = 0, now + window
            live[key] = (count, expires)

        for key, maximum, _ in reversed(windows):
            count, expires = live[key]
            if count >= maximum:
                return False, max(1, int(expires - now))

        for key, _, _ in windows:
            count, expires = live[key]
            counters[key] = (count + 1, expires)
        return True, 0

    monkeypatch.setattr(auth_rate_limit, "run_quota", run_quota)
    yield
