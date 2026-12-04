from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from backend.app.core.config import settings


password_hash = PasswordHash.recommended()


class InvalidTokenError(Exception):
    pass


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    try:
        return password_hash.verify(password, hashed_password)
    except (UnknownHashError, ValueError):
        return False


def _get_secret_key() -> str:
    secret_key = settings.JWT_SECRET_KEY

    if len(secret_key.encode("utf-8")) < 32:
        raise RuntimeError(
            "JWT_SECRET_KEY must contain at least 32 bytes"
        )

    return secret_key


def create_access_token(user_id: UUID) -> str:
    now = datetime.now(timezone.utc)

    if settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES <= 0:
        raise RuntimeError("Token expiration must be positive")

    expires_at = now + timedelta(
        minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES
    )

    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": expires_at,
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "type": "access",
    }

    return jwt.encode(
        payload,
        _get_secret_key(),
        algorithm=settings.JWT_ALGORITHM,
    )


def decode_access_token(token: str) -> dict[str, Any]:
    secret_key = _get_secret_key()

    try:
        payload = jwt.decode(
            token,
            secret_key,
            algorithms=[settings.JWT_ALGORITHM],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
            options={
                "require": [
                    "sub", "iat", "exp", "iss", "aud", "type"
                ]
            },
        )

        if payload["type"] != "access":
            raise InvalidTokenError("Invalid token type")

        UUID(payload["sub"])

        return payload

    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise InvalidTokenError(
            "Invalid or expired access token"
        ) from exc