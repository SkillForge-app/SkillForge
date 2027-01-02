"""P1-1: sign-in and sign-up limits per client IP and per email."""

import os
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from backend.app.core.config import settings
from backend.app.core.production_config import (
    ProductionConfigurationError,
    validate_production_configuration,
)
from backend.app.db.session import engine
from backend.app.services import auth_rate_limit, auth_service
from backend.app.services.auth_rate_limit import Limit, limit_for, limit_keys
from backend.tests.database_guard import is_safe_test_database
from backend.tests.deletion_fixtures import TEST_PASSWORD, api_client, make_user

needs_db = pytest.mark.skipif(
    not is_safe_test_database(engine.url.render_as_string(hide_password=False)),
    reason="Dedicated test database required",
)

ORIGIN = "https://testserver"
LOGIN = ["/api/v1/auth/login", "/api/v1/auth/browser/login"]
REGISTER = ["/api/v1/auth/register", "/api/v1/auth/browser/register"]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", token_urlsafe(48))
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", ORIGIN)

    import backend.app.api.routes.auth as auth_routes
    from unittest.mock import MagicMock

    # Browser sessions in memory: these tests are about the limiter.
    monkeypatch.setattr(auth_routes, "redis_connection", MagicMock())

    with api_client(base_url=ORIGIN) as (test_client, db):
        test_client.headers["Origin"] = ORIGIN
        yield test_client, db


def login_body(email=None):
    return {"email": email or f"{uuid4()}@example.com", "password": "wrong-password"}


def register_body(email=None):
    return {
        "email": email or f"{uuid4()}@example.com",
        "password": TEST_PASSWORD,
        "full_name": "Rate Limit Test",
    }


def assert_limited(response):
    assert response.status_code == 429, response.text
    assert response.json() == {
        "detail": "Too many attempts. Try again later.",
        "error_code": "rate_limited",
    }
    assert 1 <= int(response.headers["Retry-After"]) <= 86400


@needs_db
@pytest.mark.parametrize("url", LOGIN)
def test_login_per_ip(client, monkeypatch, url):
    test_client, _ = client
    monkeypatch.setattr(settings, "AUTH_LOGIN_PER_IP_PER_MINUTE", 3)

    for _ in range(3):
        assert test_client.post(url, json=login_body()).status_code == 401

    assert_limited(test_client.post(url, json=login_body()))


@needs_db
@pytest.mark.parametrize("url", LOGIN)
def test_login_per_email(client, monkeypatch, url):
    test_client, _ = client
    monkeypatch.setattr(settings, "AUTH_LOGIN_PER_EMAIL_PER_MINUTE", 2)
    email = f"{uuid4()}@example.com"

    for _ in range(2):
        assert test_client.post(url, json=login_body(email)).status_code == 401

    # The same address in other case and with spaces is the same bucket.
    assert_limited(test_client.post(url, json=login_body(f" {email.upper()}")))
    # Another address still gets through.
    assert test_client.post(url, json=login_body()).status_code == 401


@needs_db
@pytest.mark.parametrize("url", REGISTER)
def test_register_per_ip(client, monkeypatch, url):
    test_client, _ = client
    monkeypatch.setattr(settings, "AUTH_REGISTER_PER_IP_PER_MINUTE", 2)

    for _ in range(2):
        assert test_client.post(url, json=register_body()).status_code == 201

    assert_limited(test_client.post(url, json=register_body()))


@needs_db
@pytest.mark.parametrize("url", REGISTER)
def test_register_per_email(client, monkeypatch, url):
    test_client, _ = client
    monkeypatch.setattr(settings, "AUTH_REGISTER_PER_EMAIL_PER_MINUTE", 2)
    email = f"{uuid4()}@example.com"

    assert test_client.post(url, json=register_body(email)).status_code == 201
    assert test_client.post(url, json=register_body(email)).status_code == 409
    assert_limited(test_client.post(url, json=register_body(email)))


@needs_db
def test_json_and_browser_login_share_one_budget(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(settings, "AUTH_LOGIN_PER_IP_PER_MINUTE", 2)

    assert test_client.post(LOGIN[0], json=login_body()).status_code == 401
    assert test_client.post(LOGIN[1], json=login_body()).status_code == 401
    assert_limited(test_client.post(LOGIN[0], json=login_body()))


@needs_db
def test_login_and_register_have_separate_budgets(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(settings, "AUTH_LOGIN_PER_IP_PER_MINUTE", 1)

    assert test_client.post(LOGIN[0], json=login_body()).status_code == 401
    assert_limited(test_client.post(LOGIN[0], json=login_body()))
    assert test_client.post(REGISTER[0], json=register_body()).status_code == 201


@needs_db
def test_a_good_password_is_still_limited(client, monkeypatch):
    test_client, db = client
    user, _ = make_user(db)
    db.commit()
    monkeypatch.setattr(settings, "AUTH_LOGIN_PER_EMAIL_PER_MINUTE", 1)
    body = {"email": user.email, "password": TEST_PASSWORD}

    assert test_client.post(LOGIN[0], json=body).status_code == 200
    assert_limited(test_client.post(LOGIN[0], json=body))


@needs_db
@pytest.mark.parametrize("url", LOGIN + REGISTER)
def test_limit_is_checked_before_the_password(client, monkeypatch, url):
    test_client, _ = client
    monkeypatch.setattr(settings, "AUTH_LOGIN_PER_IP_PER_MINUTE", 1)
    monkeypatch.setattr(settings, "AUTH_REGISTER_PER_IP_PER_MINUTE", 1)
    body = login_body() if "login" in url else register_body()
    first = test_client.post(url, json=body)
    assert first.status_code in {201, 401}

    def must_not_run(*args, **kwargs):
        raise AssertionError("password work after the limit")

    monkeypatch.setattr(auth_service, "verify_password", must_not_run)
    monkeypatch.setattr(auth_service, "hash_password", must_not_run)

    body = login_body() if "login" in url else register_body()
    assert_limited(test_client.post(url, json=body))


@needs_db
@pytest.mark.parametrize("url", LOGIN + REGISTER)
def test_redis_down_fails_closed(client, monkeypatch, url):
    test_client, _ = client

    def down(keys, limit):
        raise RedisConnectionError("connection refused")

    monkeypatch.setattr(auth_rate_limit, "run_quota", down)
    body = login_body() if "login" in url else register_body()

    response = test_client.post(url, json=body)

    assert response.status_code == 503
    assert response.json()["error_code"] == "auth_limiter_unavailable"


@needs_db
def test_disabled_limiter_does_not_count(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_ENABLED", False)
    monkeypatch.setattr(settings, "AUTH_LOGIN_PER_IP_PER_MINUTE", 1)

    for _ in range(3):
        assert test_client.post(LOGIN[0], json=login_body()).status_code == 401


def test_keys_hold_no_email_or_ip():
    email = "person@example.com"
    minute, day = limit_keys("login", "email", email)

    assert email not in minute and "person" not in day
    assert minute.startswith("skillforge:auth-rl:login:email:{")
    assert minute.endswith(":minute") and day.endswith(":day")
    assert limit_keys("login", "ip", "10.0.0.1")[0] != limit_keys("register", "ip", "10.0.0.1")[0]


def test_non_positive_limits_are_refused(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_LOGIN_PER_IP_PER_MINUTE", 0)
    with pytest.raises(ValueError):
        limit_for("login", "ip")


def test_default_limits_leave_room_for_the_checks():
    # Heaviest known caller: the full perf run, 10 users each registering
    # and signing in once from one Locust IP within about 10 s.
    assert limit_for("register", "ip").per_minute >= 2 * 10
    assert limit_for("login", "ip").per_minute >= 2 * 10


@pytest.mark.parametrize("env", [{"AUTH_RATE_LIMIT_ENABLED": "false"}, {"AUTH_LOGIN_PER_IP_PER_MINUTE": "0"}])
def test_production_refuses_weakened_limits(env):
    production = {
        "APP_ENV": "production",
        "DEBUG": "false",
        "DATABASE_URL": "postgresql+psycopg://db/app",
        "REDIS_URL": "redis://redis:6379/0",
        "PUBLIC_BASE_URL": "https://skillforge.example.com",
        "JWT_SECRET_KEY": "a" * 48,
        "SESSION_SECRET_KEY": "b" * 48,
    }
    validate_production_configuration(production)

    with pytest.raises(ProductionConfigurationError):
        validate_production_configuration({**production, **env})


# ---------------------------------------------------------------------------
# Real Redis: the quota script's windows (opt-in, CI sets it)
# ---------------------------------------------------------------------------

real_redis = pytest.mark.skipif(
    os.getenv("BE13_REDIS_INTEGRATION") != "1",
    reason="Real Redis integration test is opt-in",
)


@real_redis
def test_real_script_counts_and_sets_both_windows():
    from backend.app.queues import redis_connection

    keys = limit_keys("login", "ip", f"test-{uuid4()}")

    try:
        assert auth_rate_limit.run_quota(keys, Limit(2, 100)) == (True, 0)
        assert auth_rate_limit.run_quota(keys, Limit(2, 100)) == (True, 0)
        allowed, retry_after = auth_rate_limit.run_quota(keys, Limit(2, 100))

        assert not allowed and 1 <= retry_after <= 60
        assert 0 < redis_connection.ttl(keys[0]) <= 60
        assert 3600 < redis_connection.ttl(keys[1]) <= 86400
    finally:
        redis_connection.delete(*keys)


@real_redis
def test_be13_quota_keeps_its_windows(monkeypatch):
    from backend.app.services.usage_limits import enforce_user_quota, quota_keys
    from backend.app.queues import redis_connection

    monkeypatch.setattr(settings, "USER_REQUESTS_PER_MINUTE", 5)
    monkeypatch.setattr(settings, "USER_REQUESTS_PER_DAY", 30)
    user_id = uuid4()
    keys = quota_keys(user_id)

    try:
        enforce_user_quota(user_id)
        assert 0 < redis_connection.ttl(keys[0]) <= 60
        assert 3600 < redis_connection.ttl(keys[1]) <= 86400
    finally:
        redis_connection.delete(*keys)
