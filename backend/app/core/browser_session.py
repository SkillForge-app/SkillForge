"""Server-side browser sessions."""

import hashlib
import json
import secrets
from dataclasses import dataclass
from uuid import UUID

from redis import Redis

COOKIE_NAME = "skillforge_browser_session"
SESSION_TTL = 1800
KEY_PREFIX = "skillforge:browser-session:"


@dataclass(frozen=True)
class BrowserSession:
    user_id: UUID
    csrf_token: str
    expires_in: int = SESSION_TTL


def session_key(token: str) -> str:
    digest = hashlib.sha256(token.encode()).hexdigest()
    return KEY_PREFIX + digest


def create_session(
    redis: Redis,
    user_id: UUID,
) -> tuple[str, BrowserSession]:
    token = secrets.token_urlsafe(32)

    session = BrowserSession(
        user_id=user_id,
        csrf_token=secrets.token_urlsafe(32),
    )

    redis.set(
        session_key(token),
        json.dumps({
            "user_id": str(session.user_id),
            "csrf_token": session.csrf_token,
        }),
        ex=SESSION_TTL,
    )

    return token, session


def read_session(
    redis: Redis,
    token: str | None,
) -> BrowserSession | None:
    if not token or len(token) > 128:
        return None

    raw = redis.get(session_key(token))

    if not isinstance(raw, (str, bytes)):
        return None

    try:
        data = json.loads(raw)
        csrf = data["csrf_token"]

        if not isinstance(csrf, str) or not csrf:
            return None

        ttl = redis.ttl(session_key(token))

        if not isinstance(ttl, int) or ttl <= 0:
            return None

        return BrowserSession(
            expires_in=ttl,
            user_id=UUID(data["user_id"]),
            csrf_token=csrf,
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def revoke_session(
    redis: Redis,
    token: str | None,
) -> None:
    if token and len(token) <= 128:
        redis.delete(session_key(token))


def valid_csrf(
    session: BrowserSession,
    supplied: str | None,
) -> bool:
    return bool(
        supplied
        and secrets.compare_digest(
            session.csrf_token.encode(),
            supplied.encode(),
        )
    )
