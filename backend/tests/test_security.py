from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest

from backend.app.core.config import settings
from backend.app.core.security import (
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


@pytest.fixture(autouse=True)
def configure_security(monkeypatch):
    monkeypatch.setattr(
        settings,
        "JWT_SECRET_KEY",
        "test-secret-key-for-unit-testing-only-123456789",
    )
    monkeypatch.setattr(
        settings,
        "JWT_ACCESS_TOKEN_EXPIRE_MINUTES",
        30,
    )


def test_password_hashing():
    password = "StrongPassword123!"
    hashed = hash_password(password)

    assert hashed != password
    assert verify_password(password, hashed)


def test_wrong_password():
    hashed = hash_password("CorrectPassword123!")

    assert not verify_password("WrongPassword", hashed)


def test_password_hashes_are_unique():
    password = "StrongPassword123!"

    assert hash_password(password) != hash_password(password)


def test_invalid_password_hash():
    assert not verify_password("password", "invalid-hash")


def test_create_and_decode_access_token():
    user_id = uuid4()

    token = create_access_token(user_id)
    payload = decode_access_token(token)

    assert payload["sub"] == str(user_id)
    assert payload["type"] == "access"
    assert payload["iss"] == settings.JWT_ISSUER
    assert payload["aud"] == settings.JWT_AUDIENCE


def test_invalid_token():
    with pytest.raises(InvalidTokenError):
        decode_access_token("invalid-token")


def test_expired_token():
    now = datetime.now(timezone.utc)

    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "iat": now - timedelta(minutes=60),
            "exp": now - timedelta(minutes=30),
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            "type": "access",
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(token)


def test_token_with_wrong_signature():
    now = datetime.now(timezone.utc)

    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "iat": now,
            "exp": now + timedelta(minutes=30),
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            "type": "access",
        },
        "wrong-secret-key-for-testing-only-123456789",
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(token)


def test_missing_secret_key(monkeypatch):
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", "")

    with pytest.raises(RuntimeError):
        create_access_token(uuid4())


def test_invalid_token_type():
    now = datetime.now(timezone.utc)

    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "iat": now,
            "exp": now + timedelta(minutes=30),
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            "type": "refresh",
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(token)