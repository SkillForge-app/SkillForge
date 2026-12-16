from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from backend.app.core.auth_redirect import safe_return_to
from backend.app.core.browser_session import (
    SESSION_TTL,
    create_session,
    read_session,
    revoke_session,
    session_key,
    valid_csrf,
)


def test_session_lifecycle() -> None:
    redis = MagicMock()
    user_id = uuid4()

    token, session = create_session(redis, user_id)

    args, kwargs = redis.set.call_args

    assert args[0] == session_key(token)
    assert token not in args[0]
    assert kwargs["ex"] == SESSION_TTL

    redis.get.return_value = args[1]
    redis.ttl.return_value = SESSION_TTL

    assert read_session(redis, token) == session
    assert valid_csrf(session, session.csrf_token)
    assert not valid_csrf(session, "invalid")
    assert not valid_csrf(session, None)

    revoke_session(redis, token)
    redis.delete.assert_called_once_with(session_key(token))

    redis.get.return_value = None
    assert read_session(redis, token) is None


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "https://evil.example",
        "//evil.example",
        "/%2Fevil.example",
        "/%252Fevil.example",
        "/\\evil.example",
        "/%0Aevil.example",
        "/api/v1/auth/logout",
    ],
)
def test_unsafe_redirect(value: str | None) -> None:
    assert safe_return_to(value) == "/skills/new"


@pytest.mark.parametrize(
    "value",
    [
        "/skills/new",
        "/projects",
        "/skills/new?step=2",
    ],
)
def test_internal_redirect(value: str) -> None:
    assert safe_return_to(value) == value


def test_session_remaining_lifetime() -> None:
    redis = MagicMock()
    token, _ = create_session(redis, uuid4())

    redis.get.return_value = redis.set.call_args.args[1]
    redis.ttl.return_value = 120

    session = read_session(redis, token)

    assert session is not None
    assert session.expires_in == 120

    redis.ttl.return_value = -2
    assert read_session(redis, token) is None


@pytest.mark.parametrize(
    "value",
    [
        "/../api/v1/auth/logout",
        "/%2e%2e//evil.example",
        "/skills/../../api/v1/auth/logout",
    ],
)
def test_redirect_path_traversal(value: str) -> None:
    assert safe_return_to(value) == "/skills/new"
