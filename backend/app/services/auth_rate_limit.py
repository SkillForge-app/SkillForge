"""P1-1: rate limits on sign-in, sign-up and account-delete confirmation.

Each attempt is counted in two fixed windows (a minute and a day) with the
BE-13 quota script, per client IP and per email (sign-in, sign-up) or per user
(account delete). The JSON routes (/auth/login, /auth/register) and the browser
routes (/auth/browser/login, /auth/browser/register) share one budget.

- Over a limit: 429, error_code rate_limited, Retry-After = the window's TTL.
- Redis unreachable: 503, error_code auth_limiter_unavailable. It fails closed:
  without the counter there is no limit, so sign-in is refused.

Checks run before the password is hashed or compared, so a flood costs Redis
calls, not bcrypt time. Keys hold a SHA-256 of the IP, email or user id, never
the value itself.

The client IP is request.client.host. Behind the compose proxies it is the
real client only while uvicorn runs with --proxy-headers and the compose
subnets in --forwarded-allow-ips (OPS-11, devops/docker/python.Dockerfile).
"""

import hashlib
from dataclasses import dataclass
from typing import Literal, cast

from fastapi import Request
from redis.exceptions import RedisError

from backend.app.api.coded_errors import CodedHTTPException
from backend.app.core.config import settings
from backend.app.queues import redis_connection
from backend.app.services.usage_limits import QUOTA_SCRIPT

Action = Literal["login", "register", "delete"]
Scope = Literal["ip", "email", "user"]

KEY_PREFIX = "skillforge:auth-rl"
MINUTE = 60
DAY = 86400


@dataclass(frozen=True)
class Limit:
    per_minute: int
    per_day: int


def limit_for(action: Action, scope: Scope) -> Limit:
    values = {
        ("login", "ip"): (
            settings.AUTH_LOGIN_PER_IP_PER_MINUTE,
            settings.AUTH_LOGIN_PER_IP_PER_DAY,
        ),
        ("login", "email"): (
            settings.AUTH_LOGIN_PER_EMAIL_PER_MINUTE,
            settings.AUTH_LOGIN_PER_EMAIL_PER_DAY,
        ),
        ("register", "ip"): (
            settings.AUTH_REGISTER_PER_IP_PER_MINUTE,
            settings.AUTH_REGISTER_PER_IP_PER_DAY,
        ),
        ("register", "email"): (
            settings.AUTH_REGISTER_PER_EMAIL_PER_MINUTE,
            settings.AUTH_REGISTER_PER_EMAIL_PER_DAY,
        ),
        ("delete", "user"): (
            settings.AUTH_DELETE_PER_USER_PER_MINUTE,
            settings.AUTH_DELETE_PER_USER_PER_DAY,
        ),
    }
    per_minute, per_day = values[(action, scope)]

    if per_minute <= 0 or per_day <= 0:
        raise ValueError("Auth rate limits must be positive")

    return Limit(per_minute, per_day)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


def limit_keys(action: Action, scope: Scope, value: str) -> tuple[str, str]:
    # The braces keep both keys in one Redis Cluster slot, as in BE-13.
    prefix = f"{KEY_PREFIX}:{action}:{scope}:{{{digest(value)}}}"
    return f"{prefix}:minute", f"{prefix}:day"


def run_quota(keys: tuple[str, str], limit: Limit) -> tuple[bool, int]:
    """One atomic check-and-count. Returns (allowed, retry_after seconds)."""
    allowed, _reason, retry_after = cast(
        list[int],
        redis_connection.eval(
            QUOTA_SCRIPT,
            2,
            keys[0],
            keys[1],
            limit.per_minute,
            limit.per_day,
            MINUTE,
            DAY,
        ),
    )
    return bool(allowed), int(retry_after)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def normalized_email(email: object) -> str:
    return str(email).strip().lower()


def enforce(action: Action, checks: list[tuple[Scope, str]]) -> None:
    """Count one attempt in each (scope, value) bucket, in order; the first
    bucket over its limit stops the request."""
    if not settings.AUTH_RATE_LIMIT_ENABLED:
        return

    for scope, value in checks:
        limit = limit_for(action, scope)

        try:
            allowed, retry_after = run_quota(
                limit_keys(action, scope, value), limit
            )
        except RedisError as exc:
            raise CodedHTTPException(
                status_code=503,
                detail="Sign-in is unavailable right now. Try again later.",
                error_code="auth_limiter_unavailable",
            ) from exc

        if not allowed:
            raise CodedHTTPException(
                status_code=429,
                detail="Too many attempts. Try again later.",
                error_code="rate_limited",
                headers={"Retry-After": str(max(1, retry_after))},
            )


def enforce_login(request: Request, email: object) -> None:
    enforce(
        "login",
        [("ip", client_ip(request)), ("email", normalized_email(email))],
    )


def enforce_register(request: Request, email: object) -> None:
    enforce(
        "register",
        [("ip", client_ip(request)), ("email", normalized_email(email))],
    )


def enforce_account_delete(user_id: object) -> None:
    enforce("delete", [("user", str(user_id))])
