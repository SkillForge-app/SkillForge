import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi import HTTPException

from backend.app.core.config import settings
from backend.app.services.usage_limits import (
    enforce_user_quota,
    quota_keys,
    redis_connection,
)


pytestmark = pytest.mark.skipif(
    os.getenv("BE13_REDIS_INTEGRATION") != "1",
    reason="Real Redis integration test is opt-in",
)


@pytest.fixture
def user():
    user_id = uuid4()

    try:
        yield user_id
    finally:
        redis_connection.delete(*quota_keys(user_id))


def test_minute_limit(user, monkeypatch):
    monkeypatch.setattr(
        settings, "USER_REQUESTS_PER_MINUTE", 2
    )
    monkeypatch.setattr(
        settings, "USER_REQUESTS_PER_DAY", 10
    )

    enforce_user_quota(user)
    enforce_user_quota(user)

    with pytest.raises(HTTPException) as exc:
        enforce_user_quota(user)

    assert exc.value.status_code == 429
    assert int(exc.value.headers["Retry-After"]) > 0


def test_daily_limit(user, monkeypatch):
    monkeypatch.setattr(
        settings, "USER_REQUESTS_PER_MINUTE", 10
    )
    monkeypatch.setattr(
        settings, "USER_REQUESTS_PER_DAY", 2
    )

    enforce_user_quota(user)
    enforce_user_quota(user)

    with pytest.raises(HTTPException) as exc:
        enforce_user_quota(user)

    assert exc.value.status_code == 429
    assert "Daily" in exc.value.detail


def test_concurrent_requests(user, monkeypatch):
    monkeypatch.setattr(
        settings, "USER_REQUESTS_PER_MINUTE", 5
    )
    monkeypatch.setattr(
        settings, "USER_REQUESTS_PER_DAY", 30
    )

    def submit(_):
        try:
            enforce_user_quota(user)
            return 200
        except HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(submit, range(20)))

    assert results.count(200) == 5
    assert results.count(429) == 15

    print("Accepted:", results.count(200))
    print("Rejected:", results.count(429))


def test_user_isolation(user, monkeypatch):
    monkeypatch.setattr(
        settings, "USER_REQUESTS_PER_MINUTE", 1
    )

    other = uuid4()

    try:
        enforce_user_quota(user)

        with pytest.raises(HTTPException) as exc:
            enforce_user_quota(user)

        assert exc.value.status_code == 429

        enforce_user_quota(other)

    finally:
        redis_connection.delete(*quota_keys(other))


def test_counter_expiry(user):
    enforce_user_quota(user)

    minute_key, day_key = quota_keys(user)

    assert 0 < redis_connection.ttl(minute_key) <= 60
    assert 0 < redis_connection.ttl(day_key) <= 86400
